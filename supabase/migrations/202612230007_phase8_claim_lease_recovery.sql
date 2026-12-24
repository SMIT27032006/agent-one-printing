-- Phase 8 Additive Migration: Claim Ownership, Lease Expiry & Safe Recovery
-- ---------------------------------------------------------------------------
-- Goals:
--   1. Record explicit agent instance identity and lease expiration timestamp.
--   2. Recover abandoned claims in 'processing' or 'downloading' safely back
--      to 'queued' (BEFORE physical print submission; bounded by max attempts).
--   3. NEVER auto-retry abandoned claims in 'printing' (AFTER potential spooler
--      submission) — mark failed with outcome_uncertain = true so duplicate
--      physical prints can NEVER happen, while unblocking later FIFO jobs.

ALTER TABLE public.print_queue
  ADD COLUMN IF NOT EXISTS claimed_by_instance_id text,
  ADD COLUMN IF NOT EXISTS claim_lease_expires_at timestamptz;

CREATE INDEX IF NOT EXISTS idx_print_queue_expired_leases
  ON public.print_queue (claim_lease_expires_at ASC)
  WHERE queue_status IN ('processing', 'downloading', 'printing')
    AND claim_lease_expires_at IS NOT NULL;

-- ── Safe Stale-Lease Recovery RPC (service_role ONLY) ───────────────────────

CREATE OR REPLACE FUNCTION public.recover_stale_print_claims(
  p_max_attempts integer DEFAULT 3
)
RETURNS TABLE (
  queue_id uuid,
  order_id uuid,
  resolution text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_stale record;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('xerox_single_printer_claim_lock'));

  FOR v_stale IN
    SELECT *
    FROM public.print_queue q
    WHERE q.queue_status IN ('processing', 'downloading', 'printing')
      AND q.claim_lease_expires_at IS NOT NULL
      AND q.claim_lease_expires_at < now()
    FOR UPDATE SKIP LOCKED
  LOOP
    IF v_stale.queue_status = 'printing' THEN
      -- NEVER auto-retry jobs that may already have reached the printer!
      UPDATE public.print_queue
      SET
        queue_status = 'failed',
        failed_at = now(),
        outcome_uncertain = true,
        claim_lease_expires_at = NULL,
        failure_reason = 'Agent lease expired during printing. Marked failed (uncertain) to prevent duplicate printing.'
      WHERE id = v_stale.id;

      UPDATE public.print_orders
      SET
        order_status = 'failed',
        failure_reason = 'Agent lease expired during printing. Verify physical output before retrying.'
      WHERE id = v_stale.order_id;

      IF v_stale.printer_device_id IS NOT NULL THEN
        UPDATE public.printer_devices
        SET current_job_id = NULL
        WHERE id = v_stale.printer_device_id
          AND current_job_id = v_stale.id;
      END IF;

      queue_id := v_stale.id;
      order_id := v_stale.order_id;
      resolution := 'failed_uncertain_no_retry';
      RETURN NEXT;

    ELSIF v_stale.attempt_count >= greatest(1, p_max_attempts) THEN
      UPDATE public.print_queue
      SET
        queue_status = 'failed',
        failed_at = now(),
        outcome_uncertain = false,
        claim_lease_expires_at = NULL,
        failure_reason = format('Exceeded max claim attempts (%s) after abandoned %s lease.', p_max_attempts, v_stale.queue_status)
      WHERE id = v_stale.id;

      UPDATE public.print_orders
      SET
        order_status = 'failed',
        failure_reason = format('Exceeded max claim attempts (%s) before printing started.', p_max_attempts)
      WHERE id = v_stale.order_id;

      IF v_stale.printer_device_id IS NOT NULL THEN
        UPDATE public.printer_devices
        SET current_job_id = NULL
        WHERE id = v_stale.printer_device_id
          AND current_job_id = v_stale.id;
      END IF;

      queue_id := v_stale.id;
      order_id := v_stale.order_id;
      resolution := 'failed_max_attempts';
      RETURN NEXT;

    ELSE
      -- Safe recovery: job never reached the printer yet ('processing' or 'downloading')
      UPDATE public.print_queue
      SET
        queue_status = 'queued',
        claim_token = NULL,
        claimed_by_instance_id = NULL,
        claimed_at = NULL,
        downloading_at = NULL,
        claim_lease_expires_at = NULL,
        last_heartbeat_at = now()
      WHERE id = v_stale.id;

      UPDATE public.print_orders
      SET order_status = 'queued'
      WHERE id = v_stale.order_id;

      IF v_stale.printer_device_id IS NOT NULL THEN
        UPDATE public.printer_devices
        SET current_job_id = NULL
        WHERE id = v_stale.printer_device_id
          AND current_job_id = v_stale.id;
      END IF;

      queue_id := v_stale.id;
      order_id := v_stale.order_id;
      resolution := 'requeued_before_print';
      RETURN NEXT;
    END IF;
  END LOOP;
END;
$$;

-- ── Lease Renewal RPC (service_role ONLY) ───────────────────────────────────

CREATE OR REPLACE FUNCTION public.renew_print_job_lease(
  p_queue_id uuid,
  p_claim_token uuid,
  p_lease_seconds integer DEFAULT 180
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_updated integer;
BEGIN
  UPDATE public.print_queue
  SET
    claim_lease_expires_at = now() + make_interval(secs => greatest(30, least(900, p_lease_seconds))),
    last_heartbeat_at = now()
  WHERE id = p_queue_id
    AND claim_token = p_claim_token
    AND queue_status IN ('processing', 'downloading', 'printing');

  GET DIAGNOSTICS v_updated = ROW_COUNT;
  RETURN v_updated = 1;
END;
$$;

-- ── Updated Atomic Claim RPC with Instance Identity & Lease Expiry ──────────
-- Drops old 1-arg signature so PostgREST resolves cleanly without PGRST203!

DROP FUNCTION IF EXISTS public.claim_next_print_job(uuid);

CREATE OR REPLACE FUNCTION public.claim_next_print_job(
  p_printer_device_id uuid,
  p_agent_instance_id text DEFAULT NULL,
  p_lease_seconds integer DEFAULT 180
)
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
  v_lease_secs integer := greatest(30, least(900, coalesce(p_lease_seconds, 180)));
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('xerox_single_printer_claim_lock'));

  -- First safely recover any expired claims before deciding whether printer is busy
  PERFORM public.recover_stale_print_claims(3);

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
    claimed_by_instance_id = nullif(trim(p_agent_instance_id), ''),
    claim_token = v_token,
    claim_lease_expires_at = now() + make_interval(secs => v_lease_secs),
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

REVOKE ALL ON FUNCTION public.recover_stale_print_claims(integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.renew_print_job_lease(uuid, uuid, integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.claim_next_print_job(uuid, text, integer) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.recover_stale_print_claims(integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.renew_print_job_lease(uuid, uuid, integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.claim_next_print_job(uuid, text, integer) TO service_role;

