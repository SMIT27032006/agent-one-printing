-- Phase 10 Additive Migration: Student Order Tracking & In-Site Notifications
-- ---------------------------------------------------------------------------
-- Preserves all Phase 1–9 tables, FIFO queue guarantees, Agent One RPCs, and
-- automatic PDF cleanup logic.
--
-- Security guarantees:
--   1. Strict RLS on public.student_notifications (owner-only SELECT and
--      column-restricted UPDATE on is_read/read_at ONLY).
--   2. Student tracking RPCs enforce auth.uid() ownership strictly and NEVER
--      return storage_object_path, storage_deleted_object_path, signed URLs,
--      claim tokens, agent instance IDs, or internal cleanup error traces.
--   3. PDF cleanup status is exposed separately from print order status.
--   4. Unverified/uncertain print outcomes are flagged explicitly and NEVER
--      reported as completed.

-- ── 1. Student Notifications Table ──────────────────────────────────────────

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'student_notification_type') THEN
    CREATE TYPE public.student_notification_type AS ENUM (
      'order_received',
      'printing_started',
      'printing_completed',
      'printing_failed',
      'outcome_uncertain'
    );
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS public.student_notifications (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_user_id uuid NOT NULL
    REFERENCES auth.users (id) ON DELETE CASCADE,
  order_id uuid NOT NULL
    REFERENCES public.print_orders (id) ON DELETE CASCADE,
  order_number text NOT NULL,
  notification_type public.student_notification_type NOT NULL,
  title text NOT NULL
    CHECK (char_length(trim(title)) > 0 AND char_length(title) <= 120),
  message text NOT NULL
    CHECK (char_length(trim(message)) > 0 AND char_length(message) <= 400),
  is_read boolean NOT NULL DEFAULT false,
  read_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),

  -- Prevent duplicate notifications of the same event type for the same order
  CONSTRAINT uq_student_notification_order_event UNIQUE (order_id, notification_type)
);

CREATE INDEX IF NOT EXISTS idx_student_notifications_owner_created
  ON public.student_notifications (owner_user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_student_notifications_owner_unread
  ON public.student_notifications (owner_user_id, created_at DESC)
  WHERE is_read = false;

ALTER TABLE public.student_notifications ENABLE ROW LEVEL SECURITY;

-- Explicitly restrict table privileges so students can ONLY read their own
-- notifications and update is_read / read_at (never insert, delete, or forge).
REVOKE ALL ON TABLE public.student_notifications FROM PUBLIC, anon, authenticated;
GRANT SELECT ON TABLE public.student_notifications TO authenticated;
GRANT UPDATE (is_read, read_at) ON TABLE public.student_notifications TO authenticated;

DROP POLICY IF EXISTS "Students can read own notifications" ON public.student_notifications;
CREATE POLICY "Students can read own notifications"
  ON public.student_notifications
  FOR SELECT
  TO authenticated
  USING ((select auth.uid()) = owner_user_id);

DROP POLICY IF EXISTS "Students can mark own notifications read" ON public.student_notifications;
CREATE POLICY "Students can mark own notifications read"
  ON public.student_notifications
  FOR UPDATE
  TO authenticated
  USING ((select auth.uid()) = owner_user_id)
  WITH CHECK ((select auth.uid()) = owner_user_id);

-- Add to Realtime publication if available (UI refresh hint only)
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_publication WHERE pubname = 'supabase_realtime') THEN
    IF NOT EXISTS (
      SELECT 1 FROM pg_publication_tables
      WHERE pubname = 'supabase_realtime'
        AND schemaname = 'public'
        AND tablename = 'student_notifications'
    ) THEN
      ALTER PUBLICATION supabase_realtime ADD TABLE public.student_notifications;
    END IF;
  END IF;
END $$;

-- ── 2. Server-Side Notification Trigger (Sanitized Messages Only) ───────────

CREATE OR REPLACE FUNCTION public.emit_student_order_notification()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_type public.student_notification_type;
  v_title text;
  v_message text;
  v_uncertain boolean := false;
BEGIN
  IF TG_OP = 'INSERT' THEN
    v_type := 'order_received';
    v_title := format('Order %s received', NEW.order_number);
    v_message := format(
      'Your print order for "%s" has been received.',
      left(NEW.document_name, 80)
    );
  ELSIF NEW.order_status IS NOT DISTINCT FROM OLD.order_status THEN
    RETURN NEW;
  ELSIF NEW.order_status = 'queued' THEN
    v_type := 'order_received';
    v_title := format('Order %s queued', NEW.order_number);
    v_message := format(
      'Your print order "%s" is waiting in the central FIFO print queue.',
      left(NEW.document_name, 80)
    );
  ELSIF NEW.order_status = 'printing' THEN
    v_type := 'printing_started';
    v_title := format('Printing started for %s', NEW.order_number);
    v_message := 'Your document has been sent to the printer and is now printing.';
  ELSIF NEW.order_status = 'completed' THEN
    SELECT coalesce(q.outcome_uncertain, false)
    INTO v_uncertain
    FROM public.print_queue q
    WHERE q.order_id = NEW.id;

    -- Safety guard: never notify completion if print outcome is uncertain
    IF v_uncertain THEN
      RETURN NEW;
    END IF;

    v_type := 'printing_completed';
    v_title := format('Order %s completed', NEW.order_number);
    v_message := 'Printing is confirmed complete. Your documents are ready for collection.';
  ELSIF NEW.order_status = 'failed' THEN
    SELECT coalesce(q.outcome_uncertain, false)
    INTO v_uncertain
    FROM public.print_queue q
    WHERE q.order_id = NEW.id;

    IF v_uncertain THEN
      v_type := 'outcome_uncertain';
      v_title := format('Action required: %s', NEW.order_number);
      v_message := 'The print outcome could not be confirmed automatically. Please check with the print counter before resubmitting.';
    ELSE
      v_type := 'printing_failed';
      v_title := format('Printing failed for %s', NEW.order_number);
      v_message := 'Your print job could not be completed. Please review the order status page or contact the counter.';
    END IF;
  ELSE
    RETURN NEW;
  END IF;

  INSERT INTO public.student_notifications (
    owner_user_id,
    order_id,
    order_number,
    notification_type,
    title,
    message
  )
  VALUES (
    NEW.owner_user_id,
    NEW.id,
    NEW.order_number,
    v_type,
    v_title,
    v_message
  )
  ON CONFLICT (order_id, notification_type) DO NOTHING;

  RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION public.emit_student_order_notification() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_print_orders_student_notifications ON public.print_orders;
CREATE TRIGGER trg_print_orders_student_notifications
  AFTER INSERT OR UPDATE OF order_status ON public.print_orders
  FOR EACH ROW
  EXECUTE FUNCTION public.emit_student_order_notification();

-- ── 3. Upgraded Student Order Tracking RPC (Safe Columns Only) ──────────────
-- Drops previous signature first because return table columns are extended.

DROP FUNCTION IF EXISTS public.get_student_order_tracking(text);

CREATE OR REPLACE FUNCTION public.get_student_order_tracking(p_order_number text)
RETURNS TABLE (
  order_id uuid,
  order_number text,
  document_name text,
  document_page_count integer,
  file_size bigint,
  print_mode public.print_mode,
  print_sides public.print_sides,
  copies integer,
  page_range text,
  payment_status public.payment_status,
  order_status public.order_status,
  queue_id uuid,
  queue_number bigint,
  queue_status public.queue_status,
  jobs_ahead bigint,
  estimated_wait_minutes integer,
  failure_reason text,
  outcome_uncertain boolean,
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
  v_user_id uuid := (select auth.uid());
  v_ref text := upper(trim(p_order_number));
BEGIN
  IF v_user_id IS NULL THEN
    RAISE EXCEPTION 'Authentication required to track a print order.';
  END IF;

  RETURN QUERY
  SELECT
    o.id,
    o.order_number,
    o.document_name,
    o.document_page_count,
    o.file_size,
    o.print_mode,
    o.print_sides,
    o.copies,
    o.page_range,
    o.payment_status,
    o.order_status,
    q.id,
    q.queue_number,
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
    NULL::integer AS estimated_wait_minutes,
    CASE
      WHEN coalesce(q.outcome_uncertain, false) THEN
        'The print outcome could not be confirmed automatically. Please check with the print counter before resubmitting.'
      WHEN o.order_status = 'failed' OR q.queue_status = 'failed' THEN
        coalesce(nullif(trim(q.failure_reason), ''), nullif(trim(o.failure_reason), ''), 'Print job failed.')
      ELSE NULL
    END AS failure_reason,
    coalesce(q.outcome_uncertain, false) AS outcome_uncertain,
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
  WHERE o.order_number = v_ref
    AND o.owner_user_id = v_user_id;
END;
$$;

-- ── 4. List Authenticated Student's Own Recent Orders RPC ───────────────────

CREATE OR REPLACE FUNCTION public.get_student_orders(p_limit integer DEFAULT 20)
RETURNS TABLE (
  order_id uuid,
  order_number text,
  document_name text,
  document_page_count integer,
  file_size bigint,
  print_mode public.print_mode,
  print_sides public.print_sides,
  copies integer,
  page_range text,
  payment_status public.payment_status,
  order_status public.order_status,
  queue_id uuid,
  queue_number bigint,
  queue_status public.queue_status,
  jobs_ahead bigint,
  estimated_wait_minutes integer,
  failure_reason text,
  outcome_uncertain boolean,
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
  v_user_id uuid := (select auth.uid());
BEGIN
  IF v_user_id IS NULL THEN
    RAISE EXCEPTION 'Authentication required to list print orders.';
  END IF;

  RETURN QUERY
  SELECT
    o.id,
    o.order_number,
    o.document_name,
    o.document_page_count,
    o.file_size,
    o.print_mode,
    o.print_sides,
    o.copies,
    o.page_range,
    o.payment_status,
    o.order_status,
    q.id,
    q.queue_number,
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
    NULL::integer AS estimated_wait_minutes,
    CASE
      WHEN coalesce(q.outcome_uncertain, false) THEN
        'The print outcome could not be confirmed automatically. Please check with the print counter before resubmitting.'
      WHEN o.order_status = 'failed' OR q.queue_status = 'failed' THEN
        coalesce(nullif(trim(q.failure_reason), ''), nullif(trim(o.failure_reason), ''), 'Print job failed.')
      ELSE NULL
    END AS failure_reason,
    coalesce(q.outcome_uncertain, false) AS outcome_uncertain,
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
  WHERE o.owner_user_id = v_user_id
  ORDER BY o.created_at DESC
  LIMIT greatest(1, least(50, p_limit));
END;
$$;

-- ── 5. Strict Execution Permissions ─────────────────────────────────────────

REVOKE ALL ON FUNCTION public.get_student_order_tracking(text) FROM PUBLIC, anon;
REVOKE ALL ON FUNCTION public.get_student_orders(integer) FROM PUBLIC, anon;

GRANT EXECUTE ON FUNCTION public.get_student_order_tracking(text) TO authenticated;
GRANT EXECUTE ON FUNCTION public.get_student_orders(integer) TO authenticated;
