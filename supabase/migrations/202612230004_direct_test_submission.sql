-- Phase 6.1 Additive Migration: Explicit Test-Mode Direct Submission (No Razorpay)
-- ---------------------------------------------------------------------------
-- Security & Audit Guarantee:
--   - Uses a distinct payment_status value 'waived_test' (NEVER fakes 'paid').
--   - Keeps all student RLS restrictions intact (no anon/public writes).
--   - Only the server-side `submit-test-order` Edge Function (service_role)
--     can create/admit 'waived_test' orders, gated by ALLOW_DIRECT_TEST_SUBMISSION=true.
--   - Later, when Razorpay is enabled, disable ALLOW_DIRECT_TEST_SUBMISSION.

-- NOTE: Run `202612230003a_add_enum_values.sql` FIRST in its own transaction
-- so 'waived_test' is committed before the CHECK constraint below references it.

-- Allow either verified 'paid' OR explicit 'waived_test' orders through queue constraints
ALTER TABLE public.print_orders
  DROP CONSTRAINT IF EXISTS chk_paid_before_queue_or_dispatch;

ALTER TABLE public.print_orders
  ADD CONSTRAINT chk_paid_before_queue_or_dispatch CHECK (
    order_status NOT IN ('queued', 'processing', 'downloading', 'printing', 'completed')
    OR payment_status IN ('paid', 'waived_test')
  );

-- Server-only RPC to admit a 'waived_test' order atomically into the real FIFO queue
CREATE OR REPLACE FUNCTION public.admit_test_order_to_queue(p_order_id uuid)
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
  SELECT * INTO v_order
  FROM public.print_orders
  WHERE id = p_order_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Order % not found.', p_order_id;
  END IF;

  IF v_order.payment_status <> 'waived_test' THEN
    RAISE EXCEPTION 'admit_test_order_to_queue accepts only waived_test orders (found %).',
      v_order.payment_status;
  END IF;

  SELECT * INTO v_existing
  FROM public.print_queue
  WHERE order_id = p_order_id;

  IF FOUND THEN
    RETURN v_existing;
  END IF;

  v_next_queue_number := nextval('public.print_queue_number_seq');

  INSERT INTO public.print_queue (order_id, queue_number, queue_status)
  VALUES (p_order_id, v_next_queue_number, 'queued')
  RETURNING * INTO v_entry;

  UPDATE public.print_orders
  SET order_status = 'queued'
  WHERE id = p_order_id;

  RETURN v_entry;
END;
$$;

-- Allow Agent One's claim_next_print_job to claim both 'paid' and 'waived_test' queued jobs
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
  PERFORM pg_advisory_xact_lock(hashtext('xerox_single_printer_claim_lock'));

  SELECT * INTO v_device
  FROM public.printer_devices
  WHERE id = p_printer_device_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Printer device % is not registered.', p_printer_device_id;
  END IF;

  SELECT EXISTS (
    SELECT 1
    FROM public.print_queue q
    WHERE q.queue_status IN ('processing', 'downloading', 'printing')
  )
  INTO v_active_exists;

  IF v_active_exists THEN
    RETURN;
  END IF;

  SELECT q.*
  INTO v_claimed
  FROM public.print_queue q
  INNER JOIN public.print_orders o ON o.id = q.order_id
  WHERE q.queue_status = 'queued'
    AND o.payment_status IN ('paid', 'waived_test')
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
    last_heartbeat_at = now(),
    failure_reason = NULL,
    outcome_uncertain = false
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

REVOKE ALL ON FUNCTION public.admit_test_order_to_queue(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.claim_next_print_job(uuid) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.admit_test_order_to_queue(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.claim_next_print_job(uuid) TO service_role;

