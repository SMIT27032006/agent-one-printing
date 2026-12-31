-- Device Pairing Verification Suite
-- Execute AFTER applying 202612310001_device_pairing_codes.sql.
-- Runs inside BEGIN ... ROLLBACK so NO test records persist.

BEGIN;

DO $$
DECLARE
  v_code text;
  v_label text;
  v_expires timestamptz;
  v_code_hash text;
  v_tok_hash_1 text := repeat('a', 64);
  v_tok_hash_2 text := repeat('b', 64);
  v_r1 record;
  v_r2 record;
  v_r_exp record;
  v_r_rev record;
  v_r_bad record;
  v_revoked boolean;
BEGIN
  -- 1. Generate a pairing code (expires ~10 min from now)
  SELECT g.pairing_code, g.device_label, g.expires_at
  INTO v_code, v_label, v_expires
  FROM public.generate_device_pairing_code('Test Xerox PC') g;

  ASSERT v_code ~ '^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$', 'Unexpected pairing code format: ' || v_code;
  ASSERT v_expires > now() + interval '9 minutes' AND v_expires <= now() + interval '11 minutes',
    'Expected ~10 minute expiry';

  v_code_hash := encode(extensions.digest(replace(v_code, '-', ''), 'sha256'), 'hex');

  -- 2. Verify plaintext code is NOT stored in table
  ASSERT NOT EXISTS (
    SELECT 1 FROM public.device_pairing_codes WHERE code_hash = v_code
  ), 'Plaintext code must never be stored';

  -- 3. First redemption succeeds and issues device row
  SELECT * INTO v_r1
  FROM public.redeem_device_pairing_code(v_code_hash, v_tok_hash_1, 'Xerox Test 1', 'Xerox Driver');
  ASSERT v_r1.ok = true, 'First redemption must succeed';
  ASSERT v_r1.device_id IS NOT NULL, 'device_id must be returned';

  -- 4. Second redemption of the SAME code MUST fail ('already_used')
  SELECT * INTO v_r2
  FROM public.redeem_device_pairing_code(v_code_hash, v_tok_hash_2, 'Xerox Test 2', 'Xerox Driver');
  ASSERT v_r2.ok = false AND v_r2.reason = 'already_used', 'Replay must be rejected as already_used';

  -- 5. Expired code MUST fail ('expired')
  SELECT g.pairing_code INTO v_code FROM public.generate_device_pairing_code('Expired PC') g;
  v_code_hash := encode(extensions.digest(replace(v_code, '-', ''), 'sha256'), 'hex');
  UPDATE public.device_pairing_codes
  SET expires_at = now() - interval '1 second', created_at = now() - interval '10 minutes'
  WHERE code_hash = v_code_hash;

  SELECT * INTO v_r_exp
  FROM public.redeem_device_pairing_code(v_code_hash, repeat('c', 64), 'Expired Printer', NULL);
  ASSERT v_r_exp.ok = false AND v_r_exp.reason = 'expired', 'Expired code must be rejected';

  -- 6. Revoked code MUST fail ('revoked')
  SELECT g.pairing_code INTO v_code FROM public.generate_device_pairing_code('Revoked PC') g;
  v_code_hash := encode(extensions.digest(replace(v_code, '-', ''), 'sha256'), 'hex');
  UPDATE public.device_pairing_codes SET revoked_at = now() WHERE code_hash = v_code_hash;

  SELECT * INTO v_r_rev
  FROM public.redeem_device_pairing_code(v_code_hash, repeat('d', 64), 'Revoked Printer', NULL);
  ASSERT v_r_rev.ok = false AND v_r_rev.reason = 'revoked', 'Revoked code must be rejected';

  -- 7. Invalid hash MUST fail ('invalid')
  SELECT * INTO v_r_bad
  FROM public.redeem_device_pairing_code(repeat('f', 64), repeat('e', 64), 'Bad Printer', NULL);
  ASSERT v_r_bad.ok = false AND v_r_bad.reason = 'invalid', 'Unknown hash must be rejected';

  -- 8. Revoking paired device clears its token hash
  SELECT public.revoke_printer_device(v_r1.device_id) INTO v_revoked;
  ASSERT v_revoked = true, 'Device revocation must return true';
  ASSERT EXISTS (
    SELECT 1 FROM public.printer_devices WHERE id = v_r1.device_id AND agent_token_hash IS NULL AND revoked_at IS NOT NULL
  ), 'Revoked device must have NULL token hash';

  RAISE NOTICE 'ALL DEVICE PAIRING SQL ASSERTIONS PASSED';
END $$;

ROLLBACK;
