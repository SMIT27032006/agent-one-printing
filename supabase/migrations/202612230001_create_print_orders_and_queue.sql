-- Phase 5 Migration 1: Canonical Schema for print_orders, print_queue & printer_devices
-- ---------------------------------------------------------------------------
-- Design guarantees:
--   1. Metadata only — PDF binary files are NEVER stored inside database rows.
--   2. Separate payment_status and order_status/queue_status lifecycles.
--   3. Concurrency-safe unique FIFO queue ticket numbers via PostgreSQL sequence.
--   4. Single active print job guarantee enforced by a partial unique index.
--   5. Ready for future Supabase Storage & authenticated Print Agent integration.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ── Enum Types ──────────────────────────────────────────────────────────────

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'print_mode') THEN
    CREATE TYPE public.print_mode AS ENUM ('black_white', 'colour');
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'print_sides') THEN
    CREATE TYPE public.print_sides AS ENUM ('single', 'double');
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'payment_status') THEN
    CREATE TYPE public.payment_status AS ENUM (
      'awaiting_payment',
      'paid',
      'failed',
      'refunded'
    );
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'order_status') THEN
    CREATE TYPE public.order_status AS ENUM (
      'awaiting_payment',
      'paid',
      'queued',
      'processing',
      'printing',
      'completed',
      'failed',
      'cancelled'
    );
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'queue_status') THEN
    CREATE TYPE public.queue_status AS ENUM (
      'queued',
      'processing',
      'printing',
      'completed',
      'failed',
      'cancelled'
    );
  END IF;

  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'printer_connection_status') THEN
    CREATE TYPE public.printer_connection_status AS ENUM (
      'online',
      'offline',
      'busy',
      'error'
    );
  END IF;
END $$;

-- ── Sequences ───────────────────────────────────────────────────────────────

-- Human-readable unique order reference (e.g. XP-000001)
CREATE SEQUENCE IF NOT EXISTS public.print_order_number_seq
  AS bigint
  START WITH 1
  INCREMENT BY 1
  NO CYCLE;

-- Strictly monotonic FIFO queue ticket numbers (safe under concurrent submissions)
CREATE SEQUENCE IF NOT EXISTS public.print_queue_number_seq
  AS bigint
  START WITH 1
  INCREMENT BY 1
  NO CYCLE;

-- ── updated_at Trigger Function ─────────────────────────────────────────────

CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$;

-- ── Table A: print_orders ───────────────────────────────────────────────────
-- Stores order metadata only. PDF files will reside in Supabase Storage later.

CREATE TABLE IF NOT EXISTS public.print_orders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_number text NOT NULL UNIQUE
    DEFAULT ('XP-' || lpad(nextval('public.print_order_number_seq')::text, 6, '0')),
  owner_user_id uuid NOT NULL DEFAULT auth.uid()
    REFERENCES auth.users (id) ON DELETE RESTRICT,
  document_name text NOT NULL
    CHECK (char_length(trim(document_name)) > 0 AND char_length(document_name) <= 255),
  document_page_count integer NOT NULL
    CHECK (document_page_count > 0),
  file_size bigint NOT NULL
    CHECK (file_size > 0),
  print_mode public.print_mode NOT NULL,
  print_sides public.print_sides NOT NULL,
  copies integer NOT NULL
    CHECK (copies >= 1 AND copies <= 999),
  page_range text NOT NULL
    CHECK (char_length(trim(page_range)) > 0 AND char_length(page_range) <= 255),
  storage_object_path text,
  payment_status public.payment_status NOT NULL DEFAULT 'awaiting_payment',
  order_status public.order_status NOT NULL DEFAULT 'awaiting_payment',
  failure_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),

  -- Database-level guarantee: unpaid orders can never enter or advance through the queue.
  CONSTRAINT chk_paid_before_queue_or_dispatch CHECK (
    order_status NOT IN ('queued', 'processing', 'printing', 'completed')
    OR payment_status = 'paid'
  )
);

CREATE INDEX IF NOT EXISTS idx_print_orders_owner_created
  ON public.print_orders (owner_user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_print_orders_status_created
  ON public.print_orders (order_status, created_at ASC);

DROP TRIGGER IF EXISTS trg_print_orders_updated_at ON public.print_orders;
CREATE TRIGGER trg_print_orders_updated_at
  BEFORE UPDATE ON public.print_orders
  FOR EACH ROW
  EXECUTE FUNCTION public.set_updated_at();

-- ── Table C (created before FK back-ref): printer_devices ───────────────────
-- Tracks physical printer device registration. Defaults to 'offline' with NULL
-- last_seen_at so no fake connectivity is ever represented.

CREATE TABLE IF NOT EXISTS public.printer_devices (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  printer_name text NOT NULL UNIQUE
    CHECK (char_length(trim(printer_name)) > 0 AND char_length(printer_name) <= 120),
  connection_status public.printer_connection_status NOT NULL DEFAULT 'offline',
  current_job_id uuid UNIQUE,
  last_seen_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

DROP TRIGGER IF EXISTS trg_printer_devices_updated_at ON public.printer_devices;
CREATE TRIGGER trg_printer_devices_updated_at
  BEFORE UPDATE ON public.printer_devices
  FOR EACH ROW
  EXECUTE FUNCTION public.set_updated_at();

-- ── Table B: print_queue ────────────────────────────────────────────────────
-- Central FIFO print queue. Only verified paid orders are admitted here.

CREATE TABLE IF NOT EXISTS public.print_queue (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id uuid NOT NULL UNIQUE
    REFERENCES public.print_orders (id) ON DELETE RESTRICT,
  queue_number bigint NOT NULL UNIQUE,
  queue_status public.queue_status NOT NULL DEFAULT 'queued',
  printer_device_id uuid
    REFERENCES public.printer_devices (id) ON DELETE SET NULL,
  claim_token uuid,
  attempt_count integer NOT NULL DEFAULT 0
    CHECK (attempt_count >= 0),
  failure_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  claimed_at timestamptz,
  printing_at timestamptz,
  completed_at timestamptz,
  failed_at timestamptz,
  cancelled_at timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now(),

  CONSTRAINT chk_claimed_has_timestamp CHECK (
    queue_status NOT IN ('processing', 'printing') OR claimed_at IS NOT NULL
  ),
  CONSTRAINT chk_completed_has_timestamp CHECK (
    queue_status <> 'completed' OR completed_at IS NOT NULL
  ),
  CONSTRAINT chk_failed_has_timestamp CHECK (
    queue_status <> 'failed' OR failed_at IS NOT NULL
  ),
  CONSTRAINT chk_cancelled_has_timestamp CHECK (
    queue_status <> 'cancelled' OR cancelled_at IS NOT NULL
  )
);

-- Add deferred circular foreign key printer_devices.current_job_id -> print_queue.id
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM information_schema.table_constraints
    WHERE constraint_schema = 'public'
      AND table_name = 'printer_devices'
      AND constraint_name = 'fk_printer_devices_current_job'
  ) THEN
    ALTER TABLE public.printer_devices
      ADD CONSTRAINT fk_printer_devices_current_job
      FOREIGN KEY (current_job_id)
      REFERENCES public.print_queue (id)
      ON DELETE SET NULL;
  END IF;
END $$;

-- CRITICAL SINGLE-PRINTER INVARIANT:
-- Guarantees at the database level that at most ONE job across the platform
-- can be actively 'processing' or 'printing' on the single Xerox printer.
CREATE UNIQUE INDEX IF NOT EXISTS uq_print_queue_single_active_job
  ON public.print_queue ((true))
  WHERE queue_status IN ('processing', 'printing');

-- Fast FIFO dequeue index for next eligible queued job
CREATE INDEX IF NOT EXISTS idx_print_queue_fifo_queued
  ON public.print_queue (queue_number ASC)
  WHERE queue_status = 'queued';

-- Fast dynamic "jobs ahead" calculation index
CREATE INDEX IF NOT EXISTS idx_print_queue_active_positions
  ON public.print_queue (queue_number ASC)
  WHERE queue_status IN ('queued', 'processing', 'printing');

-- Foreign key lookup index
CREATE INDEX IF NOT EXISTS idx_print_queue_printer_device
  ON public.print_queue (printer_device_id)
  WHERE printer_device_id IS NOT NULL;

DROP TRIGGER IF EXISTS trg_print_queue_updated_at ON public.print_queue;
CREATE TRIGGER trg_print_queue_updated_at
  BEFORE UPDATE ON public.print_queue
  FOR EACH ROW
  EXECUTE FUNCTION public.set_updated_at();

-- ── Supabase Realtime Publication (Safe Guarded Setup) ──────────────────────
-- Realtime is used strictly for live UI refresh hints; PostgreSQL remains
-- the sole authority for FIFO ordering and job claiming.

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_publication WHERE pubname = 'supabase_realtime') THEN
    IF NOT EXISTS (
      SELECT 1 FROM pg_publication_tables
      WHERE pubname = 'supabase_realtime' AND schemaname = 'public' AND tablename = 'print_orders'
    ) THEN
      ALTER PUBLICATION supabase_realtime ADD TABLE public.print_orders;
    END IF;

    IF NOT EXISTS (
      SELECT 1 FROM pg_publication_tables
      WHERE pubname = 'supabase_realtime' AND schemaname = 'public' AND tablename = 'print_queue'
    ) THEN
      ALTER PUBLICATION supabase_realtime ADD TABLE public.print_queue;
    END IF;
  END IF;
END $$;
