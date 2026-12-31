-- ADMIN ONLY: Generate a one-time Agent One device pairing code.
-- Run this in Supabase Dashboard -> SQL Editor while signed in as project owner.
--
-- Security notes:
--   - The returned pairing code is shown ONCE and expires in 10 minutes.
--   - Only its SHA-256 hash is stored in the database.
--   - It works ONLY ONCE and issues an individual device credential.
--   - Replace 'Shop Xerox PC' below with a friendly label for the PC.

SELECT pairing_code, device_label, expires_at
FROM public.generate_device_pairing_code('Shop Xerox PC');
