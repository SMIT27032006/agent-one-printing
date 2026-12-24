-- Correction Migration: Login-Free Secure Order Tracking & Rate Limiting
-- ---------------------------------------------------------------------------
-- Preserves all Phase 1–10 tables, FIFO queue guarantees, Agent One RPCs, and
-- automatic PDF cleanup logic.
--
-- Security design:
--   1. Plaintext tracking IDs are NEVER stored in Postgres — ONLY their SHA-256
--      hex digest is stored in public.print_orders.tracking_token_hash.
--   2. Student tracking requests go exclusively through the `track-order` Edge
--      Function (service_role), never direct table access.
--   3. Fixed-window IP-hash rate limiting blocks tracking-ID guessing.
--   4. Lookup RPC returns ONLY non-sensitive order info — NO sequential IDs
--      (order_number/queue_number/order_id/queue_id) and NO Storage paths/URLs.

-- ── 1. Tracking Token Hash Column on print_orders ───────────────────────────

ALTER TABLE public.print_orders
  ADD COLUMN IF NOT EXISTS tracking_token_hash text UNIQUE;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'chk_tracking_token_hash_hex'
      AND conrelid = 'public.print_orders'::regclass
  ) THEN
    ALTER TABLE public.print_orders
      ADD CONSTRAINT chk_tracking_token_hash_hex
      CHECK (
        tracking_token_hash IS NULL
        OR tracking_token_hash ~ '^[0-9a-f]{64}$'
      );
  END IF;
END $$;

-- ── 2. Server-Side Rate Limit Table (service_role ONLY) ─────────────────────

CREATE TABLE IF NOT EXISTS public.tracking_rate_limits (
  client_key_hash text NOT NULL,
  window_start timestamptz NOT NULL,
  request_count integer NOT NULL DEFAULT 1
    CHECK (request_count >= 1),
  PRIMARY KEY (client_key_hash, window_start)
);

ALTER TABLE public.tracking_rate_limits ENABLE ROW LEVEL SECURITY;

-- Block ALL direct client access (service_role bypasses RLS strictly on server)
REVOKE ALL ON TABLE public.tracking_rate_limits FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.check_tracking_rate_limit(
  p_client_key_hash text,
  p_max_requests integer DEFAULT 20,
  p_window_seconds integer DEFAULT 60
)
RETURNS TABLE (
  allowed boolean,
  remaining integer,
  retry_after_seconds integer
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_window_secs integer := greatest(10, least(3600, coalesce(p_window_seconds, 60)));
  v_max integer := greatest(1, least(500, coalesce(p_max_requests, 20)));
  v_window_start timestamptz;
  v_count integer;
  v_retry integer;
BEGIN
  v_window_start := to_timestamp(
    floor(extract(epoch FROM now()) / v_window_secs) * v_window_secs
  );

  -- Lightweight opportunistic pruning of old rate-limit buckets (> 10 minutes)
  DELETE FROM public.tracking_rate_limits
  WHERE window_start < now() - interval '10 minutes';

  INSERT INTO public.tracking_rate_limits (client_key_hash, window_start, request_count)
  VALUES (left(trim(p_client_key_hash), 128), v_window_start, 1)
  ON CONFLICT (client_key_hash, window_start)
  DO UPDATE SET request_count = public.tracking_rate_limits.request_count + 1
  RETURNING request_count INTO v_count;

  v_retry := greatest(
    1,
    ceil(extract(epoch FROM ((v_window_start + make_interval(secs => v_window_secs)) - now())))::integer
  );

  IF v_count > v_max THEN
    RETURN QUERY SELECT false, 0, v_retry;
  ELSE
    RETURN QUERY SELECT true, greatest(0, v_max - v_count), v_retry;
  END IF;
END;
$$;

-- ── 3. Secure Tracking Lookup RPC (service_role ONLY) ───────────────────────
-- Matches strictly by SHA-256 hash of the high-entropy tracking ID.
-- NEVER returns sequential DB IDs, owner_user_id, queue_number, order_number,
-- storage_object_path, storage_deleted_object_path, or claim_token.

CREATE OR REPLACE FUNCTION public.lookup_order_by_tracking_token_hash(
  p_tracking_token_hash text
)
RETURNS TABLE (
  document_name text,
  document_page_count integer,
  print_mode public.print_mode,
  print_sides public.print_sides,
  copies integer,
  page_range text,
  payment_status public.payment_status,
  order_status public.order_status,
  queue_status public.queue_status,
  jobs_ahead bigint,
  outcome_uncertain boolean,
  failure_reason text,
  storage_cleanup_status public.storage_cleanup_status,
  storage_cleaned_at timestamptz,
  printer_connection_status public.printer_connection_status,
  created_at timestamptz,
  claimed_at timestamptz,
  printing_at timestamptz,
  completed_at timestamptz,
  updated_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_hash text := lower(trim(coalesce(p_tracking_token_hash, '')));
BEGIN
  IF v_hash !~ '^[0-9a-f]{64}$' THEN
    RETURN;
  END IF;

  RETURN QUERY
  SELECT
    o.document_name,
    o.document_page_count,
    o.print_mode,
    o.print_sides,
    o.copies,
    o.page_range,
    o.payment_status,
    o.order_status,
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
    coalesce(q.outcome_uncertain, false) AS outcome_uncertain,
    CASE
      WHEN coalesce(q.outcome_uncertain, false) THEN
        'The print outcome could not be confirmed automatically. Please check with the print counter before resubmitting.'
      WHEN o.order_status = 'failed' OR q.queue_status = 'failed' THEN
        coalesce(nullif(trim(q.failure_reason), ''), nullif(trim(o.failure_reason), ''), 'Print job failed.')
      ELSE NULL
    END AS failure_reason,
    o.storage_cleanup_status,
    o.storage_cleaned_at,
    d.connection_status AS printer_connection_status,
    o.created_at,
    q.claimed_at,
    q.printing_at,
    q.completed_at,
    greatest(o.updated_at, coalesce(q.updated_at, o.updated_at))
  FROM public.print_orders o
  LEFT JOIN public.print_queue q ON q.order_id = o.id
  LEFT JOIN public.printer_devices d ON d.id = q.printer_device_id
  WHERE o.tracking_token_hash = v_hash
  LIMIT 1;
END;
$$;

-- ── 4. Lock Down Both New RPCs Strictly to service_role ─────────────────────

REVOKE ALL ON FUNCTION public.check_tracking_rate_limit(text, integer, integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.lookup_order_by_tracking_token_hash(text) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.check_tracking_rate_limit(text, integer, integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.lookup_order_by_tracking_token_hash(text) TO service_role;
