// Supabase Edge Function: agent-gateway
// ---------------------------------------------------------------------------
// Secure server-side gateway for Agent One (Windows Print Agent).
// Holds SUPABASE_SERVICE_ROLE_KEY strictly on Supabase's servers so the Windows
// PC NEVER embeds privileged credentials.
//
// Authentication:
//   Authorization: Bearer <per-device agent token>
//   Validated via SHA-256 hash lookup against public.printer_devices.agent_token_hash.
//
// Routes (POST JSON):
//   - action: "health"          -> confirms device auth & connectivity
//   - action: "heartbeat"       -> updates printer_devices status/driver/capabilities
//   - action: "claim"           -> atomically claims next paid queued job + creates a
//                                  short-lived (120s) signed URL from private bucket
//   - action: "renew_lease"     -> extends claim lease for active job
//   - action: "status"          -> transitions job status with claim_token verification;
//                                  triggers automatic PDF cleanup ONLY after confirmed completion
//   - action: "cleanup_pending" -> retries deletion of completed orders' PDFs safely
//                                  without ever re-printing
//   - action: "cleanup_order"   -> deletes the verified PDF for one completed order
//   - action: "export_backup"   -> exports non-secret order/queue/printer records
//                                  for Free-Plan local backups (no tokens, no PDFs)

import { createClient } from 'https://esm.sh/@supabase/supabase-js@2.49.1';

const SUPABASE_URL = Deno.env.get('SUPABASE_URL') ?? '';
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? '';
const STORAGE_BUCKET = 'print-documents';
const SIGNED_URL_TTL_SECONDS = 120;

const supabaseAdmin = createClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, {
  auth: { persistSession: false, autoRefreshToken: false },
});

interface CleanupResult {
  order_id: string;
  order_number?: string | null;
  cleanup_status: 'deleted' | 'failed' | 'not_required' | 'skipped';
  deleted_path?: string | null;
  already_deleted?: boolean;
  error?: string | null;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

async function sha256Hex(input: string): Promise<string> {
  const bytes = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

const ALLOWED_CLEANUP_EXTENSIONS = [
  '.pdf',
  '.jpg',
  '.jpeg',
  '.png',
  '.doc',
  '.docx',
  '.ppt',
  '.pptx',
  '.xls',
  '.xlsx',
  '.txt',
];

function validateStoragePathForSingleFile(rawPath: string): { valid: boolean; reason?: string } {
  const path = rawPath.trim();
  if (!path) {
    return { valid: false, reason: 'Empty storage_object_path.' };
  }
  if (path.startsWith('/') || path.endsWith('/')) {
    return { valid: false, reason: 'Storage path cannot start or end with "/".' };
  }
  if (path.includes('..') || path.includes('\\') || path.includes('*') || path.includes('?')) {
    return { valid: false, reason: 'Storage path contains forbidden traversal or wildcard characters.' };
  }
  if (!path.includes('/')) {
    return { valid: false, reason: 'Storage path must reference a file inside a scoped folder prefix.' };
  }
  const lower = path.toLowerCase();
  if (!ALLOWED_CLEANUP_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
    return { valid: false, reason: 'Refusing to delete unsupported storage object extension.' };
  }
  return { valid: true };
}

async function recordCleanupSafely(
  orderId: string,
  deleted: boolean,
  deletedPath: string | null,
  errorMessage: string | null
): Promise<void> {
  try {
    await supabaseAdmin.rpc('record_pdf_cleanup_result', {
      p_order_id: orderId,
      p_deleted: deleted,
      p_deleted_path: deletedPath,
      p_error: errorMessage,
    });
  } catch {
    // Never propagate cleanup bookkeeping errors into print status transitions
  }
}

async function cleanupCompletedOrderPdf(
  orderId: string,
  queueId: string | null
): Promise<CleanupResult> {
  const { data, error } = await supabaseAdmin.rpc('get_verified_cleanup_target', {
    p_order_id: orderId,
    p_queue_id: queueId,
  });

  if (error) {
    return {
      order_id: orderId,
      cleanup_status: 'skipped',
      error: `Cleanup verification RPC failed: ${error.message}`,
    };
  }

  const target = Array.isArray(data) ? data[0] : null;
  if (!target) {
    return {
      order_id: orderId,
      cleanup_status: 'skipped',
      error: 'Cleanup verification returned no row.',
    };
  }

  if (target.already_deleted) {
    return {
      order_id: target.order_id,
      order_number: target.order_number,
      cleanup_status: 'deleted',
      already_deleted: true,
    };
  }

  // Defense-in-depth verification mirroring SQL guards
  if (
    !target.eligible ||
    target.order_status !== 'completed' ||
    target.queue_status !== 'completed' ||
    target.outcome_uncertain === true ||
    Number(target.shared_path_count ?? 0) > 0
  ) {
    return {
      order_id: target.order_id,
      order_number: target.order_number,
      cleanup_status: 'skipped',
      error: String(target.reason ?? 'Order is not verified eligible for PDF deletion.'),
    };
  }

  const objectPath = String(target.storage_object_path ?? '').trim();
  const pathCheck = validateStoragePathForSingleFile(objectPath);
  if (!pathCheck.valid) {
    const reason = pathCheck.reason ?? 'Invalid storage object path.';
    await recordCleanupSafely(target.order_id, false, null, reason);
    return {
      order_id: target.order_id,
      order_number: target.order_number,
      cleanup_status: 'failed',
      error: reason,
    };
  }

  // Delete strictly this ONE verified PDF path from the private bucket
  const { error: removeErr } = await supabaseAdmin.storage
    .from(STORAGE_BUCKET)
    .remove([objectPath]);

  if (removeErr) {
    const reason = `Storage delete failed: ${removeErr.message}`;
    await recordCleanupSafely(target.order_id, false, null, reason);
    return {
      order_id: target.order_id,
      order_number: target.order_number,
      cleanup_status: 'failed',
      error: reason,
    };
  }

  await recordCleanupSafely(target.order_id, true, objectPath, null);
  return {
    order_id: target.order_id,
    order_number: target.order_number,
    cleanup_status: 'deleted',
    deleted_path: objectPath,
  };
}

async function authenticateDevice(req: Request): Promise<{ id: string; printer_name: string } | null> {
  const authHeader = req.headers.get('Authorization') ?? '';
  if (!authHeader.startsWith('Bearer ')) {
    return null;
  }

  const rawToken = authHeader.slice('Bearer '.length).trim();
  if (rawToken.length < 24) {
    return null;
  }

  const tokenHash = await sha256Hex(rawToken);
  const { data, error } = await supabaseAdmin
    .from('printer_devices')
    .select('id, printer_name')
    .eq('agent_token_hash', tokenHash)
    .maybeSingle();

  if (error || !data) {
    return null;
  }
  return data;
}

Deno.serve(async (req) => {
  if (req.method !== 'POST') {
    return jsonResponse({ error: 'Method not allowed' }, 405);
  }

  if (!SUPABASE_URL || !SUPABASE_SERVICE_ROLE_KEY) {
    return jsonResponse({ error: 'Server misconfigured' }, 500);
  }

  const device = await authenticateDevice(req);
  if (!device) {
    return jsonResponse({ error: 'Unauthorized agent token' }, 401);
  }

  let payload: Record<string, unknown>;
  try {
    payload = await req.json();
  } catch {
    return jsonResponse({ error: 'Invalid JSON payload' }, 400);
  }

  const action = String(payload.action ?? '');

  if (action === 'health') {
    return jsonResponse({
      ok: true,
      printer_device_id: device.id,
      printer_name: device.printer_name,
    });
  }

  if (action === 'heartbeat') {
    const allowedStatuses = new Set(['online', 'offline', 'busy', 'error']);
    const connectionStatus = String(payload.connection_status ?? 'offline');
    if (!allowedStatuses.has(connectionStatus)) {
      return jsonResponse({ error: 'Invalid connection_status' }, 400);
    }

    const { error } = await supabaseAdmin.rpc('record_printer_heartbeat', {
      p_printer_device_id: device.id,
      p_connection_status: connectionStatus,
      p_driver_name: typeof payload.driver_name === 'string' ? payload.driver_name : null,
      p_capabilities: payload.capabilities && typeof payload.capabilities === 'object' ? payload.capabilities : null,
    });

    if (error) {
      return jsonResponse({ error: error.message }, 500);
    }
    return jsonResponse({ ok: true });
  }

  if (action === 'claim') {
    const claimArgs: Record<string, unknown> = {
      p_printer_device_id: device.id,
    };
    if (typeof payload.agent_instance_id === 'string' && payload.agent_instance_id.trim()) {
      claimArgs.p_agent_instance_id = payload.agent_instance_id.trim().slice(0, 120);
    }
    if (typeof payload.lease_seconds === 'number' && Number.isFinite(payload.lease_seconds)) {
      claimArgs.p_lease_seconds = Math.trunc(payload.lease_seconds);
    }

    const { data, error } = await supabaseAdmin.rpc('claim_next_print_job', claimArgs);

    if (error) {
      return jsonResponse({ error: error.message }, 500);
    }

    const job = Array.isArray(data) ? data[0] : null;
    if (!job) {
      return jsonResponse({ job: null });
    }

    if (!job.storage_object_path) {
      await supabaseAdmin.rpc('transition_print_job_status', {
        p_queue_id: job.queue_id,
        p_next_status: 'failed',
        p_claim_token: job.claim_token,
        p_failure_reason: 'Order has no uploaded document path in Supabase Storage.',
        p_outcome_uncertain: false,
      });
      return jsonResponse({ job: null, error: 'Claimed job missing storage_object_path' }, 422);
    }

    const { data: signed, error: signErr } = await supabaseAdmin.storage
      .from(STORAGE_BUCKET)
      .createSignedUrl(job.storage_object_path, SIGNED_URL_TTL_SECONDS);

    if (signErr || !signed?.signedUrl) {
      await supabaseAdmin.rpc('transition_print_job_status', {
        p_queue_id: job.queue_id,
        p_next_status: 'failed',
        p_claim_token: job.claim_token,
        p_failure_reason: 'Could not generate authorized download URL for PDF.',
        p_outcome_uncertain: false,
      });
      return jsonResponse({ error: 'Signed URL generation failed' }, 500);
    }

    return jsonResponse({
      job: {
        ...job,
        signed_download_url: signed.signedUrl,
        signed_url_expires_in: SIGNED_URL_TTL_SECONDS,
      },
    });
  }

  if (action === 'status') {
    const allowedNext = new Set(['downloading', 'printing', 'completed', 'failed', 'cancelled']);
    const nextStatus = String(payload.next_status ?? '');
    if (!allowedNext.has(nextStatus)) {
      return jsonResponse({ error: 'Invalid next_status' }, 400);
    }

    const outcomeUncertain = Boolean(payload.outcome_uncertain);
    if (nextStatus === 'completed' && outcomeUncertain) {
      return jsonResponse(
        { error: 'Cannot complete a job when outcome_uncertain is true.' },
        400
      );
    }

    const { data: transitioned, error } = await supabaseAdmin.rpc('transition_print_job_status', {
      p_queue_id: payload.queue_id,
      p_next_status: nextStatus,
      p_claim_token: payload.claim_token ?? null,
      p_failure_reason: typeof payload.failure_reason === 'string' ? payload.failure_reason : null,
      p_windows_print_job_id:
        typeof payload.windows_print_job_id === 'number' ? Math.trunc(payload.windows_print_job_id) : null,
      p_windows_printer_name:
        typeof payload.windows_printer_name === 'string' ? payload.windows_printer_name : null,
      p_outcome_uncertain: outcomeUncertain,
    });

    if (error) {
      return jsonResponse({ error: error.message }, 409);
    }

    // Automatic PDF cleanup runs strictly AFTER the order is verified completed
    let cleanup: CleanupResult | null = null;

    if (nextStatus === 'completed' && transitioned?.order_id) {
      cleanup = await cleanupCompletedOrderPdf(
        String(transitioned.order_id),
        transitioned.id ? String(transitioned.id) : null
      );
    }

    return jsonResponse({ ok: true, cleanup });
  }

  if (action === 'cleanup_order') {
    const orderId = typeof payload.order_id === 'string' ? payload.order_id.trim() : '';
    const queueId = typeof payload.queue_id === 'string' ? payload.queue_id.trim() : null;
    if (!orderId) {
      return jsonResponse({ error: 'order_id is required' }, 400);
    }
    const result = await cleanupCompletedOrderPdf(orderId, queueId);
    return jsonResponse({ ok: result.cleanup_status === 'deleted', cleanup: result });
  }

  if (action === 'cleanup_pending') {
    const limit =
      typeof payload.limit === 'number' && Number.isFinite(payload.limit)
        ? Math.max(1, Math.min(20, Math.trunc(payload.limit)))
        : 5;
    const maxAttempts =
      typeof payload.max_attempts === 'number' && Number.isFinite(payload.max_attempts)
        ? Math.max(1, Math.min(10, Math.trunc(payload.max_attempts)))
        : 5;

    const { data: pending, error } = await supabaseAdmin.rpc('list_pending_pdf_cleanups', {
      p_limit: limit,
      p_max_attempts: maxAttempts,
    });

    if (error) {
      return jsonResponse({ error: error.message }, 500);
    }

    const rows = Array.isArray(pending) ? pending : [];
    const results: CleanupResult[] = [];
    for (const row of rows) {
      results.push(
        await cleanupCompletedOrderPdf(
          String(row.order_id),
          row.queue_id ? String(row.queue_id) : null
        )
      );
    }
    return jsonResponse({ ok: true, results });
  }

  if (action === 'renew_lease') {
    const { data, error } = await supabaseAdmin.rpc('renew_print_job_lease', {
      p_queue_id: payload.queue_id,
      p_claim_token: payload.claim_token,
      p_lease_seconds:
        typeof payload.lease_seconds === 'number' ? Math.trunc(payload.lease_seconds) : 180,
    });
    if (error) {
      return jsonResponse({ error: error.message }, 409);
    }
    return jsonResponse({ ok: Boolean(data) });
  }

  if (action === 'export_backup') {
    // Free-Plan safe logical snapshot (explicit non-secret columns only).
    // NEVER exports agent_token_hash, claim_token, tracking_token_hash,
    // owner_user_id emails/passwords, signed URLs, or PDF binary data.
    const rowLimit = 1000;

    const [ordersRes, queueRes, devicesRes] = await Promise.all([
      supabaseAdmin
        .from('print_orders')
        .select(
          'id, order_number, document_name, document_page_count, file_size, print_mode, print_sides, copies, page_range, payment_status, order_status, failure_reason, storage_cleanup_status, storage_cleaned_at, storage_cleanup_attempts, storage_deleted_object_path, created_at, updated_at'
        )
        .order('created_at', { ascending: false })
        .limit(rowLimit),
      supabaseAdmin
        .from('print_queue')
        .select(
          'id, order_id, queue_number, queue_status, printer_device_id, attempt_count, windows_print_job_id, windows_printer_name, outcome_uncertain, failure_reason, created_at, claimed_at, downloading_at, printing_at, completed_at, failed_at, cancelled_at, updated_at'
        )
        .order('queue_number', { ascending: false })
        .limit(rowLimit),
      supabaseAdmin
        .from('printer_devices')
        .select(
          'id, printer_name, connection_status, driver_name, capabilities, last_seen_at, created_at, updated_at'
        )
        .order('created_at', { ascending: true }),
    ]);

    if (ordersRes.error || queueRes.error || devicesRes.error) {
      return jsonResponse(
        {
          error:
            ordersRes.error?.message ??
            queueRes.error?.message ??
            devicesRes.error?.message ??
            'Database export failed',
        },
        500
      );
    }

    const orders = ordersRes.data ?? [];
    const queue = queueRes.data ?? [];
    const devices = devicesRes.data ?? [];

    return jsonResponse({
      ok: true,
      exported_at: new Date().toISOString(),
      schema_version: 1,
      truncated_limit_per_table: rowLimit,
      contains_secrets: false,
      counts: {
        print_orders: orders.length,
        print_queue: queue.length,
        printer_devices: devices.length,
      },
      data: {
        print_orders: orders,
        print_queue: queue,
        printer_devices: devices,
      },
    });
  }

  return jsonResponse({ error: `Unsupported action: ${action}` }, 400);
});

