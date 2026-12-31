-- Device Pairing Migration: One-Time Short-Lived Pairing Codes (10 min expiry)
-- ---------------------------------------------------------------------------
-- Security guarantees:
--   1. Plaintext pairing codes are NEVER stored in Postgres — ONLY their
--      SHA-256 hex digest is stored in public.device_pairing_codes.code_hash.
--   2. Pairing codes expire automatically after 10 minutes and work ONLY ONCE
--      (atomic SELECT ... FOR UPDATE inside redeem_device_pairing_code).
--   3. All tables and RPCs are locked strictly to postgres / service_role.
--      PUBLIC, anon, and authenticated have ZERO direct access.
--   4. Successful pairing issues an individual per-device token whose SHA-256
--      hash is stored on a brand-new row in public.printer_devices.
--   5. Existing print_orders, print_queue, FIFO claiming, lease recovery, and
--      PDF cleanup workflows are completely preserved.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ── 1. Additive Metadata Columns on printer_devices ─────────────────────────

ALTER TABLE public.printer_devices
  ADD COLUMN IF NOT EXISTS device_label text,
  ADD COLUMN IF NOT EXISTS paired_at timestamptz,
  ADD COLUMN IF NOT EXISTS revoked_at timestamptz;

-- ── 2. One-Time Device Pairing Codes Table (service_role / admin ONLY) ──────

CREATE TABLE IF NOT EXISTS public.device_pairing_codes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  code_hash text NOT NULL UNIQUE
    CHECK (code_hash ~ '^[0-9a-f]{64}$'),
  device_label text NOT NULL
    CHECK (char_length(trim(device_label)) BETWEEN 1 AND 120),
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz,
  consumed_by_device_id uuid
    REFERENCES public.printer_devices (id) ON DELETE SET NULL,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),

  CONSTRAINT chk_pairing_expiry_after_create CHECK (expires_at > created_at),
  CONSTRAINT chk_pairing_expiry_max_window CHECK (expires_at <= created_at + interval '15 minutes')
);

CREATE INDEX IF NOT EXISTS idx_device_pairing_codes_active
  ON public.device_pairing_codes (expires_at ASC)
  WHERE consumed_at IS NULL AND revoked_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_device_pairing_codes_consumed_device
  ON public.device_pairing_codes (consumed_by_device_id)
  WHERE consumed_by_device_id IS NOT NULL;

ALTER TABLE public.device_pairing_codes ENABLE ROW LEVEL SECURITY;

-- Block ALL direct client access (service_role & admin bypass RLS on server)
REVOKE ALL ON TABLE public.device_pairing_codes FROM PUBLIC, anon, authenticated;

-- ── 3. Dedicated Pairing Rate-Limit Table (service_role ONLY) ───────────────

CREATE TABLE IF NOT EXISTS public.pairing_rate_limits (
  client_key_hash text NOT NULL,
  window_start timestamptz NOT NULL,
  request_count integer NOT NULL DEFAULT 1
    CHECK (request_count >= 1),
  PRIMARY KEY (client_key_hash, window_start)
);

ALTER TABLE public.pairing_rate_limits ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.pairing_rate_limits FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.check_pairing_rate_limit(
  p_client_key_hash text,
  p_max_requests integer DEFAULT 5,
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
  v_max integer := greatest(1, least(100, coalesce(p_max_requests, 5)));
  v_window_start timestamptz;
  v_count integer;
  v_retry integer;
BEGIN
  v_window_start := to_timestamp(
    floor(extract(epoch FROM now()) / v_window_secs) * v_window_secs
  );

  -- Opportunistic pruning of old rate-limit buckets (> 1 hour)
  DELETE FROM public.pairing_rate_limits
  WHERE window_start < now() - interval '1 hour';

  INSERT INTO public.pairing_rate_limits (client_key_hash, window_start, request_count)
  VALUES (left(trim(p_client_key_hash), 128), v_window_start, 1)
  ON CONFLICT (client_key_hash, window_start)
  DO UPDATE SET request_count = public.pairing_rate_limits.request_count + 1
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

-- ── 4. Admin-Only Pairing Code Generator (SQL Editor / service_role ONLY) ───
-- Returns the formatted XXXX-XXXX code ONCE. Stores strictly its SHA-256 hash.
-- Alphabet excludes ambiguous characters (0/O/1/I). 30^8 ≈ 656 billion codes.

CREATE OR REPLACE FUNCTION public.generate_device_pairing_code(
  p_device_label text DEFAULT 'Xerox Print PC'
)
RETURNS TABLE (
  pairing_code text,
  device_label text,
  expires_at timestamptz
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, extensions, pg_temp
AS $$
DECLARE
  v_alphabet constant text := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  v_label text := left(coalesce(nullif(trim(p_device_label), ''), 'Xerox Print PC'), 120);
  v_bytes bytea;
  v_raw text := '';
  v_formatted text;
  v_hash text;
  v_expires timestamptz := now() + interval '10 minutes';
  v_idx integer;
  v_attempt integer := 0;
BEGIN
  LOOP
    v_attempt := v_attempt + 1;
    IF v_attempt > 5 THEN
      RAISE EXCEPTION 'Could not generate a unique pairing code. Please try again.';
    END IF;

    v_bytes := gen_random_bytes(8);
    v_raw := '';
    FOR i IN 0..7 LOOP
      v_idx := (get_byte(v_bytes, i) % length(v_alphabet)) + 1;
      v_raw := v_raw || substr(v_alphabet, v_idx, 1);
    END LOOP;

    v_formatted := substr(v_raw, 1, 4) || '-' || substr(v_raw, 5, 4);
    v_hash := encode(digest(v_raw, 'sha256'), 'hex');

    BEGIN
      INSERT INTO public.device_pairing_codes (code_hash, device_label, expires_at)
      VALUES (v_hash, v_label, v_expires);
      EXIT;
    EXCEPTION WHEN unique_violation THEN
      CONTINUE;
    END;
  END LOOP;

  RETURN QUERY SELECT v_formatted, v_label, v_expires;
END;
$$;

-- ── 5. Atomic Pairing Code Redemption (service_role ONLY) ───────────────────
-- Validates hash, expiry (10 min), single-use, and non-revoked status inside
-- a row lock. Creates an individual printer_devices row and marks consumed.

CREATE OR REPLACE FUNCTION public.redeem_device_pairing_code(
  p_code_hash text,
  p_new_token_hash text,
  p_printer_name text DEFAULT NULL,
  p_driver_name text DEFAULT NULL
)
RETURNS TABLE (
  ok boolean,
  reason text,
  device_id uuid,
  device_label text,
  printer_name text
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, extensions, pg_temp
AS $$
DECLARE
  v_code_hash text := lower(trim(coalesce(p_code_hash, '')));
  v_token_hash text := lower(trim(coalesce(p_new_token_hash, '')));
  v_code public.device_pairing_codes;
  v_base_name text;
  v_candidate_name text;
  v_device public.printer_devices;
BEGIN
  IF v_code_hash !~ '^[0-9a-f]{64}$' THEN
    RETURN QUERY SELECT false, 'invalid'::text, NULL::uuid, NULL::text, NULL::text;
    RETURN;
  END IF;

  IF v_token_hash !~ '^[0-9a-f]{64}$' THEN
    RAISE EXCEPTION 'Invalid device token hash format.';
  END IF;

  -- Row-level lock guarantees strictly ONE concurrent caller can redeem a code
  SELECT *
  INTO v_code
  FROM public.device_pairing_codes
  WHERE code_hash = v_code_hash
  FOR UPDATE;

  IF NOT FOUND THEN
    RETURN QUERY SELECT false, 'invalid'::text, NULL::uuid, NULL::text, NULL::text;
    RETURN;
  END IF;

  IF v_code.revoked_at IS NOT NULL THEN
    RETURN QUERY SELECT false, 'revoked'::text, NULL::uuid, NULL::text, NULL::text;
    RETURN;
  END IF;

  IF v_code.consumed_at IS NOT NULL THEN
    RETURN QUERY SELECT false, 'already_used'::text, NULL::uuid, NULL::text, NULL::text;
    RETURN;
  END IF;

  IF v_code.expires_at <= now() THEN
    RETURN QUERY SELECT false, 'expired'::text, NULL::uuid, NULL::text, NULL::text;
    RETURN;
  END IF;

  -- Build a guaranteed-unique printer_name so multiple PCs never collide
  v_base_name := left(
    coalesce(nullif(trim(p_printer_name), ''), v_code.device_label, 'Agent One PC'),
    100
  );
  v_candidate_name := v_base_name;

  IF EXISTS (
    SELECT 1 FROM public.printer_devices d WHERE d.printer_name = v_candidate_name
  ) THEN
    v_candidate_name := v_base_name || ' (' || upper(encode(gen_random_bytes(4), 'hex')) || ')';
  END IF;

  INSERT INTO public.printer_devices (
    printer_name,
    device_label,
    connection_status,
    agent_token_hash,
    driver_name,
    paired_at
  )
  VALUES (
    v_candidate_name,
    v_code.device_label,
    'offline',
    v_token_hash,
    nullif(trim(coalesce(p_driver_name, '')), ''),
    now()
  )
  RETURNING * INTO v_device;

  UPDATE public.device_pairing_codes
  SET
    consumed_at = now(),
    consumed_by_device_id = v_device.id
  WHERE id = v_code.id;

  RETURN QUERY SELECT true, 'paired'::text, v_device.id, v_code.device_label, v_device.printer_name;
END;
$$;

-- ── 6. Admin Device Revocation Helper (SQL Editor / service_role ONLY) ──────
-- Immediately invalidates a device's token without deleting order history.

CREATE OR REPLACE FUNCTION public.revoke_printer_device(
  p_device_id uuid
)
RETURNS boolean
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_updated integer;
BEGIN
  UPDATE public.printer_devices
  SET
    agent_token_hash = NULL,
    connection_status = 'offline',
    revoked_at = now()
  WHERE id = p_device_id
    AND revoked_at IS NULL;

  GET DIAGNOSTICS v_updated = ROW_COUNT;
  RETURN v_updated > 0;
END;
$$;

-- ── 7. Strict Execution Lockdown (NEVER callable by anon / authenticated) ───

REVOKE ALL ON FUNCTION public.check_pairing_rate_limit(text, integer, integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.generate_device_pairing_code(text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.redeem_device_pairing_code(text, text, text, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.revoke_printer_device(uuid) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.check_pairing_rate_limit(text, integer, integer) TO service_role;
GRANT EXECUTE ON FUNCTION public.generate_device_pairing_code(text) TO service_role;
GRANT EXECUTE ON FUNCTION public.redeem_device_pairing_code(text, text, text, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.revoke_printer_device(uuid) TO service_role;
