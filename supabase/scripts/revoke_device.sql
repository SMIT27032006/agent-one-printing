-- ADMIN ONLY: Inspect paired devices and optionally revoke a lost/old PC.
-- Run in Supabase Dashboard -> SQL Editor.

-- 1. List paired devices (NEVER shows any token or hash)
SELECT id, device_label, printer_name, connection_status, paired_at, last_seen_at, revoked_at
FROM public.printer_devices
ORDER BY created_at DESC;

-- 2. To revoke one device immediately (uncomment and paste its UUID):
-- SELECT public.revoke_printer_device('00000000-0000-0000-0000-000000000000');
