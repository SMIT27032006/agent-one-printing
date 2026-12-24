-- Step 1 (Run FIRST by itself so Postgres commits new enum values)
-- PostgreSQL error 55P04 requires new enum values to be committed in a separate
-- transaction before indexes, CHECK constraints, or functions reference them.

ALTER TYPE public.order_status ADD VALUE IF NOT EXISTS 'downloading' AFTER 'processing';
ALTER TYPE public.queue_status ADD VALUE IF NOT EXISTS 'downloading' AFTER 'processing';
ALTER TYPE public.payment_status ADD VALUE IF NOT EXISTS 'waived_test';

