import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import type { Database } from '../types/database';

/**
 * Browser-safe Supabase client.
 * Uses ONLY the public Project URL and publishable/anon key from Vite
 * environment variables.
 * NEVER expose or reference the service-role/secret key in frontend code.
 */

const rawUrl = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const rawPublishableKey = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as
  | string
  | undefined;
const rawAnonKey = import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined;

const supabaseUrl = rawUrl?.trim() ?? '';
const supabasePublicKey = (rawPublishableKey?.trim() || rawAnonKey?.trim() || '');

export const isSupabaseConfigured =
  supabaseUrl.length > 0 &&
  supabasePublicKey.length > 0 &&
  /^https?:\/\//i.test(supabaseUrl);

export const SUPABASE_NOT_CONFIGURED_MESSAGE =
  'The printing service is temporarily unavailable. Please try again later or visit the printing desk.';

export const supabase: SupabaseClient<Database> | null = isSupabaseConfigured
  ? createClient<Database>(supabaseUrl, supabasePublicKey, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
      },
    })
  : null;

export interface SupabaseConnectionCheckResult {
  connected: boolean;
  reason: 'ok' | 'not-configured' | 'auth-error' | 'network-error';
  message: string;
}

/**
 * Safely checks connectivity to the configured Supabase Auth health endpoint
 * without creating, reading, or modifying any database tables.
 */
export async function verifySupabaseConnection(): Promise<SupabaseConnectionCheckResult> {
  if (!isSupabaseConfigured) {
    return {
      connected: false,
      reason: 'not-configured',
      message: SUPABASE_NOT_CONFIGURED_MESSAGE,
    };
  }

  try {
    const response = await fetch(`${supabaseUrl.replace(/\/+$/, '')}/auth/v1/settings`, {
      method: 'GET',
      headers: {
        apikey: supabasePublicKey,
      },
    });

    if (response.ok) {
      return {
        connected: true,
        reason: 'ok',
        message: 'Successfully reached Supabase project with the configured public key.',
      };
    }

    return {
      connected: false,
      reason: 'auth-error',
      message: `Supabase responded with HTTP ${response.status}. Verify VITE_SUPABASE_URL and your publishable/anon key.`,
    };
  } catch (error) {
    return {
      connected: false,
      reason: 'network-error',
      message:
        error instanceof Error
          ? `Could not reach Supabase: ${error.message}`
          : 'Could not reach Supabase due to a network error.',
    };
  }
}

