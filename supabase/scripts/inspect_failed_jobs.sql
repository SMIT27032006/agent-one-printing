-- Read-only inspection query for failed & uncertain jobs.
-- Safe to run anytime in Supabase Dashboard -> SQL Editor (modifies NOTHING).

SELECT
  o.order_number,
  q.queue_number,
  o.document_name,
  o.document_page_count,
  o.print_mode,
  o.print_sides,
  o.copies,
  o.page_range,
  o.payment_status,
  o.order_status,
  q.queue_status,
  q.outcome_uncertain,
  q.windows_printer_name,
  q.windows_print_job_id,
  q.attempt_count,
  q.failure_reason,
  q.claimed_at,
  q.failed_at
FROM public.print_queue q
INNER JOIN public.print_orders o ON o.id = q.order_id
WHERE q.queue_status = 'failed'
   OR q.outcome_uncertain = true
ORDER BY q.queue_number ASC;

