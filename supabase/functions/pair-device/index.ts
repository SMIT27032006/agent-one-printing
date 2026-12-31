// Supabase Edge Function: pair-device
// ---------------------------------------------------------------------------
// Secure one-time pairing endpoint for Agent One (Windows Print Agent).
// Holds SUPABASE_SERVICE_ROLE_KEY strictly on Supabase's servers.
//
// Security guarantees:
//   - Accepts ONLY a short-lived (10 min), single-use admin pairing code.
//   - Never stores plaintext pairing codes or plaintext device tokens.
//   - Strict IP-hash rate limiting (5 attempts / 60s) blocks code guessing.
//   - Atomic Postgres row lock prevents two PCs from redeeming the same code.
//   - Issues a unique 192-bit per-device bearer token once over HTTPS.
//   - NEVER exposes pairing-code generation (admin SQL / service_role only).

import { createClient } from 'https://esm.sh/@supabase/supabase-js@2.49.1';

const SUPABASE_URL = Deno.env.get('SUPABASE_URL') ?? '';
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? '';

const PAIRING_CODE_REGEX = /^[A-HJ-NP-Z2-9]{8}$/;
const RATE_LIMIT_MAX_ATTEMPTS = 5;
const RATE_LIMIT_WINDOW_SECONDS = 60;

const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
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

function generateDeviceToken(): string {
  const bytes = new Uint8Array(24); // 192 bits of entropy
  crypto.getRandomValues(bytes);
  const hex = Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
  return `ao_dev_${hex}`;
}

function normalizePairingCode(raw: string): string {
  return raw.trim().toUpperCase().replace(/[^A-Z0-9]/g, '');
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

  // Hash client IP before rate-limit bookkeeping (no raw IP retention)
  const clientKeyHash = await sha256Hex(`pair-ip:${getClientIpCandidate(req)}`);
  const { data: rlData, error: rlErr } = await supabaseAdmin.rpc('check_pairing_rate_limit', {
    p_client_key_hash: clientKeyHash,
    p_max_requests: RATE_LIMIT_MAX_ATTEMPTS,
    p_window_seconds: RATE_LIMIT_WINDOW_SECONDS,
  });

  if (rlErr) {
    return jsonResponse({ error: 'Unable to process pairing request right now.' }, 503);
  }

  const rlRow = Array.isArray(rlData) ? rlData[0] : null;
  if (rlRow && rlRow.allowed === false) {
    const retryAfter = String(Math.max(1, Number(rlRow.retry_after_seconds ?? 60)));
    return jsonResponse(
      {
        error: `Too many pairing attempts. Please wait ${retryAfter} seconds and try again.`,
        retry_after_seconds: Number(retryAfter),
      },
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

  const normalizedCode = normalizePairingCode(String(body.pairing_code ?? ''));
  if (!PAIRING_CODE_REGEX.test(normalizedCode)) {
    return jsonResponse(
      {
        error:
          'This pairing code is invalid, expired, or has already been used. Ask the administrator to generate a new code.',
      },
      401
    );
  }

  const printerName =
    typeof body.printer_name === 'string' && body.printer_name.trim()
      ? body.printer_name.trim().slice(0, 100)
      : null;
  const driverName =
    typeof body.driver_name === 'string' && body.driver_name.trim()
      ? body.driver_name.trim().slice(0, 120)
      : null;

  const codeHash = await sha256Hex(normalizedCode);
  const newDeviceToken = generateDeviceToken();
  const newTokenHash = await sha256Hex(newDeviceToken);

  const { data, error } = await supabaseAdmin.rpc('redeem_device_pairing_code', {
    p_code_hash: codeHash,
    p_new_token_hash: newTokenHash,
    p_printer_name: printerName,
    p_driver_name: driverName,
  });

  if (error) {
    return jsonResponse({ error: 'Unable to complete device pairing right now.' }, 500);
  }

  const row = Array.isArray(data) ? data[0] : null;
  if (!row || row.ok !== true) {
    // Generic message prevents probing whether a code existed, expired, or was used
    return jsonResponse(
      {
        error:
          'This pairing code is invalid, expired, or has already been used. Ask the administrator to generate a new code.',
      },
      401
    );
  }

  const baseUrl = SUPABASE_URL.replace(/\/+$/, '');
  return jsonResponse({
    ok: true,
    device_token: newDeviceToken,
    device_id: row.device_id,
    device_label: row.device_label,
    printer_name: row.printer_name,
    agent_gateway_url: `${baseUrl}/functions/v1/agent-gateway`,
  });
});
