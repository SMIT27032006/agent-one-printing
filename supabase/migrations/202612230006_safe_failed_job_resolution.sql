-- Safe Manual Inspection, Resolution & Controlled Retry for Failed Orders
-- ---------------------------------------------------------------------------
-- NEVER automatically retries uncertain jobs.
-- NEVER deletes existing orders or modifies completed/successful records.
-- Requires explicit confirmation `p_confirm_not_printed = true` before retrying
-- a failed job, keeping the same queue_number to avoid duplicate queue entries.

CREATE OR REPLACE FUNCTION public.retry_failed_test_order(
  p_order_number text,
  p_confirm_not_printed boolean
)
RETURNS public.print_queue
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order public.print_orders;
  v_queue public.print_queue;
  v_ref text := upper(trim(p_order_number));
BEGIN
  IF coalesce(p_confirm_not_printed, false) IS NOT true THEN
    RAISE EXCEPTION 'Refusing to retry %: confirm p_confirm_not_printed = true after checking output.', v_ref;
  END IF;

  SELECT * INTO v_order
  FROM public.print_orders
  WHERE order_number = v_ref
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Order % not found.', v_ref;
  END IF;

  IF v_order.payment_status NOT IN ('paid', 'waived_test') THEN
    RAISE EXCEPTION 'Order % cannot be retried with payment_status = %.', v_ref, v_order.payment_status;
  END IF;

  SELECT * INTO v_queue
  FROM public.print_queue
  WHERE order_id = v_order.id
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Queue entry for order % not found.', v_ref;
  END IF;

  IF v_queue.queue_status <> 'failed' THEN
    RAISE EXCEPTION 'Only failed orders can be manually retried (found queue_status = %).', v_queue.queue_status;
  END IF;

  UPDATE public.print_queue
  SET
    queue_status = 'queued',
    claim_token = NULL,
    claimed_at = NULL,
    downloading_at = NULL,
    printing_at = NULL,
    failed_at = NULL,
    outcome_uncertain = false,
    failure_reason = NULL,
    windows_print_job_id = NULL,
    last_heartbeat_at = now()
  WHERE id = v_queue.id
  RETURNING * INTO v_queue;

  UPDATE public.print_orders
  SET
    order_status = 'queued',
    failure_reason = NULL
  WHERE id = v_order.id;

  RETURN v_queue;
END;
$$;

CREATE OR REPLACE FUNCTION public.resolve_failed_job(
  p_order_number text,
  p_resolution_note text
)
RETURNS public.print_queue
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_order public.print_orders;
  v_queue public.print_queue;
  v_ref text := upper(trim(p_order_number));
  v_note text := coalesce(nullif(trim(p_resolution_note), ''), 'Manually resolved without reprint.');
BEGIN
  SELECT * INTO v_order
  FROM public.print_orders
  WHERE order_number = v_ref
  FOR UPDATE;

  IF NOT FOUND THEN
    RAISE EXCEPTION 'Order % not found.', v_ref;
  END IF;

  SELECT * INTO v_queue
  FROM public.print_queue
  WHERE order_id = v_order.id
  FOR UPDATE;

  IF NOT FOUND OR v_queue.queue_status <> 'failed' THEN
    RAISE EXCEPTION 'Order % is not in failed state and will not be modified.', v_ref;
  END IF;

  UPDATE public.print_queue
  SET
    queue_status = 'cancelled',
    cancelled_at = now(),
    outcome_uncertain = false,
    failure_reason = coalesce(failure_reason || ' | ', '') || 'Resolved: ' || v_note
  WHERE id = v_queue.id
  RETURNING * INTO v_queue;

  UPDATE public.print_orders
  SET
    order_status = 'cancelled',
    failure_reason = v_queue.failure_reason
  WHERE id = v_order.id;

  RETURN v_queue;
END;
$$;

REVOKE ALL ON FUNCTION public.retry_failed_test_order(text, boolean) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.resolve_failed_job(text, text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.retry_failed_test_order(text, boolean) TO service_role;
GRANT EXECUTE ON FUNCTION public.resolve_failed_job(text, text) TO service_role;

