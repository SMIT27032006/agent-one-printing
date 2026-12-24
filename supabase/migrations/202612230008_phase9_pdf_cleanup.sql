-- Phase 9 Additive Migration: Automatic PDF Cleanup & Storage Management
-- ---------------------------------------------------------------------------
-- Goals:
--   1. Track Storage PDF cleanup state separately from print/order status:
--        not_required | pending | deleted | failed
--   2. Preserve order history, metadata, and deleted object path audit trail.
--   3. NEVER delete a PDF while pending/queued/processing/downloading/printing,
--      failed, cancelled, or when outcome_uncertain = true.
--   4. NEVER mark a completed order as failed if Storage deletion fails.
--   5. Restrict all cleanup RPCs strictly to service_role (called server-side
--      from the authenticated `agent-gateway` Edge Function).

-- ── 1. Cleanup Status Enum ──────────────────────────────────────────────────

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'storage_cleanup_status') THEN
    CREATE TYPE public.storage_cleanup_status AS ENUM (
      'not_required',
      'pending',
      'deleted',
      'failed'
    );
  END IF;
END $$;

-- ── 2. Separate Cleanup Tracking Columns on print_orders ────────────────────

ALTER TABLE public.print_orders
  ADD COLUMN IF NOT EXISTS storage_cleanup_status public.storage_cleanup_status NOT NULL DEFAULT 'not_required',
  ADD COLUMN IF NOT EXISTS storage_cleaned_at timestamptz,
  ADD COLUMN IF NOT EXISTS storage_cleanup_attempts integer NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS storage_cleanup_error text,
  ADD COLUMN IF NOT EXISTS storage_cleanup_last_attempt_at timestamptz,
  ADD COLUMN IF NOT EXISTS storage_deleted_object_path text;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'chk_storage_cleanup_attempts_non_negative'
      AND conrelid = 'public.print_orders'::regclass
  ) THEN
    ALTER TABLE public.print_orders
      ADD CONSTRAINT chk_storage_cleanup_attempts_non_negative
      CHECK (storage_cleanup_attempts >= 0);
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'chk_cleanup_only_on_completed'
      AND conrelid = 'public.print_orders'::regclass
  ) THEN
    ALTER TABLE public.print_orders
      ADD CONSTRAINT chk_cleanup_only_on_completed
      CHECK (
        storage_cleanup_status = 'not_required'
        OR order_status = 'completed'
      );
  END IF;

  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'chk_deleted_has_timestamp'
      AND conrelid = 'public.print_orders'::regclass
  ) THEN
    ALTER TABLE public.print_orders
      ADD CONSTRAINT chk_deleted_has_timestamp
      CHECK (
        storage_cleanup_status <> 'deleted'
        OR storage_cleaned_at IS NOT NULL
      );
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_print_orders_cleanup_retry
  ON public.print_orders (storage_cleanup_last_attempt_at ASC NULLS FIRST, created_at ASC)
  WHERE order_status = 'completed'
    AND storage_cleanup_status IN ('pending', 'failed')
    AND storage_object_path IS NOT NULL;

-- ── 3. Update transition_print_job_status (Exact Same 7-Arg Signature!) ─────
-- Sets storage_cleanup_status = 'pending' ONLY when a job reaches confirmed
-- 'completed' state with outcome_uncertain = false and a non-null file path.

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

  IF p_next_status = 'completed' AND coalesce(p_outcome_uncertain, false) THEN
    RAISE EXCEPTION 'Cannot mark queue entry % completed while outcome_uncertain is true.', p_queue_id;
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
      WHEN p_next_status = 'completed' THEN false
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
    END,
    storage_cleanup_status = CASE
      WHEN p_next_status = 'completed'
        AND storage_object_path IS NOT NULL
        AND storage_cleanup_status = 'not_required'
        THEN 'pending'::public.storage_cleanup_status
      ELSE storage_cleanup_status
    END
  WHERE id = v_row.order_id;

  RETURN v_row;
END;
$$;

-- ── 4. Verify Exact Cleanup Target RPC (service_role ONLY) ──────────────────

CREATE OR REPLACE FUNCTION public.get_verified_cleanup_target(
  p_order_id uuid,
  p_queue_id uuid DEFAULT NULL
)
RETURNS TABLE (
  eligible boolean,
  already_deleted boolean,
  order_id uuid,
  order_number text,
  queue_id uuid,
  order_status public.order_status,
  queue_status public.queue_status,
  outcome_uncertain boolean,
  storage_object_path text,
  storage_cleanup_status public.storage_cleanup_status,
  shared_path_count bigint,
  reason text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order public.print_orders;
  v_queue public.print_queue;
  v_shared bigint := 0;
BEGIN
  SELECT * INTO v_order
  FROM public.print_orders o
  WHERE o.id = p_order_id;

  IF NOT FOUND THEN
    RETURN QUERY SELECT
      false, false, p_order_id, NULL::text, p_queue_id,
      NULL::public.order_status, NULL::public.queue_status,
      NULL::boolean, NULL::text, NULL::public.storage_cleanup_status,
      0::bigint, 'Order not found.';
    RETURN;
  END IF;

  IF v_order.storage_cleanup_status = 'deleted' THEN
    RETURN QUERY SELECT
      false, true, v_order.id, v_order.order_number, p_queue_id,
      v_order.order_status, NULL::public.queue_status,
      NULL::boolean, NULL::text, v_order.storage_cleanup_status,
      0::bigint, 'PDF already marked deleted.';
    RETURN;
  END IF;

  IF v_order.order_status <> 'completed' THEN
    RETURN QUERY SELECT
      false, false, v_order.id, v_order.order_number, p_queue_id,
      v_order.order_status, NULL::public.queue_status,
      NULL::boolean, NULL::text, v_order.storage_cleanup_status,
      0::bigint, format('Order status is %s, not completed.', v_order.order_status);
    RETURN;
  END IF;

  SELECT * INTO v_queue
  FROM public.print_queue q
  WHERE q.order_id = v_order.id;

  IF NOT FOUND THEN
    RETURN QUERY SELECT
      false, false, v_order.id, v_order.order_number, p_queue_id,
      v_order.order_status, NULL::public.queue_status,
      NULL::boolean, NULL::text, v_order.storage_cleanup_status,
      0::bigint, 'Associated queue record not found.';
    RETURN;
  END IF;

  IF p_queue_id IS NOT NULL AND v_queue.id <> p_queue_id THEN
    RETURN QUERY SELECT
      false, false, v_order.id, v_order.order_number, v_queue.id,
      v_order.order_status, v_queue.queue_status,
      v_queue.outcome_uncertain, NULL::text, v_order.storage_cleanup_status,
      0::bigint, 'Queue ID does not match order record.';
    RETURN;
  END IF;

  IF v_queue.queue_status <> 'completed' OR v_queue.completed_at IS NULL THEN
    RETURN QUERY SELECT
      false, false, v_order.id, v_order.order_number, v_queue.id,
      v_order.order_status, v_queue.queue_status,
      v_queue.outcome_uncertain, NULL::text, v_order.storage_cleanup_status,
      0::bigint, format('Queue status is %s or missing completed_at.', v_queue.queue_status);
    RETURN;
  END IF;

  IF v_queue.outcome_uncertain THEN
    RETURN QUERY SELECT
      false, false, v_order.id, v_order.order_number, v_queue.id,
      v_order.order_status, v_queue.queue_status,
      v_queue.outcome_uncertain, NULL::text, v_order.storage_cleanup_status,
      0::bigint, 'Print outcome is uncertain; refusing to delete PDF.';
    RETURN;
  END IF;

  IF v_order.storage_object_path IS NULL OR char_length(trim(v_order.storage_object_path)) = 0 THEN
    RETURN QUERY SELECT
      false, false, v_order.id, v_order.order_number, v_queue.id,
      v_order.order_status, v_queue.queue_status,
      v_queue.outcome_uncertain, NULL::text, v_order.storage_cleanup_status,
      0::bigint, 'Order has no storage_object_path to delete.';
    RETURN;
  END IF;

  SELECT count(*) INTO v_shared
  FROM public.print_orders o2
  WHERE o2.storage_object_path = v_order.storage_object_path
    AND o2.id <> v_order.id;

  IF v_shared > 0 THEN
    RETURN QUERY SELECT
      false, false, v_order.id, v_order.order_number, v_queue.id,
      v_order.order_status, v_queue.queue_status,
      v_queue.outcome_uncertain, NULL::text, v_order.storage_cleanup_status,
      v_shared, 'Storage path is referenced by another order; refusing to delete.';
    RETURN;
  END IF;

  RETURN QUERY SELECT
    true, false, v_order.id, v_order.order_number, v_queue.id,
    v_order.order_status, v_queue.queue_status,
    v_queue.outcome_uncertain, v_order.storage_object_path, v_order.storage_cleanup_status,
    0::bigint, 'Verified eligible for cleanup.';
END;
$$;

-- ── 5. List Pending/Failed Cleanups for Safe Retry (service_role ONLY) ──────

CREATE OR REPLACE FUNCTION public.list_pending_pdf_cleanups(
  p_limit integer DEFAULT 10,
  p_max_attempts integer DEFAULT 5
)
RETURNS TABLE (
  order_id uuid,
  order_number text,
  queue_id uuid,
  storage_object_path text,
  storage_cleanup_status public.storage_cleanup_status,
  storage_cleanup_attempts integer
)
LANGUAGE sql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
  SELECT
    o.id,
    o.order_number,
    q.id,
    o.storage_object_path,
    o.storage_cleanup_status,
    o.storage_cleanup_attempts
  FROM public.print_orders o
  INNER JOIN public.print_queue q ON q.order_id = o.id
  WHERE o.order_status = 'completed'
    AND q.queue_status = 'completed'
    AND q.completed_at IS NOT NULL
    AND q.outcome_uncertain = false
    AND o.storage_object_path IS NOT NULL
    AND o.storage_cleanup_status IN ('pending', 'failed')
    AND o.storage_cleanup_attempts < greatest(1, p_max_attempts)
    AND (
      o.storage_cleanup_last_attempt_at IS NULL
      OR o.storage_cleanup_last_attempt_at < now() - interval '60 seconds'
    )
  ORDER BY o.storage_cleanup_last_attempt_at ASC NULLS FIRST, o.created_at ASC
  LIMIT greatest(1, least(50, p_limit));
$$;

-- ── 6. Record Cleanup Outcome RPC (NEVER changes order_status!) ─────────────

CREATE OR REPLACE FUNCTION public.record_pdf_cleanup_result(
  p_order_id uuid,
  p_deleted boolean,
  p_deleted_path text DEFAULT NULL,
  p_error text DEFAULT NULL
)
RETURNS public.print_orders
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order public.print_orders;
BEGIN
  SELECT * INTO v_order
  FROM public.print_orders
  WHERE id = p_order_id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Order % not found.', p_order_id;
  END IF;

  IF v_order.order_status <> 'completed' THEN
    RAISE EXCEPTION 'Cannot record PDF cleanup on non-completed order % (status=%).',
      p_order_id, v_order.order_status;
  END IF;

  IF p_deleted THEN
    UPDATE public.print_orders
    SET
      storage_cleanup_status = 'deleted',
      storage_cleaned_at = now(),
      storage_cleanup_attempts = storage_cleanup_attempts + 1,
      storage_cleanup_last_attempt_at = now(),
      storage_cleanup_error = NULL,
      storage_deleted_object_path = coalesce(nullif(trim(p_deleted_path), ''), storage_object_path),
      storage_object_path = NULL
    WHERE id = p_order_id
    RETURNING * INTO v_order;
  ELSE
    UPDATE public.print_orders
    SET
      storage_cleanup_status = 'failed',
      storage_cleanup_attempts = storage_cleanup_attempts + 1,
      storage_cleanup_last_attempt_at = now(),
      storage_cleanup_error = left(
        coalesce(nullif(trim(p_error), ''), 'Unknown storage deletion error.'),
        500
      )
    WHERE id = p_order_id
    RETURNING * INTO v_order;
  END IF;

  RETURN v_order;
END;
$$;

-- ── 7. Strict Execution Lockdown (service_role ONLY) ────────────────────────

REVOKE ALL ON FUNCTION public.transition_print_job_status(uuid, public.queue_status, uuid, text, integer, text, boolean) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.get_verified_cleanup_target(uuid, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.list_pending_pdf_cleanups(integer, integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_pdf_cleanup_result(uuid, boolean, text, text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.transition_print_job_status(uuid, public.queue_status, uuid, text, integer, text, boolean) TO service_role;
GRANT EXECUTE ON FUNCTION public.get_verified_cleanup_target(uuid, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.list_pending_pdf_cleanups(integer, integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.record_pdf_cleanup_result(uuid, boolean, text, text) TO service_role;

-- Optional read-only inspection query (safe to run manually in SQL Editor):
-- SELECT order_number, order_status, storage_cleanup_status,
--        storage_cleanup_attempts, storage_cleanup_error,
--        storage_object_path, storage_deleted_object_path, storage_cleaned_at
-- FROM public.print_orders
-- WHERE order_status = 'completed'
-- ORDER BY updated_at DESC;

