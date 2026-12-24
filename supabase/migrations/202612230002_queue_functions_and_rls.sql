-- Phase 5 Migration 2: Atomic FIFO Queue Functions & Row Level Security
-- ---------------------------------------------------------------------------
-- Security model (aligned with Supabase RLS best practices):
--   - Uses `TO authenticated` + `(select auth.uid())` (never deprecated auth.role()).
--   - Students can read ONLY their own orders and linked queue rows.
--   - Students can insert ONLY awaiting_payment orders owned by themselves.
--   - Students CANNOT mark orders paid, assign queue numbers, claim jobs, or
--     access printer_devices.
--   - Privileged backend (service_role) exclusively performs queue admission,
--     atomic job claiming, and lifecycle status transitions.
--   - All SECURITY DEFINER functions lock search_path and revoke PUBLIC/anon EXECUTE.

-- ── Enable Row Level Security ───────────────────────────────────────────────

ALTER TABLE public.print_orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.print_queue ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.printer_devices ENABLE ROW LEVEL SECURITY;

-- Drop prior policies cleanly for repeatable review
DROP POLICY IF EXISTS "students_select_own_orders" ON public.print_orders;
DROP POLICY IF EXISTS "students_insert_own_unpaid_orders" ON public.print_orders;
DROP POLICY IF EXISTS "students_select_own_queue_entries" ON public.print_queue;

-- print_orders: authenticated students read ONLY their own rows
CREATE POLICY "students_select_own_orders"
  ON public.print_orders
  FOR SELECT
  TO authenticated
  USING ((select auth.uid()) = owner_user_id);

-- print_orders: authenticated students insert ONLY unpaid orders for themselves
CREATE POLICY "students_insert_own_unpaid_orders"
  ON public.print_orders
  FOR INSERT
  TO authenticated
  WITH CHECK (
    (select auth.uid()) = owner_user_id
    AND payment_status = 'awaiting_payment'
    AND order_status = 'awaiting_payment'
    AND storage_object_path IS NULL
  );

-- No client UPDATE/DELETE policies on print_orders (backend service_role only).

-- print_queue: authenticated students read ONLY queue rows for their own orders
CREATE POLICY "students_select_own_queue_entries"
  ON public.print_queue
  FOR SELECT
  TO authenticated
  USING (
    EXISTS (
      SELECT 1
      FROM public.print_orders o
      WHERE o.id = print_queue.order_id
        AND o.owner_user_id = (select auth.uid())
    )
  );

-- No client INSERT/UPDATE/DELETE policies on print_queue.
-- No client policies on printer_devices (privileged backend / future Print Agent only).

-- Explicit role grants
REVOKE ALL ON public.print_orders FROM PUBLIC, anon;
REVOKE ALL ON public.print_queue FROM PUBLIC, anon;
REVOKE ALL ON public.printer_devices FROM PUBLIC, anon, authenticated;

GRANT SELECT, INSERT ON public.print_orders TO authenticated;
GRANT SELECT ON public.print_queue TO authenticated;

GRANT ALL ON public.print_orders TO service_role;
GRANT ALL ON public.print_queue TO service_role;
GRANT ALL ON public.printer_devices TO service_role;

-- ── 1. Student Order Creation RPC (Authenticated) ───────────────────────────

CREATE OR REPLACE FUNCTION public.create_print_order(
  p_document_name text,
  p_document_page_count integer,
  p_file_size bigint,
  p_print_mode public.print_mode,
  p_print_sides public.print_sides,
  p_copies integer,
  p_page_range text
)
RETURNS public.print_orders
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_user_id uuid := (select auth.uid());
  v_order public.print_orders;
BEGIN
  IF v_user_id IS NULL THEN
    RAISE EXCEPTION 'Authentication required to create a print order.';
  END IF;

  INSERT INTO public.print_orders (
    owner_user_id,
    document_name,
    document_page_count,
    file_size,
    print_mode,
    print_sides,
    copies,
    page_range,
    payment_status,
    order_status
  )
  VALUES (
    v_user_id,
    trim(p_document_name),
    p_document_page_count,
    p_file_size,
    p_print_mode,
    p_print_sides,
    p_copies,
    trim(p_page_range),
    'awaiting_payment',
    'awaiting_payment'
  )
  RETURNING * INTO v_order;

  RETURN v_order;
END;
$$;

-- ── 2. Atomic Queue Admission RPC (service_role ONLY) ───────────────────────
-- Admits a verified PAID order into the central FIFO queue.
-- Row lock + UNIQUE(order_id) + monotonic sequence guarantee zero duplicates.

CREATE OR REPLACE FUNCTION public.admit_paid_order_to_queue(p_order_id uuid)
RETURNS public.print_queue
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order public.print_orders;
  v_existing public.print_queue;
  v_entry public.print_queue;
  v_next_queue_number bigint;
BEGIN
  SELECT *
  INTO v_order
  FROM public.print_orders
  WHERE id = p_order_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Order % not found.', p_order_id;
  END IF;

  IF v_order.payment_status <> 'paid' THEN
    RAISE EXCEPTION 'Order % cannot enter the queue while payment_status is %.',
      p_order_id, v_order.payment_status;
  END IF;

  IF v_order.order_status IN ('cancelled', 'failed') THEN
    RAISE EXCEPTION 'Order % cannot enter the queue because order_status is %.',
      p_order_id, v_order.order_status;
  END IF;

  -- Idempotency: return existing entry if this order was already admitted
  SELECT *
  INTO v_existing
  FROM public.print_queue
  WHERE order_id = p_order_id;

  IF FOUND THEN
    RETURN v_existing;
  END IF;

  IF v_order.order_status <> 'paid' THEN
    RAISE EXCEPTION 'Order % must have order_status = paid before admission (found %).',
      p_order_id, v_order.order_status;
  END IF;

  v_next_queue_number := nextval('public.print_queue_number_seq');

  INSERT INTO public.print_queue (
    order_id,
    queue_number,
    queue_status
  )
  VALUES (
    p_order_id,
    v_next_queue_number,
    'queued'
  )
  RETURNING * INTO v_entry;

  UPDATE public.print_orders
  SET order_status = 'queued'
  WHERE id = p_order_id;

  RETURN v_entry;
END;
$$;

-- ── 3. Atomic FIFO Job Claiming RPC (service_role ONLY) ─────────────────────
-- Safely claims the single oldest eligible PAID, QUEUED job for a registered
-- printer device. Does NOT communicate with physical hardware.

CREATE OR REPLACE FUNCTION public.claim_next_print_job(p_printer_device_id uuid)
RETURNS TABLE (
  queue_id uuid,
  order_id uuid,
  order_number text,
  queue_number bigint,
  claim_token uuid,
  printer_device_id uuid,
  document_name text,
  document_page_count integer,
  print_mode public.print_mode,
  print_sides public.print_sides,
  copies integer,
  page_range text,
  storage_object_path text,
  claimed_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_device public.printer_devices;
  v_active_exists boolean;
  v_claimed public.print_queue;
  v_order public.print_orders;
  v_token uuid := gen_random_uuid();
BEGIN
  -- Serialize claims across the single Xerox printer inside this transaction
  PERFORM pg_advisory_xact_lock(hashtext('xerox_single_printer_claim_lock'));

  SELECT *
  INTO v_device
  FROM public.printer_devices
  WHERE id = p_printer_device_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Printer device % is not registered.', p_printer_device_id;
  END IF;

  -- Enforce strict single active job globally
  SELECT EXISTS (
    SELECT 1
    FROM public.print_queue q
    WHERE q.queue_status IN ('processing', 'printing')
  )
  INTO v_active_exists;

  IF v_active_exists THEN
    RETURN;
  END IF;

  -- Select lowest queue_number whose parent order is verified PAID and QUEUED
  SELECT q.*
  INTO v_claimed
  FROM public.print_queue q
  INNER JOIN public.print_orders o ON o.id = q.order_id
  WHERE q.queue_status = 'queued'
    AND o.payment_status = 'paid'
    AND o.order_status = 'queued'
  ORDER BY q.queue_number ASC
  LIMIT 1
  FOR UPDATE OF q SKIP LOCKED;

  IF NOT FOUND THEN
    RETURN;
  END IF;

  UPDATE public.print_queue
  SET
    queue_status = 'processing',
    printer_device_id = p_printer_device_id,
    claim_token = v_token,
    attempt_count = attempt_count + 1,
    claimed_at = now(),
    failure_reason = NULL
  WHERE id = v_claimed.id
  RETURNING * INTO v_claimed;

  UPDATE public.printer_devices
  SET current_job_id = v_claimed.id
  WHERE id = p_printer_device_id;

  UPDATE public.print_orders
  SET
    order_status = 'processing',
    failure_reason = NULL
  WHERE id = v_claimed.order_id
  RETURNING * INTO v_order;

  RETURN QUERY
  SELECT
    v_claimed.id,
    v_order.id,
    v_order.order_number,
    v_claimed.queue_number,
    v_claimed.claim_token,
    v_claimed.printer_device_id,
    v_order.document_name,
    v_order.document_page_count,
    v_order.print_mode,
    v_order.print_sides,
    v_order.copies,
    v_order.page_range,
    v_order.storage_object_path,
    v_claimed.claimed_at;
END;
$$;

-- ── 4. Safe Job Status Transition RPC (service_role ONLY) ───────────────────
-- Enforces valid lifecycle transitions, retains failed jobs with failure_reason,
-- and releases printer_devices.current_job_id on terminal states.

CREATE OR REPLACE FUNCTION public.transition_print_job_status(
  p_queue_id uuid,
  p_next_status public.queue_status,
  p_claim_token uuid DEFAULT NULL,
  p_failure_reason text DEFAULT NULL
)
RETURNS public.print_queue
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_row public.print_queue;
  v_allowed boolean := false;
BEGIN
  SELECT *
  INTO v_row
  FROM public.print_queue
  WHERE id = p_queue_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Queue entry % not found.', p_queue_id;
  END IF;

  IF v_row.queue_status IN ('processing', 'printing') THEN
    IF p_claim_token IS NULL OR v_row.claim_token IS DISTINCT FROM p_claim_token THEN
      RAISE EXCEPTION 'Invalid or missing claim token for active queue entry %.', p_queue_id;
    END IF;
  END IF;

  v_allowed := (
    (v_row.queue_status = 'queued' AND p_next_status IN ('cancelled', 'failed'))
    OR (v_row.queue_status = 'processing' AND p_next_status IN ('printing', 'failed', 'cancelled'))
    OR (v_row.queue_status = 'printing' AND p_next_status IN ('completed', 'failed'))
  );

  IF NOT v_allowed THEN
    RAISE EXCEPTION 'Invalid transition from % to % for queue entry %.',
      v_row.queue_status, p_next_status, p_queue_id;
  END IF;

  UPDATE public.print_queue
  SET
    queue_status = p_next_status,
    printing_at = CASE WHEN p_next_status = 'printing' THEN now() ELSE printing_at END,
    completed_at = CASE WHEN p_next_status = 'completed' THEN now() ELSE completed_at END,
    failed_at = CASE WHEN p_next_status = 'failed' THEN now() ELSE failed_at END,
    cancelled_at = CASE WHEN p_next_status = 'cancelled' THEN now() ELSE cancelled_at END,
    failure_reason = CASE
      WHEN p_next_status = 'failed' THEN coalesce(nullif(trim(p_failure_reason), ''), 'Unspecified failure')
      ELSE failure_reason
    END
  WHERE id = p_queue_id
  RETURNING * INTO v_row;

  IF p_next_status IN ('completed', 'failed', 'cancelled') AND v_row.printer_device_id IS NOT NULL THEN
    UPDATE public.printer_devices
    SET current_job_id = NULL
    WHERE id = v_row.printer_device_id
      AND current_job_id = v_row.id;
  END IF;

  UPDATE public.print_orders
  SET
    order_status = p_next_status::text::public.order_status,
    failure_reason = CASE
      WHEN p_next_status = 'failed' THEN v_row.failure_reason
      ELSE failure_reason
    END
  WHERE id = v_row.order_id;

  RETURN v_row;
END;
$$;

-- ── 5. Student Queue Tracking RPC (Authenticated, Owner-Scoped) ─────────────
-- Dynamically computes jobs_ahead without inventing waiting times.

CREATE OR REPLACE FUNCTION public.get_student_order_tracking(p_order_number text)
RETURNS TABLE (
  order_id uuid,
  order_number text,
  document_name text,
  document_page_count integer,
  file_size bigint,
  print_mode public.print_mode,
  print_sides public.print_sides,
  copies integer,
  page_range text,
  payment_status public.payment_status,
  order_status public.order_status,
  queue_id uuid,
  queue_number bigint,
  queue_status public.queue_status,
  jobs_ahead bigint,
  estimated_wait_minutes integer,
  failure_reason text,
  created_at timestamptz,
  claimed_at timestamptz,
  completed_at timestamptz,
  updated_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_user_id uuid := (select auth.uid());
  v_ref text := upper(trim(p_order_number));
BEGIN
  IF v_user_id IS NULL THEN
    RAISE EXCEPTION 'Authentication required to track a print order.';
  END IF;

  RETURN QUERY
  SELECT
    o.id,
    o.order_number,
    o.document_name,
    o.document_page_count,
    o.file_size,
    o.print_mode,
    o.print_sides,
    o.copies,
    o.page_range,
    o.payment_status,
    o.order_status,
    q.id,
    q.queue_number,
    q.queue_status,
    CASE
      WHEN q.queue_status IN ('queued', 'processing', 'printing') THEN (
        SELECT count(*)
        FROM public.print_queue q_ahead
        WHERE q_ahead.queue_status IN ('queued', 'processing', 'printing')
          AND q_ahead.queue_number < q.queue_number
      )
      ELSE NULL
    END AS jobs_ahead,
    NULL::integer AS estimated_wait_minutes, -- Explicitly NULL until real throughput data exists
    coalesce(q.failure_reason, o.failure_reason),
    o.created_at,
    q.claimed_at,
    q.completed_at,
    greatest(o.updated_at, coalesce(q.updated_at, o.updated_at))
  FROM public.print_orders o
  LEFT JOIN public.print_queue q ON q.order_id = o.id
  WHERE o.order_number = v_ref
    AND o.owner_user_id = v_user_id;
END;
$$;

-- ── Function Privilege Lockdown ─────────────────────────────────────────────

REVOKE ALL ON FUNCTION public.create_print_order(text, integer, bigint, public.print_mode, public.print_sides, integer, text) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.get_student_order_tracking(text) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.admit_paid_order_to_queue(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.claim_next_print_job(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.transition_print_job_status(uuid, public.queue_status, uuid, text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.create_print_order(text, integer, bigint, public.print_mode, public.print_sides, integer, text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.get_student_order_tracking(text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.admit_paid_order_to_queue(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.claim_next_print_job(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.transition_print_job_status(uuid, public.queue_status, uuid, text) TO service_role;
