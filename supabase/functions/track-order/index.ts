// Supabase Edge Function: track-order
// ---------------------------------------------------------------------------
// Secure, login-free order tracking endpoint.
//
// Security guarantees:
//   - No student login or account required.
//   - Accepts ONLY high-entropy random tracking IDs (TRK-XXXXX-XXXXX-XXXXX-XXXXX).
//   - Hashes tracking ID with SHA-256 and queries Postgres via service_role RPC
//     `lookup_order_by_tracking_token_hash` (plaintext token never stored).
//   - Enforces fixed-window IP-hash rate limiting (20 req / 60s) to block guessing.
//   - Returns ONLY safe non-sensitive status fields (NO sequential IDs, NO UUIDs,
//     NO private Storage paths or signed URLs, NO service-role keys).
//   - Generic 404 response for invalid or unknown tracking IDs.

import { createClient } from 'https://esm.sh/@supabase/supabase-js@2.49.1';

const SUPABASE_URL = Deno.env.get('SUPABASE_URL') ?? '';
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? '';

const TRACKING_ID_REGEX = /^TRK-[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}$/;
const RATE_LIMIT_MAX_REQUESTS = 20;
const RATE_LIMIT_WINDOW_SECONDS = 60;
a
const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*', a
  'Access-Control-Allow-Headers': 'authorization, x-client-info, apikey, content-type',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
};

const supabaseAdmin = createClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, {
  auth: { persistSession: false, autoRefreshToken: false },
});

function jsonResponse(
  body: unknown,
  status = 200,
  extraHeaders: Record<string, string> = {}
): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      ...CORS_HEADERS,
      'Content-Type': 'application/json',
      'Cache-Control': 'no-store',
      ...extraHeaders,
    },
  });
}

async function sha256Hex(input: string): Promise<string> {
  const bytes = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

function normalizeTrackingId(raw: string): string {
  return raw.trim().toUpperCase().replace(/\s+/g, '');
}

function sanitizeFailureReason(raw: unknown): string | null {
  if (typeof raw !== 'string') return null;
  const cleaned = raw
    .replace(/https?:\/\/\S+/gi, '[link removed]')
    .replace(/\b(?:direct-test|print-docs|print-documents)\/[A-Za-z0-9._\-/]+\.pdf\b/gi, '[document]')
    .replace(/Bearer\s+[A-Za-z0-9._\-]+/gi, '[redacted]')
    .replace(/\b(?:sb_secret_|sb_publishable_)[A-Za-z0-9._\-]+/gi, '[redacted]')
    .replace(/\s+/g, ' ')
    .trim();
  return cleaned || null;
}

function getClientIpCandidate(req: Request): string {
  const cfIp = req.headers.get('cf-connecting-ip')?.trim();
  if (cfIp) return cfIp;
  const forwarded = req.headers.get('x-forwarded-for')?.split(',')[0]?.trim();
  if (forwarded) return forwarded;
  const realIp = req.headers.get('x-real-ip')?.trim();
  if (realIp) return realIp;
  return 'unknown-client';
}

Deno.serve(async (req) => {
  if (req.method === 'OPTIONS') {
    return new Response('ok', { headers: CORS_HEADERS });
  }
  if (req.method !== 'POST') {
    return jsonResponse({ error: 'Method not allowed' }, 405);
  }
  if (!SUPABASE_URL || !SUPABASE_SERVICE_ROLE_KEY) {
    return jsonResponse({ error: 'Server misconfigured' }, 500);
  }

  // Hash client IP before storing in rate-limit table (no raw IP retention)
  const clientKeyHash = await sha256Hex(`track-ip:${getClientIpCandidate(req)}`);
  const { data: rlData, error: rlErr } = await supabaseAdmin.rpc('check_tracking_rate_limit', {
    p_client_key_hash: clientKeyHash,
    p_max_requests: RATE_LIMIT_MAX_REQUESTS,
    p_window_seconds: RATE_LIMIT_WINDOW_SECONDS,
  });

  if (rlErr) {
    return jsonResponse({ error: 'Unable to process tracking request right now.' }, 503);
  }

  const rlRow = Array.isArray(rlData) ? rlData[0] : null;
  if (rlRow && rlRow.allowed === false) {
    const retryAfter = String(Math.max(1, Number(rlRow.retry_after_seconds ?? 60)));
    return jsonResponse(
      { error: 'Too many tracking requests. Please wait a moment and try again.' },
      429,
      { 'Retry-After': retryAfter }
    );
  }

  let body: Record<string, unknown>;
  try {
    body = await req.json();
  } catch {
    return jsonResponse({ error: 'Invalid request payload.' }, 400);
  }

  const trackingId = normalizeTrackingId(String(body.tracking_id ?? ''));

  // Generic 404 for both malformed and unknown tracking IDs (prevents probing)
  if (!TRACKING_ID_REGEX.test(trackingId)) {
    return jsonResponse(
      { error: 'No order found for that tracking ID. Please double-check and try again.' },
      404
    );
  }

  const trackingTokenHash = await sha256Hex(trackingId);
  const { data, error } = await supabaseAdmin.rpc('lookup_order_by_tracking_token_hash', {
    p_tracking_token_hash: trackingTokenHash,
  });

  if (error) {
    return jsonResponse({ error: 'Unable to look up order status right now.' }, 500);
  }

  const row = Array.isArray(data) ? data[0] : null;
  if (!row) {
    return jsonResponse(
      { error: 'No order found for that tracking ID. Please double-check and try again.' },
      404
    );
  }

  // Strictly return ONLY necessary non-sensitive student-facing fields
  return jsonResponse({
    order: {
      document_name: String(row.document_name ?? ''),
      document_page_count: Number(row.document_page_count ?? 0),
      print_mode: row.print_mode,
      print_sides: row.print_sides,
      copies: Number(row.copies ?? 1),
      page_range: String(row.page_range ?? ''),
      payment_status: row.payment_status,
      order_status: row.order_status,
      queue_status: row.queue_status ?? null,
      jobs_ahead: row.jobs_ahead !== null && row.jobs_ahead !== undefined ? Number(row.jobs_ahead) : null,
      outcome_uncertain: Boolean(row.outcome_uncertain),
      failure_reason: sanitizeFailureReason(row.failure_reason),
      storage_cleanup_status: row.storage_cleanup_status ?? 'not_required',
      storage_cleaned_at: row.storage_cleaned_at ?? null,
      printer_connection_status: row.printer_connection_status ?? null,
      created_at: row.created_at,
      claimed_at: row.claimed_at ?? null,
      printing_at: row.printing_at ?? null,
      completed_at: row.completed_at ?? null,
      updated_at: row.updated_at,
    },
  });
});
