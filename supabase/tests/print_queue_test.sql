-- Phase 5 Database Verification Test Suite
-- Execute AFTER applying:
--   supabase/migrations/202612230001_create_print_orders_and_queue.sql
--   supabase/migrations/202612230002_queue_functions_and_rls.sql
--
-- Runs inside BEGIN ... ROLLBACK so no test records persist in the database.

BEGIN;

DO $$
DECLARE
  v_student_a uuid := '00000000-0000-0000-0000-0000000000a1';
  v_student_b uuid := '00000000-0000-0000-0000-0000000000b2';
  v_device_id uuid;
  v_order_unpaid uuid;
  v_order_1 uuid;
  v_order_2 uuid;
  v_order_3 uuid;
  v_order_cancelled uuid;
  v_num_1 text;
  v_num_2 text;
  v_num_3 text;
  v_q1 public.print_queue;
  v_q1_dup public.print_queue;
  v_q2 public.print_queue;
  v_q3 public.print_queue;
  v_q_cancel public.print_queue;
  v_claim_1 record;
  v_claim_2 record;
  v_claim_3 record;
  v_jobs_ahead bigint;
  v_current_job uuid;
  v_count integer;
  v_blocked boolean;
BEGIN
  -- Synthetic test users (rolled back at end of script)
  INSERT INTO auth.users (id, email)
  VALUES
    (v_student_a, 'student-a@test.invalid'),
    (v_student_b, 'student-b@test.invalid')
  ON CONFLICT (id) DO NOTHING;

  INSERT INTO public.printer_devices (printer_name, connection_status)
  VALUES ('TEST-DEVICE-ONLY', 'offline')
  RETURNING id INTO v_device_id;

  -- Seed orders: 1 unpaid, 3 paid, 1 paid-then-cancelled
  INSERT INTO public.print_orders (
    owner_user_id, document_name, document_page_count, file_size,
    print_mode, print_sides, copies, page_range, payment_status, order_status
  ) VALUES (
    v_student_a, 'unpaid.pdf', 3, 10240,
    'black_white', 'single', 1, '1-3', 'awaiting_payment', 'awaiting_payment'
  ) RETURNING id INTO v_order_unpaid;

  INSERT INTO public.print_orders (
    owner_user_id, document_name, document_page_count, file_size,
    print_mode, print_sides, copies, page_range, payment_status, order_status
  ) VALUES (
    v_student_a, 'first.pdf', 4, 20480,
    'black_white', 'single', 1, '1-4', 'paid', 'paid'
  ) RETURNING id, order_number INTO v_order_1, v_num_1;

  INSERT INTO public.print_orders (
    owner_user_id, document_name, document_page_count, file_size,
    print_mode, print_sides, copies, page_range, payment_status, order_status
  ) VALUES (
    v_student_b, 'second.pdf', 2, 15360,
    'colour', 'double', 2, '1-2', 'paid', 'paid'
  ) RETURNING id, order_number INTO v_order_2, v_num_2;

  INSERT INTO public.print_orders (
    owner_user_id, document_name, document_page_count, file_size,
    print_mode, print_sides, copies, page_range, payment_status, order_status
  ) VALUES (
    v_student_a, 'cancelled.pdf', 2, 8192,
    'black_white', 'single', 1, '1-2', 'paid', 'paid'
  ) RETURNING id INTO v_order_cancelled;

  INSERT INTO public.print_orders (
    owner_user_id, document_name, document_page_count, file_size,
    print_mode, print_sides, copies, page_range, payment_status, order_status
  ) VALUES (
    v_student_a, 'third.pdf', 1, 4096,
    'black_white', 'single', 1, '1', 'paid', 'paid'
  ) RETURNING id, order_number INTO v_order_3, v_num_3;

  -- TEST 1: Unpaid order rejected by admit_paid_order_to_queue
  v_blocked := false;
  BEGIN
    PERFORM public.admit_paid_order_to_queue(v_order_unpaid);
  EXCEPTION WHEN OTHERS THEN
    v_blocked := true;
  END;
  IF NOT v_blocked THEN
    RAISE EXCEPTION 'FAIL [1]: unpaid order entered print_queue';
  END IF;

  -- TEST 2: Unpaid order rejected by CHECK constraint
  v_blocked := false;
  BEGIN
    UPDATE public.print_orders SET order_status = 'queued' WHERE id = v_order_unpaid;
  EXCEPTION WHEN check_violation THEN
    v_blocked := true;
  END;
  IF NOT v_blocked THEN
    RAISE EXCEPTION 'FAIL [2]: CHECK constraint allowed unpaid order to be queued';
  END IF;

  -- TEST 3: Unique strictly monotonic FIFO queue numbers
  v_q1 := public.admit_paid_order_to_queue(v_order_1);
  v_q2 := public.admit_paid_order_to_queue(v_order_2);
  v_q_cancel := public.admit_paid_order_to_queue(v_order_cancelled);
  v_q3 := public.admit_paid_order_to_queue(v_order_3);

  IF NOT (
    v_q1.queue_number < v_q2.queue_number
    AND v_q2.queue_number < v_q_cancel.queue_number
    AND v_q_cancel.queue_number < v_q3.queue_number
  ) THEN
    RAISE EXCEPTION 'FAIL [3]: queue numbers are not strictly increasing FIFO';
  END IF;

  -- TEST 4: Duplicate admission is idempotent
  v_q1_dup := public.admit_paid_order_to_queue(v_order_1);
  IF v_q1_dup.id <> v_q1.id OR v_q1_dup.queue_number <> v_q1.queue_number THEN
    RAISE EXCEPTION 'FAIL [4]: duplicate queue admission created duplicate entry';
  END IF;

  -- TEST 5: Atomic FIFO claiming picks oldest paid queued job first
  SELECT * INTO v_claim_1 FROM public.claim_next_print_job(v_device_id);
  IF v_claim_1.order_id <> v_order_1 OR v_claim_1.queue_number <> v_q1.queue_number THEN
    RAISE EXCEPTION 'FAIL [5]: FIFO claim did not select oldest queued job';
  END IF;

  -- TEST 6: Single-active-job lock prevents simultaneous second claim
  SELECT * INTO v_claim_2 FROM public.claim_next_print_job(v_device_id);
  IF v_claim_2.queue_id IS NOT NULL THEN
    RAISE EXCEPTION 'FAIL [6]: second claim succeeded while job 1 was active';
  END IF;

  -- TEST 7: Partial unique index prevents direct duplicate processing rows
  v_blocked := false;
  BEGIN
    UPDATE public.print_queue SET queue_status = 'processing', claimed_at = now() WHERE id = v_q2.id;
  EXCEPTION WHEN unique_violation THEN
    v_blocked := true;
  END;
  IF NOT v_blocked THEN
    RAISE EXCEPTION 'FAIL [7]: partial unique index allowed two active jobs';
  END IF;

  -- TEST 8: Failed job remains persisted with failure_reason & releases device
  PERFORM public.transition_print_job_status(v_claim_1.queue_id, 'printing', v_claim_1.claim_token);
  PERFORM public.transition_print_job_status(v_claim_1.queue_id, 'failed', v_claim_1.claim_token, 'Test failure reason');

  SELECT count(*) INTO v_count
  FROM public.print_queue
  WHERE id = v_claim_1.queue_id
    AND queue_status = 'failed'
    AND failure_reason = 'Test failure reason'
    AND failed_at IS NOT NULL;
  IF v_count <> 1 THEN
    RAISE EXCEPTION 'FAIL [8]: failed job was not preserved';
  END IF;

  SELECT current_job_id INTO v_current_job FROM public.printer_devices WHERE id = v_device_id;
  IF v_current_job IS NOT NULL THEN
    RAISE EXCEPTION 'FAIL [8b]: printer_devices.current_job_id was not cleared on failure';
  END IF;

  -- TEST 9: Cancelled job is never dispatched
  PERFORM public.transition_print_job_status(v_q_cancel.id, 'cancelled');
  SELECT * INTO v_claim_2 FROM public.claim_next_print_job(v_device_id);
  IF v_claim_2.order_id <> v_order_2 THEN
    RAISE EXCEPTION 'FAIL [9a]: expected order 2 to be claimed next';
  END IF;
  PERFORM public.transition_print_job_status(v_claim_2.queue_id, 'printing', v_claim_2.claim_token);
  PERFORM public.transition_print_job_status(v_claim_2.queue_id, 'completed', v_claim_2.claim_token);

  SELECT * INTO v_claim_3 FROM public.claim_next_print_job(v_device_id);
  IF v_claim_3.order_id <> v_order_3 THEN
    RAISE EXCEPTION 'FAIL [9b]: cancelled job was dispatched or FIFO skipped order 3';
  END IF;

  -- Verify 0 jobs ahead for job 3 when it is active
  SELECT count(*) INTO v_jobs_ahead
  FROM public.print_queue q_ahead
  WHERE q_ahead.queue_status IN ('queued', 'processing', 'printing')
    AND q_ahead.queue_number < v_q3.queue_number;
  IF v_jobs_ahead <> 0 THEN
    RAISE EXCEPTION 'FAIL [9c]: expected 0 jobs ahead for order 3, got %', v_jobs_ahead;
  END IF;

  -- TEST 10: RLS isolation & privilege restrictions
  PERFORM set_config('request.jwt.claims', json_build_object('sub', v_student_a::text, 'role', 'authenticated')::text, true);
  SET LOCAL ROLE authenticated;

  SELECT count(*) INTO v_count FROM public.get_student_order_tracking(v_num_3);
  IF v_count <> 1 THEN
    RAISE EXCEPTION 'FAIL [10a]: student A could not track own order %', v_num_3;
  END IF;

  SELECT count(*) INTO v_count FROM public.get_student_order_tracking(v_num_2);
  IF v_count <> 0 THEN
    RAISE EXCEPTION 'FAIL [10b]: student A accessed student B order %', v_num_2;
  END IF;

  v_blocked := false;
  BEGIN
    UPDATE public.print_orders SET payment_status = 'paid' WHERE id = v_order_unpaid;
    GET DIAGNOSTICS v_count = ROW_COUNT;
    IF v_count = 0 THEN v_blocked := true; END IF;
  EXCEPTION WHEN insufficient_privilege THEN
    v_blocked := true;
  END;
  IF NOT v_blocked THEN
    RAISE EXCEPTION 'FAIL [10c]: student modified payment_status directly';
  END IF;

  v_blocked := false;
  BEGIN
    INSERT INTO public.print_queue (order_id, queue_number, queue_status)
    VALUES (v_order_unpaid, 999999, 'queued');
  EXCEPTION WHEN insufficient_privilege THEN
    v_blocked := true;
  END;
  IF NOT v_blocked THEN
    RAISE EXCEPTION 'FAIL [10d]: student inserted into print_queue directly';
  END IF;

  v_blocked := false;
  BEGIN
    PERFORM * FROM public.claim_next_print_job(v_device_id);
  EXCEPTION WHEN insufficient_privilege THEN
    v_blocked := true;
  END;
  IF NOT v_blocked THEN
    RAISE EXCEPTION 'FAIL [10e]: student executed claim_next_print_job';
  END IF;

  v_blocked := false;
  BEGIN
    PERFORM * FROM public.printer_devices;
  EXCEPTION WHEN insufficient_privilege THEN
    v_blocked := true;
  END;
  IF NOT v_blocked THEN
    RAISE EXCEPTION 'FAIL [10f]: student read printer_devices directly';
  END IF;

  RESET ROLE;
  RAISE NOTICE 'ALL PHASE 5 PRINT QUEUE TESTS PASSED.';
END $$;

ROLLBACK;
