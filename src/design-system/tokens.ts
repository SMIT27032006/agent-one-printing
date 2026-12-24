/**
 * Shared design system types and metadata maps for future React components.
 * Source of truth for visual values lives in CSS custom properties under
 * `src/design-system/tokens/` and `src/design-system/themes/`.
 */

export type ThemeMode = 'light' | 'dark';

export type PrinterStatus = 'online' | 'offline' | 'busy' | 'error';

export type PrintJobStatus =
  | 'uploaded'
  | 'payment-pending'
  | 'paid'
  | 'queued'
  | 'printing'
  | 'completed'
  | 'failed';

export type PrintColorMode = 'bw' | 'colour';

export type PrintDuplexMode = 'single-sided' | 'double-sided';

export interface StatusStyleMeta {
  readonly label: string;
  readonly badgeClass: string;
  readonly tokenPrefix: string;
  readonly semanticTone: 'neutral' | 'info' | 'success' | 'warning' | 'error';
}

export const PRINTER_STATUS_META: Record<PrinterStatus, StatusStyleMeta> = {
  online: {
    label: 'Online',
    badgeClass: 'ds-badge ds-printer-online',
    tokenPrefix: '--status-printer-online',
    semanticTone: 'success',
  },
  offline: {
    label: 'Offline',
    badgeClass: 'ds-badge ds-printer-offline',
    tokenPrefix: '--status-printer-offline',
    semanticTone: 'neutral',
  },
  busy: {
    label: 'Busy',
    badgeClass: 'ds-badge ds-printer-busy',
    tokenPrefix: '--status-printer-busy',
    semanticTone: 'warning',
  },
  error: {
    label: 'Error',
    badgeClass: 'ds-badge ds-printer-error',
    tokenPrefix: '--status-printer-error',
    semanticTone: 'error',
  },
};

export const PRINT_JOB_STATUS_META: Record<PrintJobStatus, StatusStyleMeta> = {
  uploaded: {
    label: 'Uploaded',
    badgeClass: 'ds-badge ds-job-uploaded',
    tokenPrefix: '--status-job-uploaded',
    semanticTone: 'neutral',
  },
  'payment-pending': {
    label: 'Payment Pending',
    badgeClass: 'ds-badge ds-job-payment-pending',
    tokenPrefix: '--status-job-payment-pending',
    semanticTone: 'warning',
  },
  paid: {
    label: 'Paid',
    badgeClass: 'ds-badge ds-job-paid',
    tokenPrefix: '--status-job-paid',
    semanticTone: 'info',
  },
  queued: {
    label: 'Queued',
    badgeClass: 'ds-badge ds-job-queued',
    tokenPrefix: '--status-job-queued',
    semanticTone: 'info',
  },
  printing: {
    label: 'Printing',
    badgeClass: 'ds-badge ds-job-printing',
    tokenPrefix: '--status-job-printing',
    semanticTone: 'info',
  },
  completed: {
    label: 'Completed',
    badgeClass: 'ds-badge ds-job-completed',
    tokenPrefix: '--status-job-completed',
    semanticTone: 'success',
  },
  failed: {
    label: 'Failed',
    badgeClass: 'ds-badge ds-job-failed',
    tokenPrefix: '--status-job-failed',
    semanticTone: 'error',
  },
};

export const THEME_SCOPE_ATTRIBUTE = 'data-theme';

/**
 * Helper to apply the student (`light`) or admin (`dark`) theme scope
 * to the document root or a dedicated layout container element.
 */
export function applyThemeMode(
  mode: ThemeMode,
  target: HTMLElement = document.documentElement
): void {
  target.setAttribute(THEME_SCOPE_ATTRIBUTE, mode);
}

export const ICON_SIZES = {
  xs: 14,
  sm: 16,
  md: 20,
  lg: 24,
  xl: 32,
} as const;

export const ICON_STROKE_WIDTH = 1.75;

