// Supabase Edge Function: submit-test-order
// ---------------------------------------------------------------------------
// Fast Direct-to-Storage PDF submission WITHOUT Razorpay (Test Mode ONLY).
// Gated strictly by server-side env vars:
//   ALLOW_DIRECT_TEST_SUBMISSION=true
//   DIRECT_TEST_OWNER_USER_ID=<uuid of a real test user in auth.users>
//
// Fast 3-step flow (eliminates Edge Function binary buffering & double-hop!):
//   1. POST JSON { action: "init", document_name, file_size }
//      -> returns { signed_upload_url, storage_object_path }
//   2. Browser PUTs the PDF binary DIRECTLY to Supabase Storage CDN.
//   3. POST JSON { action: "finalize", storage_object_path, document_name, ... }
//      -> verifies file exists in Storage, inserts print_orders (waived_test),
//         and atomically admits to print_queue.
//
// Legacy multipart/form-data POST is also retained for compatibility.

import { createClient } from 'https://esm.sh/@supabase/supabase-js@2.49.1';

const SUPABASE_URL = Deno.env.get('SUPABASE_URL') ?? '';
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') ?? '';
const ALLOW_DIRECT_TEST_SUBMISSION =
  (Deno.env.get('ALLOW_DIRECT_TEST_SUBMISSION') ?? '').toLowerCase() === 'true';
const DIRECT_TEST_OWNER_USER_ID = Deno.env.get('DIRECT_TEST_OWNER_USER_ID') ?? '';

const STORAGE_BUCKET = 'print-documents';
const MAX_FILE_BYTES = 25 * 1024 * 1024;

const ALLOWED_EXTENSION_MIME: Record<string, string> = {
  '.pdf': 'application/pdf',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.png': 'image/png',
  '.doc': 'application/msword',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.ppt': 'application/vnd.ms-powerpoint',
  '.pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  '.xls': 'application/vnd.ms-excel',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  '.txt': 'text/plain',
};

function getSafeExtension(filename: string): string {
  const lower = filename.trim().toLowerCase();
  const dot = lower.lastIndexOf('.');
  if (dot < 0) return '';
  const ext = lower.slice(dot);
  return Object.prototype.hasOwnProperty.call(ALLOWED_EXTENSION_MIME, ext) ? ext : '';
}

function hasValidMagicBytes(bytes: Uint8Array, ext: string): boolean {
  if (ext === '.pdf') return hasPdfHeader(bytes);
  if (ext === '.jpg' || ext === '.jpeg') {
    return bytes.length >= 3 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
  }
  if (ext === '.png') {
    return (
      bytes.length >= 8 &&
      bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47 &&
      bytes[4] === 0x0d && bytes[5] === 0x0a && bytes[6] === 0x1a && bytes[7] === 0x0a
    );
  }
  if (ext === '.docx' || ext === '.pptx' || ext === '.xlsx') {
    return bytes.length >= 4 && bytes[0] === 0x50 && bytes[1] === 0x4b && bytes[2] === 0x03 && bytes[3] === 0x04;
  }
  if (ext === '.doc' || ext === '.ppt' || ext === '.xls') {
    return (
      bytes.length >= 8 &&
      bytes[0] === 0xd0 && bytes[1] === 0xcf && bytes[2] === 0x11 && bytes[3] === 0xe0 &&
      bytes[4] === 0xa1 && bytes[5] === 0xb1 && bytes[6] === 0x1a && bytes[7] === 0xe1
    );
  }
  if (ext === '.txt') {
    if (bytes.length === 0) return false;
    if (bytes.length >= 2 && ((bytes[0] === 0xff && bytes[1] === 0xfe) || (bytes[0] === 0xfe && bytes[1] === 0xff))) {
      return true;
    }
    const sample = bytes.subarray(0, Math.min(bytes.length, 4096));
    return !sample.includes(0x00);
  }
  return false;
}

const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Headers': 'authorization, x-client-info, apikey, content-type',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...CORS_HEADERS, 'Content-Type': 'application/json' },
  });
}

function hasPdfHeader(bytes: Uint8Array): boolean {
  const limit = Math.min(bytes.length - 5, 1024);
  for (let i = 0; i <= limit; i += 1) {
    if (
      bytes[i] === 0x25 &&
      bytes[i + 1] === 0x50 &&
      bytes[i + 2] === 0x44 &&
      bytes[i + 3] === 0x46 &&
      bytes[i + 4] === 0x2d
    ) {
      return true;
    }
  }
  return false;
}

function getAdminClient() {
  return createClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, {
    auth: { persistSession: false, autoRefreshToken: false },
  });
}

const TRACKING_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';

function generateTrackingId(): string {
  // 20 characters × 5 bits = 100 bits of cryptographically secure randomness
  const bytes = new Uint8Array(20);
  crypto.getRandomValues(bytes);
  let chars = '';
  for (let i = 0; i < 20; i += 1) {
    chars += TRACKING_ALPHABET[bytes[i] % TRACKING_ALPHABET.length];
  }
  return `TRK-${chars.slice(0, 5)}-${chars.slice(5, 10)}-${chars.slice(10, 15)}-${chars.slice(15, 20)}`;
}

async function sha256Hex(input: string): Promise<string> {
  const bytes = new TextEncoder().encode(input);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

async function createOrderAndAdmit(
  supabaseAdmin: ReturnType<typeof getAdminClient>,
  params: {
    documentName: string;
    documentPageCount: number;
    fileSize: number;
    printMode: 'black_white' | 'colour';
    printSides: 'single' | 'double';
    copies: number;
    pageRange: string;
    objectPath: string;
  }
) {
  const trackingId = generateTrackingId();
  const trackingTokenHash = await sha256Hex(trackingId);

  const { data: orderRow, error: insertErr } = await supabaseAdmin
    .from('print_orders')
    .insert({
      owner_user_id: DIRECT_TEST_OWNER_USER_ID,
      document_name: params.documentName,
      document_page_count: params.documentPageCount,
      file_size: params.fileSize,
      print_mode: params.printMode,
      print_sides: params.printSides,
      copies: params.copies,
      page_range: params.pageRange,
      storage_object_path: params.objectPath,
      tracking_token_hash: trackingTokenHash,
      payment_status: 'waived_test',
      order_status: 'awaiting_payment',
    })
    .select('*')
    .single();

  if (insertErr || !orderRow) {
    await supabaseAdmin.storage.from(STORAGE_BUCKET).remove([params.objectPath]);
    return jsonResponse(
      { error: `Order insert failed: ${insertErr?.message ?? 'unknown error'}` },
      500
    );
  }

  const { data: queueRow, error: queueErr } = await supabaseAdmin.rpc(
    'admit_test_order_to_queue',
    { p_order_id: orderRow.id }
  );

  if (queueErr || !queueRow) {
    return jsonResponse(
      {
        error: `Order created but queue admission failed: ${
          queueErr?.message ?? 'unknown error'
        }`,
      },
      500
    );
  }

  // Return the unguessable tracking_id once to the submitting student.
  // Never expose private storage_object_path or sequential internal IDs here.
  return jsonResponse({
    tracking_id: trackingId,
    order_status: 'queued',
    payment_status: 'waived_test',
  });
}

Deno.serve(async (req) => {
  if (req.method === 'OPTIONS') {
    return new Response('ok', { headers: CORS_HEADERS });
  }
  if (req.method !== 'POST') {
    return jsonResponse({ error: 'Method not allowed' }, 405);
  }
  if (!ALLOW_DIRECT_TEST_SUBMISSION) {
    return jsonResponse(
      { error: 'Direct submission without payment is disabled on this server.' },
      403
    );
  }
  if (!SUPABASE_URL || !SUPABASE_SERVICE_ROLE_KEY || !DIRECT_TEST_OWNER_USER_ID) {
    return jsonResponse(
      {
        error:
          'Server missing SUPABASE_SERVICE_ROLE_KEY or DIRECT_TEST_OWNER_USER_ID configuration.',
      },
      500
    );
  }

  const contentType = (req.headers.get('content-type') ?? '').toLowerCase();

  // ── Fast Direct-to-Storage JSON Flow ──────────────────────────────────────
  if (contentType.includes('application/json')) {
    let body: Record<string, unknown>;
    try {
      body = await req.json();
    } catch {
      return jsonResponse({ error: 'Invalid JSON payload.' }, 400);
    }

    const action = String(body.action ?? '');
    const supabaseAdmin = getAdminClient();

    if (action === 'init') {
      const documentName = String(body.document_name ?? '').trim();
      const fileSize = Number(body.file_size ?? 0);
      const ext = getSafeExtension(documentName);

      if (!ext) {
        return jsonResponse(
          { error: 'Unsupported file format. Accepted: PDF, JPG, JPEG, PNG, DOC, DOCX, PPT, PPTX, XLS, XLSX, TXT.' },
          400
        );
      }
      if (!Number.isFinite(fileSize) || fileSize <= 0 || fileSize > MAX_FILE_BYTES) {
        return jsonResponse({ error: 'File size must be between 1 byte and 25 MB.' }, 400);
      }

      const objectPath = `direct-test/${crypto.randomUUID()}${ext}`;
      const { data: signed, error: signErr } = await supabaseAdmin.storage
        .from(STORAGE_BUCKET)
        .createSignedUploadUrl(objectPath);

      if (signErr || !signed?.signedUrl) {
        return jsonResponse(
          { error: `Could not create upload URL: ${signErr?.message ?? 'unknown error'}` },
          500
        );
      }

      return jsonResponse({
        storage_object_path: objectPath,
        signed_upload_url: signed.signedUrl,
        token: signed.token,
        content_type: ALLOWED_EXTENSION_MIME[ext],
      });
    }

    if (action === 'finalize') {
      const objectPath = String(body.storage_object_path ?? '').trim();
      const documentName = String(body.document_name ?? '').trim().slice(0, 255);
      const documentPageCount = Number.parseInt(String(body.document_page_count ?? ''), 10);
      const fileSize = Number.parseInt(String(body.file_size ?? ''), 10);
      const printMode = String(body.print_mode ?? '');
      const printSides = String(body.print_sides ?? '');
      const copies = Number.parseInt(String(body.copies ?? ''), 10);
      const pageRange = String(body.page_range ?? '').trim().slice(0, 255);

      const objExt = getSafeExtension(objectPath);
      if (!objectPath.startsWith('direct-test/') || !objExt) {
        return jsonResponse({ error: 'Invalid storage_object_path.' }, 400);
      }
      if (!documentName) {
        return jsonResponse({ error: 'document_name is required.' }, 400);
      }
      if (!Number.isInteger(documentPageCount) || documentPageCount < 1) {
        return jsonResponse({ error: 'document_page_count must be a positive integer.' }, 400);
      }
      if (!Number.isInteger(fileSize) || fileSize < 1 || fileSize > MAX_FILE_BYTES) {
        return jsonResponse({ error: 'file_size must be between 1 byte and 25 MB.' }, 400);
      }
      if (printMode !== 'black_white' && printMode !== 'colour') {
        return jsonResponse({ error: 'print_mode must be black_white or colour.' }, 400);
      }
      if (printSides !== 'single' && printSides !== 'double') {
        return jsonResponse({ error: 'print_sides must be single or double.' }, 400);
      }
      if (!Number.isInteger(copies) || copies < 1 || copies > 999) {
        return jsonResponse({ error: 'copies must be between 1 and 999.' }, 400);
      }
      if (!pageRange) {
        return jsonResponse({ error: 'page_range is required.' }, 400);
      }

      // Fast metadata check confirming upload completed in Storage (no full re-download!)
      const filenameOnly = objectPath.split('/').pop() ?? '';
      const { data: listed, error: listErr } = await supabaseAdmin.storage
        .from(STORAGE_BUCKET)
        .list('direct-test', { search: filenameOnly, limit: 1 });

      const uploadedMeta = listed?.find((item) => item.name === filenameOnly);
      if (listErr || !uploadedMeta) {
        return jsonResponse(
          { error: 'Uploaded PDF was not found in Storage. Please retry.' },
          400
        );
      }

      return createOrderAndAdmit(supabaseAdmin, {
        documentName,
        documentPageCount,
        fileSize,
        printMode,
        printSides,
        copies,
        pageRange,
        objectPath,
      });
    }

    return jsonResponse({ error: `Unsupported JSON action: ${action}` }, 400);
  }

  // ── Legacy multipart/form-data Fallback ───────────────────────────────────
  let formData: FormData;
  try {
    formData = await req.formData();
  } catch {
    return jsonResponse({ error: 'Expected JSON or multipart/form-data payload.' }, 400);
  }

  const file = formData.get('file');
  if (!(file instanceof File)) {
    return jsonResponse({ error: 'Document file field "file" is required.' }, 400);
  }
  const ext = getSafeExtension(file.name);
  if (!ext) {
    return jsonResponse(
      { error: 'Unsupported file format. Accepted: PDF, JPG, JPEG, PNG, DOC, DOCX, PPT, PPTX, XLS, XLSX, TXT.' },
      400
    );
  }
  if (file.size <= 0 || file.size > MAX_FILE_BYTES) {
    return jsonResponse({ error: 'File size must be between 1 byte and 25 MB.' }, 400);
  }

  const bytes = new Uint8Array(await file.arrayBuffer());
  if (!hasValidMagicBytes(bytes, ext)) {
    return jsonResponse({ error: `Invalid file content for ${ext.toUpperCase().slice(1)} document.` }, 400);
  }

  const documentName = String(formData.get('document_name') ?? file.name).trim().slice(0, 255);
  const documentPageCount = Number.parseInt(String(formData.get('document_page_count') ?? ''), 10);
  const printMode = String(formData.get('print_mode') ?? '');
  const printSides = String(formData.get('print_sides') ?? '');
  const copies = Number.parseInt(String(formData.get('copies') ?? ''), 10);
  const pageRange = String(formData.get('page_range') ?? '').trim().slice(0, 255);

  if (!Number.isInteger(documentPageCount) || documentPageCount < 1) {
    return jsonResponse({ error: 'document_page_count must be a positive integer.' }, 400);
  }
  if (printMode !== 'black_white' && printMode !== 'colour') {
    return jsonResponse({ error: 'print_mode must be black_white or colour.' }, 400);
  }
  if (printSides !== 'single' && printSides !== 'double') {
    return jsonResponse({ error: 'print_sides must be single or double.' }, 400);
  }
  if (!Number.isInteger(copies) || copies < 1 || copies > 999) {
    return jsonResponse({ error: 'copies must be between 1 and 999.' }, 400);
  }
  if (!pageRange) {
    return jsonResponse({ error: 'page_range is required.' }, 400);
  }

  const supabaseAdmin = getAdminClient();
  const objectPath = `direct-test/${crypto.randomUUID()}${ext}`;

  const { error: uploadErr } = await supabaseAdmin.storage
    .from(STORAGE_BUCKET)
    .upload(objectPath, bytes, {
      contentType: ALLOWED_EXTENSION_MIME[ext],
      upsert: false,
    });

  if (uploadErr) {
    return jsonResponse(
      { error: `Storage upload failed: ${uploadErr.message}` },
      500
    );
  }

  return createOrderAndAdmit(supabaseAdmin, {
    documentName,
    documentPageCount,
    fileSize: file.size,
    printMode,
    printSides,
    copies,
    pageRange,
    objectPath,
  });
});
