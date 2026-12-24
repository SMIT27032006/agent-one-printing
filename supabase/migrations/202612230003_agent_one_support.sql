-- Phase 6 Additive Migration: Agent One Support & Private Storage Bucket
-- ---------------------------------------------------------------------------
-- Preserves all Phase 5 tables, constraints, and FIFO queue guarantees.
-- Adds:
--   1. 'downloading' state on order_status & queue_status enums.
--   2. Windows print job tracking & uncertain-outcome protection on print_queue.
--   3. Hashed per-device agent token & driver capabilities on printer_devices.
--   4. Updated transition_print_job_status & record_printer_heartbeat RPCs.
--   5. Private 'print-documents' Supabase Storage bucket (no public access).

-- ── 1. Extend Status Enums Safely ───────────────────────────────────────────
-- NOTE: Run `202612230003a_add_enum_values.sql` FIRST in its own transaction
-- so 'downloading' is committed before the partial indexes below reference it.

-- ── 2. Extend print_queue for Windows Spooler Tracking & Duplicate Safety ───

ALTER TABLE public.print_queue
  ADD COLUMN IF NOT EXISTS downloading_at timestamptz,
  ADD COLUMN IF NOT EXISTS windows_print_job_id integer,
  ADD COLUMN IF NOT EXISTS windows_printer_name text,
  ADD COLUMN IF NOT EXISTS outcome_uncertain boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS last_heartbeat_at timestamptz;

-- Ensure any job stuck in 'downloading' also prevents a second active claim
DROP INDEX IF EXISTS public.uq_print_queue_single_active_job;
CREATE UNIQUE INDEX uq_print_queue_single_active_job
  ON public.print_queue ((true))
  WHERE queue_status IN ('processing', 'downloading', 'printing');

DROP INDEX IF EXISTS public.idx_print_queue_active_positions;
CREATE INDEX idx_print_queue_active_positions
  ON public.print_queue (queue_number ASC)
  WHERE queue_status IN ('queued', 'processing', 'downloading', 'printing');

-- ── 3. Extend printer_devices for Restricted Agent Authentication ───────────
-- Stores ONLY the SHA-256 hex digest of the per-device agent token (never plaintext).

ALTER TABLE public.printer_devices
  ADD COLUMN IF NOT EXISTS agent_token_hash text UNIQUE,
  ADD COLUMN IF NOT EXISTS driver_name text,
  ADD COLUMN IF NOT EXISTS capabilities jsonb;

-- ── 4. Update claim_next_print_job Active-Job Check for 'downloading' ───────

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

  SELECT *
  INTO v_device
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

-- ── 5. Update transition_print_job_status for Downloading & Spooler Tracking ─

CREATE OR REPLACE FUNCTION public.transition_print_job_status(
  p_queue_id uuid,
  p_next_status public.queue_status,
  p_claim_token uuid DEFAULT NULL,
  p_failure_reason text DEFAULT NULL,
  p_windows_print_job_id integer DEFAULT NULL,
  p_windows_printer_name text DEFAULT NULL,
  p_outcome_uncertain boolean DEFAULT false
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

  IF v_row.queue_status IN ('processing', 'downloading', 'printing') THEN
    IF p_claim_token IS NULL OR v_row.claim_token IS DISTINCT FROM p_claim_token THEN
      RAISE EXCEPTION 'Invalid or missing claim token for active queue entry %.', p_queue_id;
    END IF;
  END IF;

  v_allowed := (
    (v_row.queue_status = 'queued' AND p_next_status IN ('cancelled', 'failed'))
    OR (v_row.queue_status = 'processing' AND p_next_status IN ('downloading', 'printing', 'failed', 'cancelled'))
    OR (v_row.queue_status = 'downloading' AND p_next_status IN ('printing', 'failed', 'cancelled'))
    OR (v_row.queue_status = 'printing' AND p_next_status IN ('completed', 'failed'))
  );

  IF NOT v_allowed THEN
    RAISE EXCEPTION 'Invalid transition from % to % for queue entry %.',
      v_row.queue_status, p_next_status, p_queue_id;
  END IF;

  UPDATE public.print_queue
  SET
    queue_status = p_next_status,
    downloading_at = CASE WHEN p_next_status = 'downloading' THEN now() ELSE downloading_at END,
    printing_at = CASE WHEN p_next_status = 'printing' THEN now() ELSE printing_at END,
    completed_at = CASE WHEN p_next_status = 'completed' THEN now() ELSE completed_at END,
    failed_at = CASE WHEN p_next_status = 'failed' THEN now() ELSE failed_at END,
    cancelled_at = CASE WHEN p_next_status = 'cancelled' THEN now() ELSE cancelled_at END,
    windows_print_job_id = coalesce(p_windows_print_job_id, windows_print_job_id),
    windows_printer_name = coalesce(nullif(trim(p_windows_printer_name), ''), windows_printer_name),
    outcome_uncertain = CASE
      WHEN p_next_status = 'failed' THEN coalesce(p_outcome_uncertain, false)
      ELSE outcome_uncertain
    END,
    last_heartbeat_at = now(),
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

-- ── 6. Printer Device Heartbeat RPC (service_role ONLY) ─────────────────────

CREATE OR REPLACE FUNCTION public.record_printer_heartbeat(
  p_printer_device_id uuid,
  p_connection_status public.printer_connection_status,
  p_driver_name text DEFAULT NULL,
  p_capabilities jsonb DEFAULT NULL
)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
  UPDATE public.printer_devices
  SET
    connection_status = p_connection_status,
    driver_name = coalesce(nullif(trim(p_driver_name), ''), driver_name),
    capabilities = coalesce(p_capabilities, capabilities),
    last_seen_at = now()
  WHERE id = p_printer_device_id;
END;
$$;

-- Re-confirm strict function execution lockdown
REVOKE ALL ON FUNCTION public.claim_next_print_job(uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.transition_print_job_status(uuid, public.queue_status, uuid, text, integer, text, boolean) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_printer_heartbeat(uuid, public.printer_connection_status, text, jsonb) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.claim_next_print_job(uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.transition_print_job_status(uuid, public.queue_status, uuid, text, integer, text, boolean) TO service_role;
GRANT EXECUTE ON FUNCTION public.record_printer_heartbeat(uuid, public.printer_connection_status, text, jsonb) TO service_role;

-- ── 7. Update Tracking RPC for 'downloading' Active Queue State ─────────────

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
      WHEN q.queue_status IN ('queued', 'processing', 'downloading', 'printing') THEN (
        SELECT count(*)
        FROM public.print_queue q_ahead
        WHERE q_ahead.queue_status IN ('queued', 'processing', 'downloading', 'printing')
          AND q_ahead.queue_number < q.queue_number
      )
      ELSE NULL
    END AS jobs_ahead,
    NULL::integer AS estimated_wait_minutes,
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

REVOKE ALL ON FUNCTION public.get_student_order_tracking(text) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.get_student_order_tracking(text) TO authenticated;

-- ── 8. Private Supabase Storage Bucket for Print Documents ──────────────────
-- Strictly private (public = false). Agent One downloads via short-lived signed
-- URLs generated server-side by the `agent-gateway` Edge Function.

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.tables
    WHERE table_schema = 'storage' AND table_name = 'buckets'
  ) THEN
    INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
    VALUES (
      'print-documents',
      'print-documents',
      false,
      26214400, -- 25 MB limit matching Phase 3 frontend validation
      ARRAY['application/pdf']
    )
    ON CONFLICT (id) DO NOTHING;
  END IF;
END $$;

