import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { buildSync } from 'esbuild';

const root = process.cwd();
const outFile = path.join(root, 'node_modules', '.cache', 'phase10_orderTrackingUtils.mjs');
fs.mkdirSync(path.dirname(outFile), { recursive: true });

buildSync({
  entryPoints: [path.join(root, 'src', 'utils', 'orderTrackingUtils.ts')],
  bundle: true,
  format: 'esm',
  platform: 'neutral',
  outfile: outFile,
});

const {
  buildNotificationsForTrackedOrder,
  buildOrderTimeline,
  getPrinterNoticeMessage,
  isOrderConfirmedCompleted,
  isOrderOutcomeUncertain,
  isValidTrackingIdFormat,
  normalizeTrackingId,
  parseTrackingHashParam,
  sanitizeStudentMessage,
} = await import(`file:///${outFile.replaceAll('\\', '/')}`);

const SAMPLE_TID = 'TRK-ABCDE-FGHJK-LMNPQ-RSTUV';
const OTHER_TID = 'TRK-23456-789AB-CDEFG-HJKLM';

function makeOrder(overrides = {}) {
  return {
    document_name: 'Assignment.pdf',
    document_page_count: 5,
    print_mode: 'black_white',
    print_sides: 'double',
    copies: 2,
    page_range: '1-5',
    payment_status: 'waived_test',
    order_status: 'queued',
    queue_status: 'queued',
    jobs_ahead: 1,
    outcome_uncertain: false,
    failure_reason: null,
    storage_cleanup_status: 'not_required',
    storage_cleaned_at: null,
    printer_connection_status: 'online',
    created_at: '2026-12-24T08:00:00Z',
    claimed_at: null,
    printing_at: null,
    completed_at: null,
    updated_at: '2026-12-24T08:01:00Z',
    ...overrides,
  };
}

test('validates cryptographically formatted tracking IDs and rejects sequential/invalid IDs', () => {
  assert.equal(isValidTrackingIdFormat(SAMPLE_TID), true);
  assert.equal(isValidTrackingIdFormat('  trk-abcde-fghjk-lmnpq-rstuv '), true);
  assert.equal(normalizeTrackingId(' trk-abcde-fghjk-lmnpq-rstuv '), SAMPLE_TID);
  // Sequential IDs, ambiguous chars (0/1/I/O), and SQL payloads must be rejected
  assert.equal(isValidTrackingIdFormat('XP-000001'), false);
  assert.equal(isValidTrackingIdFormat('12345'), false);
  assert.equal(isValidTrackingIdFormat('TRK-00000-11111-IIIII-OOOOO'), false);
  assert.equal(isValidTrackingIdFormat('TRK-ABCDE-FGHJK-LMNPQ-RSTU'), false);
  assert.equal(isValidTrackingIdFormat("' OR 1=1 --"), false);
});

test('deep-link parser reads #track?tid=... and ignores invalid params', () => {
  assert.equal(parseTrackingHashParam(`#track?tid=${SAMPLE_TID.toLowerCase()}`), SAMPLE_TID);
  assert.equal(parseTrackingHashParam('#track?tid=XP-000012'), null);
  assert.equal(parseTrackingHashParam('#track'), null);
});

test('timeline covers all required states and keeps PDF cleanup separate from print status', () => {
  const queued = buildOrderTimeline(makeOrder());
  assert.equal(queued.confirmedCompleted, false);
  assert.deepEqual(
    queued.steps.map((s) => s.label),
    ['Order Submitted', 'Waiting in Queue', 'Processing', 'Printing', 'Printing Completed']
  );
  assert.deepEqual(
    queued.steps.map((s) => s.state),
    ['done', 'active', 'upcoming', 'upcoming', 'upcoming']
  );

  // Completed with failed cleanup MUST remain confirmed completed
  const completed = makeOrder({
    order_status: 'completed',
    queue_status: 'completed',
    jobs_ahead: null,
    claimed_at: '2026-12-24T08:02:00Z',
    printing_at: '2026-12-24T08:03:00Z',
    completed_at: '2026-12-24T08:04:00Z',
    storage_cleanup_status: 'failed',
  });
  assert.equal(isOrderConfirmedCompleted(completed), true);
  assert.deepEqual(
    buildOrderTimeline(completed).steps.map((s) => s.state),
    ['done', 'done', 'done', 'done', 'done']
  );

  // Never completed if outcome_uncertain is true
  assert.equal(
    isOrderConfirmedCompleted(makeOrder({ order_status: 'completed', queue_status: 'completed', outcome_uncertain: true })),
    false
  );

  // Failed & Uncertain exception states
  const failedTl = buildOrderTimeline(
    makeOrder({ order_status: 'failed', queue_status: 'failed', claimed_at: '2026-12-24T08:02:00Z', failure_reason: 'Corrupted PDF' })
  );
  assert.equal(failedTl.terminalException?.kind, 'failed');

  const uncertainOrder = makeOrder({
    order_status: 'failed',
    queue_status: 'failed',
    claimed_at: '2026-12-24T08:02:00Z',
    printing_at: '2026-12-24T08:03:00Z',
    outcome_uncertain: true,
  });
  assert.equal(isOrderOutcomeUncertain(uncertainOrder), true);
  assert.equal(buildOrderTimeline(uncertainOrder).terminalException?.kind, 'uncertain');
});

test('printer unavailable notices and message sanitization work without leaking secrets', () => {
  assert.equal(getPrinterNoticeMessage(makeOrder({ printer_connection_status: 'offline' }))?.severity, 'warning');
  assert.equal(getPrinterNoticeMessage(makeOrder({ printer_connection_status: 'error' }))?.severity, 'error');

  const dirty =
    'Bad path direct-test/file.pdf https://x.supabase.co/storage/v1/object/sign/print-documents/a.pdf?token=secret Bearer tok123 sb_secret_xyz';
  const cleaned = sanitizeStudentMessage(dirty);
  assert.equal(cleaned.includes('file.pdf'), false);
  assert.equal(cleaned.includes('https://'), false);
  assert.equal(cleaned.includes('tok123'), false);
  assert.equal(cleaned.includes('sb_secret_xyz'), false);
});

test('notifications are strictly scoped to the tracked order and cover all event types', () => {
  const nDone = buildNotificationsForTrackedOrder(
    SAMPLE_TID,
    makeOrder({
      order_status: 'completed',
      queue_status: 'completed',
      printing_at: '2026-12-24T08:03:00Z',
      completed_at: '2026-12-24T08:04:00Z',
    }),
    new Set()
  );
  assert.deepEqual(
    new Set(nDone.map((n) => n.notification_type)),
    new Set(['order_received', 'printing_started', 'printing_completed'])
  );
  assert.equal(nDone.every((n) => n.tracking_id === SAMPLE_TID), true);

  const nOther = buildNotificationsForTrackedOrder(
    OTHER_TID,
    makeOrder({ order_status: 'failed', queue_status: 'failed', outcome_uncertain: true }),
    new Set()
  );
  assert.equal(nOther.some((n) => n.notification_type === 'outcome_uncertain'), true);
  assert.equal(nOther.some((n) => n.tracking_id === SAMPLE_TID), false);
});

test('login-free SQL migration and Edge Functions enforce hashing, rate limits, and zero ID leakage', () => {
  const sql = fs.readFileSync(
    path.join(root, 'supabase', 'migrations', '202612240002_login_free_tracking.sql'),
    'utf8'
  );
  const trackFn = fs.readFileSync(
    path.join(root, 'supabase', 'functions', 'track-order', 'index.ts'),
    'utf8'
  );
  const submitFn = fs.readFileSync(
    path.join(root, 'supabase', 'functions', 'submit-test-order', 'index.ts'),
    'utf8'
  );
  const trackPage = fs.readFileSync(
    path.join(root, 'src', 'pages', 'QueueTrackingPage.tsx'),
    'utf8'
  );

  // SQL safety checks
  assert.equal((sql.match(/\$\$/g) ?? []).length % 2, 0);
  assert.match(sql, /tracking_token_hash text UNIQUE/);
  assert.match(sql, /ALTER TABLE public\.tracking_rate_limits ENABLE ROW LEVEL SECURITY;/);
  assert.match(sql, /REVOKE ALL ON TABLE public\.tracking_rate_limits FROM PUBLIC, anon, authenticated;/);
  assert.match(sql, /REVOKE ALL ON FUNCTION public\.check_tracking_rate_limit\(text, integer, integer\) FROM PUBLIC, anon, authenticated;/);
  assert.match(sql, /REVOKE ALL ON FUNCTION public\.lookup_order_by_tracking_token_hash\(text\) FROM PUBLIC, anon, authenticated;/);
  assert.match(sql, /GRANT EXECUTE ON FUNCTION public\.check_tracking_rate_limit\(text, integer, integer\) TO service_role;/);
  assert.match(sql, /GRANT EXECUTE ON FUNCTION public\.lookup_order_by_tracking_token_hash\(text\) TO service_role;/);

  // Ensure lookup RPC does NOT return sequential IDs or storage paths
  const rpcBody = sql.slice(sql.indexOf('CREATE OR REPLACE FUNCTION public.lookup_order_by_tracking_token_hash'));
  assert.equal(rpcBody.includes('o.order_number'), false);
  assert.equal(rpcBody.includes('o.id,'), false);
  assert.equal(rpcBody.includes('o.storage_object_path'), false);
  assert.equal(rpcBody.includes('q.queue_number,'), false);

  // Edge Function checks
  assert.match(trackFn, /check_tracking_rate_limit/);
  assert.match(trackFn, /lookup_order_by_tracking_token_hash/);
  assert.match(trackFn, /Retry-After/);
  assert.match(trackFn, /Cache-Control.*no-store/);
  assert.match(submitFn, /crypto\.getRandomValues/);
  assert.match(submitFn, /tracking_token_hash/);
  const startIdx = submitFn.indexOf('return jsonResponse({\n    tracking_id:');
  const submitResponseBlock =
    startIdx !== -1
      ? submitFn.slice(startIdx, submitFn.indexOf('});', startIdx) + 3)
      : submitFn.slice(submitFn.indexOf('tracking_id: trackingId'));
  assert.equal(submitResponseBlock.includes('storage_object_path'), false);
  assert.equal(submitResponseBlock.includes('order_id'), false);
  assert.equal(submitResponseBlock.includes('order_number'), false);
  assert.equal(submitResponseBlock.includes('queue_number'), false);

  // UI confirms zero student login/registration
  assert.equal(trackPage.toLowerCase().includes('sign in'), false);
  assert.equal(trackPage.toLowerCase().includes('password'), false);
  assert.equal(trackPage.toLowerCase().includes('register'), false);
});
