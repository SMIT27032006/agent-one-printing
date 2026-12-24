import type {
  DbPrintMode,
  DbPrintSides,
  OrderStatus,
  PaymentStatus,
  PrinterConnectionStatus,
  QueueStatus,
  StorageCleanupStatus,
  StudentNotificationType,
} from '../types/database';

/**
 * Safe public order status payload returned by the `track-order` Edge Function.
 * Deliberately excludes sequential database IDs (order_id, queue_id,
 * order_number, queue_number), owner IDs, and private Storage paths/URLs.
 */
export interface PublicTrackedOrder {
  document_name: string;
  document_page_count: number;
  print_mode: DbPrintMode;
  print_sides: DbPrintSides;
  copies: number;
  page_range: string;
  payment_status: PaymentStatus;
  order_status: OrderStatus;
  queue_status: QueueStatus | null;
  jobs_ahead: number | null;
  outcome_uncertain: boolean;
  failure_reason: string | null;
  storage_cleanup_status: StorageCleanupStatus;
  storage_cleaned_at: string | null;
  printer_connection_status: PrinterConnectionStatus | null;
  created_at: string;
  claimed_at: string | null;
  printing_at: string | null;
  completed_at: string | null;
  updated_at: string;
}

export type TimelineStepState =
  | 'done'
  | 'active'
  | 'upcoming'
  | 'failed'
  | 'uncertain'
  | 'cancelled';

export interface TimelineStep {
  readonly key:
    | 'submitted'
    | 'queued'
    | 'processing'
    | 'printing'
    | 'completed';
  readonly label: string;
  readonly description: string;
  readonly timestamp: string | null;
  readonly state: TimelineStepState;
}

export interface OrderTimelineModel {
  readonly steps: readonly TimelineStep[];
  readonly terminalException:
    | null
    | {
        readonly kind: 'failed' | 'cancelled' | 'uncertain';
        readonly title: string;
        readonly message: string;
      };
  readonly confirmedCompleted: boolean;
}

export interface TrackingNotificationItem {
  readonly id: string;
  readonly tracking_id: string;
  readonly notification_type: StudentNotificationType;
  readonly title: string;
  readonly message: string;
  readonly created_at: string;
  readonly is_read: boolean;
}

export const TRACKING_ID_REGEX =
  /^TRK-[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}$/;

const SIGNED_URL_RE = /https?:\/\/\S+/gi;
const STORAGE_PATH_RE =
  /\b(?:direct-test|print-docs|print-documents)\/[A-Za-z0-9._\-/]+\.pdf\b/gi;
const BEARER_RE = /Bearer\s+[A-Za-z0-9._\-]+/gi;
const JWT_RE = /eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}/g;
const KEY_RE = /\b(?:sb_secret_|sb_publishable_)[A-Za-z0-9._\-]+/gi;

export function normalizeTrackingId(raw: string): string {
  return raw.trim().toUpperCase().replace(/\s+/g, '');
}

export function isValidTrackingIdFormat(raw: string): boolean {
  return TRACKING_ID_REGEX.test(normalizeTrackingId(raw));
}

export function parseTrackingHashParam(hash: string): string | null {
  const qIndex = hash.indexOf('?');
  if (qIndex === -1) return null;
  const params = new URLSearchParams(hash.slice(qIndex + 1));
  const raw = params.get('tid');
  if (!raw) return null;
  const cleaned = normalizeTrackingId(raw);
  return isValidTrackingIdFormat(cleaned) ? cleaned : null;
}

/**
 * Strips any private URLs, storage object paths, bearer tokens, JWTs, or
 * Supabase keys so sensitive internal details never appear in student UI.
 */
export function sanitizeStudentMessage(raw: string | null | undefined): string {
  if (!raw) return '';
  return raw
    .replace(SIGNED_URL_RE, '[link removed]')
    .replace(STORAGE_PATH_RE, '[document]')
    .replace(BEARER_RE, '[redacted]')
    .replace(JWT_RE, '[redacted]')
    .replace(KEY_RE, '[redacted]')
    .replace(/\s+/g, ' ')
    .trim();
}

export function formatOrderTimestamp(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '—';
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

export function isOrderOutcomeUncertain(order: PublicTrackedOrder): boolean {
  return (
    order.outcome_uncertain === true &&
    order.order_status !== 'completed' &&
    order.order_status !== 'cancelled'
  );
}

/**
 * Never treats an order as completed unless both order status and queue status
 * (when present) confirm completion and outcome_uncertain is not true.
 */
export function isOrderConfirmedCompleted(order: PublicTrackedOrder): boolean {
  if (order.outcome_uncertain === true) return false;
  if (order.order_status !== 'completed') return false;
  if (order.queue_status !== null && order.queue_status !== 'completed') {
    return false;
  }
  return true;
}

export function getPrinterNoticeMessage(
  order: PublicTrackedOrder
): { severity: 'warning' | 'error' | 'info'; message: string } | null {
  const active =
    order.order_status === 'queued' ||
    order.order_status === 'processing' ||
    order.order_status === 'downloading' ||
    order.order_status === 'printing';
  if (!active) return null;

  if (order.printer_connection_status === 'offline') {
    return {
      severity: 'warning',
      message:
        'The printer is temporarily paused. Your order is saved and will print automatically as soon as it is ready.',
    };
  }
  if (order.printer_connection_status === 'error') {
    return {
      severity: 'error',
      message:
        'The printer needs attention at the printing desk. Your order is saved safely.',
    };
  }
  if (
    order.printer_connection_status === 'busy' &&
    order.order_status === 'queued'
  ) {
    return {
      severity: 'info',
      message:
        'Another document is printing right now. Your order will begin automatically next.',
    };
  }
  return null;
}

export function buildOrderTimeline(
  order: PublicTrackedOrder
): OrderTimelineModel {
  const uncertain = isOrderOutcomeUncertain(order);
  const confirmedCompleted = isOrderConfirmedCompleted(order);
  const isFailed = order.order_status === 'failed' && !uncertain;
  const isCancelled = order.order_status === 'cancelled';

  const statusRank = ((): number => {
    if (confirmedCompleted) return 5;
    switch (order.order_status) {
      case 'printing':
        return 4;
      case 'processing':
      case 'downloading':
        return 3;
      case 'queued':
        return 2;
      case 'awaiting_payment':
      case 'paid':
        return 1;
      case 'failed':
      case 'cancelled':
        if (order.printing_at) return 4;
        if (order.claimed_at) return 3;
        if (order.queue_status !== null) return 2;
        return 1;
      default:
        return 1;
    }
  })();

  const resolveStepState = (stepNum: number): TimelineStepState => {
    if (confirmedCompleted) return 'done';
    if (uncertain) {
      if (stepNum < statusRank) return 'done';
      if (stepNum === statusRank) return 'uncertain';
      return 'upcoming';
    }
    if (isFailed) {
      if (stepNum < statusRank) return 'done';
      if (stepNum === statusRank) return 'failed';
      return 'upcoming';
    }
    if (isCancelled) {
      if (stepNum < statusRank) return 'done';
      if (stepNum === statusRank) return 'cancelled';
      return 'upcoming';
    }
    if (stepNum < statusRank) return 'done';
    if (stepNum === statusRank) return 'active';
    return 'upcoming';
  };

  const steps: TimelineStep[] = [
    {
      key: 'submitted',
      label: 'Order Submitted',
      description: 'We received your document and printing preferences.',
      timestamp: order.created_at,
      state: resolveStepState(1),
    },
    {
      key: 'queued',
      label: 'Waiting in Queue',
      description:
        order.jobs_ahead !== null
          ? order.jobs_ahead === 0
            ? 'Your order is next in line to print.'
            : `${order.jobs_ahead} ${order.jobs_ahead === 1 ? 'order' : 'orders'} ahead of yours.`
          : order.queue_status !== null
            ? 'Your order is waiting to be processed.'
            : 'Preparing your place in line.',
      timestamp: order.queue_status !== null ? order.created_at : null,
      state: resolveStepState(2),
    },
    {
      key: 'processing',
      label: 'Processing',
      description:
        order.order_status === 'downloading'
          ? 'Checking your document before printing.'
          : 'Your order is being prepared for the printer.',
      timestamp: order.claimed_at,
      state: resolveStepState(3),
    },
    {
      key: 'printing',
      label: 'Printing',
      description: 'Your document is printing now.',
      timestamp: order.printing_at,
      state: resolveStepState(4),
    },
    {
      key: 'completed',
      label: 'Printing Completed',
      description: confirmedCompleted
        ? 'Your print job has been processed and is ready for pickup.'
        : 'Updates automatically once printing is confirmed.',
      timestamp: confirmedCompleted ? order.completed_at : null,
      state: confirmedCompleted ? 'done' : 'upcoming',
    },
  ];

  let terminalException: OrderTimelineModel['terminalException'] = null;
  if (uncertain) {
    terminalException = {
      kind: 'uncertain',
      title: 'Please Check at the Printing Desk',
      message:
        'We could not confirm whether your pages finished printing. Please ask at the printing desk before submitting again to avoid extra copies.',
    };
  } else if (isFailed) {
    const safeReason = sanitizeStudentMessage(order.failure_reason);
    const hasInternalTerms = /sumatra|spooler|supabase|storage|http\s*\d+|token|uuid|rpc|exception/i.test(safeReason);
    terminalException = {
      kind: 'failed',
      title: 'Unable to Print',
      message:
        safeReason && !hasInternalTerms
          ? safeReason
          : 'Something went wrong. Please contact the printing desk.',
    };
  } else if (isCancelled) {
    terminalException = {
      kind: 'cancelled',
      title: 'Order Cancelled',
      message: 'This order was cancelled and will not be printed.',
    };
  }

  return { steps, terminalException, confirmedCompleted };
}

export function buildNotificationsForTrackedOrder(
  trackingId: string,
  order: PublicTrackedOrder,
  readIds: ReadonlySet<string>
): TrackingNotificationItem[] {
  const items: TrackingNotificationItem[] = [];

  const push = (
    type: StudentNotificationType,
    title: string,
    message: string,
    timestamp: string
  ) => {
    const id = `${trackingId}:${type}`;
    items.push({
      id,
      tracking_id: trackingId,
      notification_type: type,
      title: sanitizeStudentMessage(title),
      message: sanitizeStudentMessage(message),
      created_at: timestamp,
      is_read: readIds.has(id),
    });
  };

  push(
    'order_received',
    'Order received',
    `Your print order for "${order.document_name.slice(0, 60)}" has been received.`,
    order.created_at
  );

  if (order.printing_at || order.order_status === 'printing') {
    push(
      'printing_started',
      'Printing started',
      'Your document has been sent to the printer.',
      order.printing_at ?? order.updated_at
    );
  }

  if (isOrderConfirmedCompleted(order)) {
    push(
      'printing_completed',
      'Printing completed',
      'Printing is confirmed complete. Your documents are ready for collection.',
      order.completed_at ?? order.updated_at
    );
  } else if (isOrderOutcomeUncertain(order)) {
    push(
      'outcome_uncertain',
      'Action required: Print outcome uncertain',
      'The print outcome could not be confirmed automatically. Please check with the print counter before resubmitting.',
      order.updated_at
    );
  } else if (order.order_status === 'failed') {
    push(
      'printing_failed',
      'Printing failed',
      'Your print job could not be completed. Please review your order status or contact the counter.',
      order.updated_at
    );
  }

  return items.sort(
    (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
  );
}
