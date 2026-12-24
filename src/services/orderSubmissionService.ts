import type { PrintColorMode, PrintDuplexMode } from '../design-system';
import {
  isSupabaseConfigured,
  SUPABASE_NOT_CONFIGURED_MESSAGE,
} from '../lib/supabaseClient';

export interface UploadProgressInfo {
  percent: number | null;
  stage: 'preparing' | 'uploading' | 'queuing';
  uploadedBytes: number;
  totalBytes: number;
}

export interface DirectOrderPayload {
  file: File;
  documentName: string;
  documentPageCount: number;
  contentType?: string;
  colorMode: PrintColorMode;
  duplexMode: PrintDuplexMode;
  copies: number;
  pageRange: string;
  onProgress?: (info: UploadProgressInfo) => void;
}

export interface DirectOrderSuccess {
  tracking_id?: string;
  order_status: 'queued';
  payment_status: 'waived_test';
}

export interface LocalTrackingEntry {
  trackingId: string;
  documentName: string;
  submittedAt: string;
}

const LOCAL_TRACKING_HISTORY_KEY = 'xp_local_tracking_ids_v1';

export function saveLocalTrackingId(trackingId: string, documentName: string): void {
  if (!trackingId) return;
  try {
    const existing = getLocalTrackingHistory().filter(
      (entry) => entry.trackingId !== trackingId
    );
    const next: LocalTrackingEntry[] = [
      {
        trackingId,
        documentName: documentName.slice(0, 80),
        submittedAt: new Date().toISOString(),
      },
      ...existing,
    ].slice(0, 15);
    window.localStorage.setItem(LOCAL_TRACKING_HISTORY_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage errors
  }
}

export function getLocalTrackingHistory(): LocalTrackingEntry[] {
  try {
    const raw = window.localStorage.getItem(LOCAL_TRACKING_HISTORY_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is LocalTrackingEntry =>
        item &&
        typeof item.trackingId === 'string' &&
        typeof item.documentName === 'string' &&
        typeof item.submittedAt === 'string'
    );
  } catch {
    return [];
  }
}

export type DirectOrderResult =
  | { ok: true; data: DirectOrderSuccess }
  | { ok: false; error: string };

const STORAGE_UPLOAD_TIMEOUT_MS = 180_000;
const CONTROL_REQUEST_TIMEOUT_MS = 20_000;

function uploadBinaryWithProgress(
  signedUrl: string,
  file: File,
  contentType: string,
  onProgress?: (info: UploadProgressInfo) => void
): Promise<{ ok: true } | { ok: false; error: string }> {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', signedUrl, true);
    xhr.timeout = STORAGE_UPLOAD_TIMEOUT_MS;
    xhr.setRequestHeader('Content-Type', contentType || 'application/octet-stream');

    onProgress?.({
      percent: 0,
      stage: 'uploading',
      uploadedBytes: 0,
      totalBytes: file.size,
    });

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        const pct = Math.min(100, Math.round((event.loaded / event.total) * 100));
        onProgress?.({
          percent: pct,
          stage: pct >= 100 ? 'queuing' : 'uploading',
          uploadedBytes: event.loaded,
          totalBytes: event.total,
        });
      } else {
        onProgress?.({
          percent: null,
          stage: 'uploading',
          uploadedBytes: event.loaded,
          totalBytes: file.size,
        });
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve({ ok: true });
      } else {
        resolve({
          ok: false,
          error: 'Your document could not be uploaded. Please try again.',
        });
      }
    };

    xhr.ontimeout = () => {
      resolve({
        ok: false,
        error: 'The upload took too long. Please check your internet connection and try again.',
      });
    };

    xhr.onerror = () => {
      resolve({
        ok: false,
        error: 'Unable to connect. Please check your internet connection and try again.',
      });
    };

    xhr.send(file);
  });
}

function uploadLegacyMultipart(
  endpoint: string,
  publicKey: string,
  payload: DirectOrderPayload
): Promise<DirectOrderResult> {
  const formData = new FormData();
  formData.append('file', payload.file);
  formData.append('document_name', payload.documentName);
  formData.append('document_page_count', String(payload.documentPageCount));
  formData.append(
    'print_mode',
    payload.colorMode === 'bw' ? 'black_white' : 'colour'
  );
  formData.append(
    'print_sides',
    payload.duplexMode === 'single-sided' ? 'single' : 'double'
  );
  formData.append('copies', String(payload.copies));
  formData.append('page_range', payload.pageRange);

  return new Promise<DirectOrderResult>((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', endpoint, true);
    xhr.timeout = 90_000;
    xhr.setRequestHeader('apikey', publicKey);

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        const pct = Math.min(100, Math.round((event.loaded / event.total) * 100));
        payload.onProgress?.({
          percent: pct,
          stage: pct >= 100 ? 'queuing' : 'uploading',
          uploadedBytes: event.loaded,
          totalBytes: event.total,
        });
      }
    };

    xhr.onload = () => {
      let data: Record<string, unknown> = {};
      try {
        data = JSON.parse(xhr.responseText || '{}') as Record<string, unknown>;
      } catch {
        data = {};
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve({ ok: true, data: data as unknown as DirectOrderSuccess });
      } else {
        resolve({
          ok: false,
          error: 'Your document could not be submitted. Please try again.',
        });
      }
    };

    xhr.ontimeout = () => {
      resolve({
        ok: false,
        error: 'The upload took too long. Please check your connection and try again.',
      });
    };

    xhr.onerror = () => {
      resolve({
        ok: false,
        error: 'Unable to connect. Please check your internet connection and try again.',
      });
    };

    xhr.send(formData);
  });
}

/**
 * FAST direct-to-Storage PDF submission (Test Mode, no Razorpay):
 *   1. Requests a signed upload URL (tiny JSON request, ~150ms)
 *   2. PUTs the raw PDF directly to Supabase Storage CDN (no Edge Function buffering!)
 *   3. Finalizes the order and admits it atomically into the FIFO print queue (~200ms)
 *
 * Automatically falls back to legacy multipart only if the deployed Edge Function
 * hasn't been updated to support `action: "init"` yet.
 */
export async function submitDirectTestOrder(
  payload: DirectOrderPayload
): Promise<DirectOrderResult> {
  if (!isSupabaseConfigured) {
    return { ok: false, error: SUPABASE_NOT_CONFIGURED_MESSAGE };
  }

  const supabaseUrl = (import.meta.env.VITE_SUPABASE_URL as string | undefined)?.trim();
  const publicKey = (
    (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined)?.trim() ||
    (import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined)?.trim() ||
    ''
  );

  if (!supabaseUrl || !publicKey) {
    return { ok: false, error: SUPABASE_NOT_CONFIGURED_MESSAGE };
  }

  const endpoint = `${supabaseUrl.replace(/\/+$/, '')}/functions/v1/submit-test-order`;

  payload.onProgress?.({
    percent: null,
    stage: 'preparing',
    uploadedBytes: 0,
    totalBytes: payload.file.size,
  });

  // Step 1: Request signed direct-upload URL
  let initRes: Response;
  try {
    initRes = await fetch(endpoint, {
      method: 'POST',
      headers: {
        apikey: publicKey,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        action: 'init',
        document_name: payload.documentName,
        file_size: payload.file.size,
      }),
      signal: AbortSignal.timeout(CONTROL_REQUEST_TIMEOUT_MS),
    });
  } catch {
    return {
      ok: false,
      error: 'Unable to connect. Please check your internet connection and try again.',
    };
  }

  const initData = (await initRes.json().catch(() => ({}))) as Record<string, unknown>;

  // Seamless compatibility fallback if needed
  if (
    initRes.status === 400 &&
    typeof initData.error === 'string' &&
    initData.error.toLowerCase().includes('multipart/form-data')
  ) {
    return uploadLegacyMultipart(endpoint, publicKey, payload);
  }

  if (!initRes.ok) {
    return {
      ok: false,
      error: 'Your document could not be uploaded right now. Please try again.',
    };
  }

  const signedUploadUrl = String(initData.signed_upload_url ?? '');
  const objectPath = String(initData.storage_object_path ?? '');
  const resolvedContentType = String(
    initData.content_type ?? payload.contentType ?? payload.file.type ?? 'application/pdf'
  );
  if (!signedUploadUrl || !objectPath) {
    return {
      ok: false,
      error: 'Something went wrong. Please contact the printing desk.',
    };
  }

  // Step 2: Direct binary PUT to Supabase Storage CDN (maximum speed!)
  const uploadResult = await uploadBinaryWithProgress(
    signedUploadUrl,
    payload.file,
    resolvedContentType,
    payload.onProgress
  );
  if (!uploadResult.ok) {
    return uploadResult;
  }

  // Step 3: Finalize order record & admit to FIFO print queue
  payload.onProgress?.({
    percent: 100,
    stage: 'queuing',
    uploadedBytes: payload.file.size,
    totalBytes: payload.file.size,
  });

  try {
    const finRes = await fetch(endpoint, {
      method: 'POST',
      headers: {
        apikey: publicKey,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        action: 'finalize',
        storage_object_path: objectPath,
        document_name: payload.documentName,
        document_page_count: payload.documentPageCount,
        file_size: payload.file.size,
        print_mode: payload.colorMode === 'bw' ? 'black_white' : 'colour',
        print_sides: payload.duplexMode === 'single-sided' ? 'single' : 'double',
        copies: payload.copies,
        page_range: payload.pageRange,
      }),
      signal: AbortSignal.timeout(CONTROL_REQUEST_TIMEOUT_MS),
    });

    const finData = (await finRes.json().catch(() => ({}))) as Record<string, unknown>;
    if (!finRes.ok) {
      return {
        ok: false,
        error: 'Something went wrong while placing your order. Please try again.',
      };
    }

    return { ok: true, data: finData as unknown as DirectOrderSuccess };
  } catch {
    return {
      ok: false,
      error: 'Unable to confirm your order right now. Please contact the printing desk.',
    };
  }
}
