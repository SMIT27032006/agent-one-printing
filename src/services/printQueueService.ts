import {
  isSupabaseConfigured,
  SUPABASE_NOT_CONFIGURED_MESSAGE,
} from '../lib/supabaseClient';
import {
  isValidTrackingIdFormat,
  normalizeTrackingId,
  type PublicTrackedOrder,
} from '../utils/orderTrackingUtils';

export type OrderTrackingResult =
  | { status: 'found'; trackingId: string; order: PublicTrackedOrder }
  | { status: 'not-found'; message: string }
  | { status: 'rate-limited'; message: string }
  | { status: 'not-configured'; message: string }
  | { status: 'error'; message: string };

const GENERIC_NOT_FOUND_MESSAGE =
  'No order found for that tracking ID. Please double-check and try again.';

/**
 * Looks up a single print order strictly by its cryptographically random
 * Tracking ID via the rate-limited server-side `track-order` Edge Function.
 *
 * No student sign-in, account, email, password, or OTP is required.
 * Never exposes sequential database IDs or private Storage paths/URLs.
 */
export async function fetchOrderByTrackingId(
  rawTrackingId: string
): Promise<OrderTrackingResult> {
  if (!isSupabaseConfigured) {
    return {
      status: 'not-configured',
      message: SUPABASE_NOT_CONFIGURED_MESSAGE,
    };
  }

  const supabaseUrl = (import.meta.env.VITE_SUPABASE_URL as string | undefined)?.trim();
  const publicKey = (
    (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined)?.trim() ||
    (import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined)?.trim() ||
    ''
  );

  if (!supabaseUrl || !publicKey) {
    return {
      status: 'not-configured',
      message: SUPABASE_NOT_CONFIGURED_MESSAGE,
    };
  }

  const trackingId = normalizeTrackingId(rawTrackingId);
  // Generic response avoids leaking whether an ID format matches any stored order
  if (!isValidTrackingIdFormat(trackingId)) {
    return {
      status: 'not-found',
      message: GENERIC_NOT_FOUND_MESSAGE,
    };
  }

  const endpoint = `${supabaseUrl.replace(/\/+$/, '')}/functions/v1/track-order`;

  try {
    const res = await fetch(endpoint, {
      method: 'POST',
      headers: {
        apikey: publicKey,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ tracking_id: trackingId }),
      cache: 'no-store',
      signal: AbortSignal.timeout(15_000),
    });

    const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;

    if (res.status === 429) {
      return {
        status: 'rate-limited',
        message:
          typeof data.error === 'string'
            ? data.error
            : 'Too many tracking requests. Please wait a moment and try again.',
      };
    }

    if (res.status === 404) {
      return {
        status: 'not-found',
        message: GENERIC_NOT_FOUND_MESSAGE,
      };
    }

    if (!res.ok || !data.order || typeof data.order !== 'object') {
      return {
        status: 'error',
        message: 'Printing service is temporarily unavailable. Please try again.',
      };
    }

    return {
      status: 'found',
      trackingId,
      order: data.order as PublicTrackedOrder,
    };
  } catch {
    return {
      status: 'error',
      message: 'Unable to connect. Please check your internet connection and try again.',
    };
  }
}
