-- Cleanup: Remove the old 4-argument overload of transition_print_job_status
-- created in Phase 5 so PostgREST has a single unambiguous 7-argument function
-- (with optional defaults for backward compatibility).

DROP FUNCTION IF EXISTS public.transition_print_job_status(
  uuid,
  public.queue_status,
  uuid,
  text
);

