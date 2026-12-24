export type PaymentStatus =
  | 'awaiting_payment'
  | 'paid'
  | 'waived_test'
  | 'failed'
  | 'refunded';

export type OrderStatus =
  | 'awaiting_payment'
  | 'paid'
  | 'queued'
  | 'processing'
  | 'downloading'
  | 'printing'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type QueueStatus =
  | 'queued'
  | 'processing'
  | 'downloading'
  | 'printing'
  | 'completed'
  | 'failed'
  | 'cancelled';

export type PrinterConnectionStatus =
  | 'online'
  | 'offline'
  | 'busy'
  | 'error';

export type StorageCleanupStatus =
  | 'not_required'
  | 'pending'
  | 'deleted'
  | 'failed';

export type StudentNotificationType =
  | 'order_received'
  | 'printing_started'
  | 'printing_completed'
  | 'printing_failed'
  | 'outcome_uncertain';

export type StudentNotificationRow = {
  id: string;
  owner_user_id: string;
  order_id: string;
  order_number: string;
  notification_type: StudentNotificationType;
  title: string;
  message: string;
  is_read: boolean;
  read_at: string | null;
  created_at: string;
};

export type DbPrintMode = 'black_white' | 'colour';
export type DbPrintSides = 'single' | 'double';

export type PrintOrderRow = {
  id: string;
  order_number: string;
  owner_user_id: string;
  document_name: string;
  document_page_count: number;
  file_size: number;
  print_mode: DbPrintMode;
  print_sides: DbPrintSides;
  copies: number;
  page_range: string;
  storage_object_path: string | null;
  storage_cleanup_status?: StorageCleanupStatus;
  storage_cleaned_at?: string | null;
  storage_cleanup_attempts?: number;
  storage_cleanup_error?: string | null;
  storage_cleanup_last_attempt_at?: string | null;
  storage_deleted_object_path?: string | null;
  payment_status: PaymentStatus;
  order_status: OrderStatus;
  failure_reason: string | null;
  created_at: string;
  updated_at: string;
};

export type PrintQueueRow = {
  id: string;
  order_id: string;
  queue_number: number;
  queue_status: QueueStatus;
  printer_device_id: string | null;
  claim_token: string | null;
  attempt_count: number;
  failure_reason: string | null;
  created_at: string;
  claimed_at: string | null;
  printing_at: string | null;
  completed_at: string | null;
  failed_at: string | null;
  cancelled_at: string | null;
  updated_at: string;
};

export type PrinterDeviceRow = {
  id: string;
  printer_name: string;
  connection_status: PrinterConnectionStatus;
  current_job_id: string | null;
  last_seen_at: string | null;
  created_at: string;
  updated_at: string;
};

export type TrackedOrderQueueRecord = {
  order_id: string;
  order_number: string;
  document_name: string;
  document_page_count: number;
  file_size: number;
  print_mode: DbPrintMode;
  print_sides: DbPrintSides;
  copies: number;
  page_range: string;
  payment_status: PaymentStatus;
  order_status: OrderStatus;
  queue_id: string | null;
  queue_number: number | null;
  queue_status: QueueStatus | null;
  jobs_ahead: number | null;
  estimated_wait_minutes: number | null;
  failure_reason: string | null;
  outcome_uncertain?: boolean;
  storage_cleanup_status?: StorageCleanupStatus;
  storage_cleaned_at?: string | null;
  printer_connection_status?: PrinterConnectionStatus | null;
  created_at: string;
  claimed_at: string | null;
  printing_at?: string | null;
  completed_at: string | null;
  updated_at: string;
};

export interface Database {
  public: {
    Tables: {
      print_orders: {
        Row: PrintOrderRow;
        Insert: {
          owner_user_id?: string;
          document_name: string;
          document_page_count: number;
          file_size: number;
          print_mode: DbPrintMode;
          print_sides: DbPrintSides;
          copies: number;
          page_range: string;
          payment_status?: 'awaiting_payment';
          order_status?: 'awaiting_payment';
          storage_object_path?: null;
        };
        Update: never;
        Relationships: [];
      };
      print_queue: {
        Row: PrintQueueRow;
        Insert: never;
        Update: never;
        Relationships: [];
      };
      printer_devices: {
        Row: PrinterDeviceRow;
        Insert: never;
        Update: never;
        Relationships: [];
      };
      student_notifications: {
        Row: StudentNotificationRow;
        Insert: never;
        Update: {
          is_read?: boolean;
          read_at?: string | null;
        };
        Relationships: [];
      };
    };
    Views: Record<string, never>;
    Functions: {
      create_print_order: {
        Args: {
          p_document_name: string;
          p_document_page_count: number;
          p_file_size: number;
          p_print_mode: DbPrintMode;
          p_print_sides: DbPrintSides;
          p_copies: number;
          p_page_range: string;
        };
        Returns: PrintOrderRow;
      };
      get_student_order_tracking: {
        Args: {
          p_order_number: string;
        };
        Returns: TrackedOrderQueueRecord[];
      };
      get_student_orders: {
        Args: {
          p_limit?: number;
        };
        Returns: TrackedOrderQueueRecord[];
      };
    };
    Enums: {
      print_mode: DbPrintMode;
      print_sides: DbPrintSides;
      payment_status: PaymentStatus;
      order_status: OrderStatus;
      queue_status: QueueStatus;
      printer_connection_status: PrinterConnectionStatus;
      storage_cleanup_status: StorageCleanupStatus;
      student_notification_type: StudentNotificationType;
    };
    CompositeTypes: Record<string, never>;
  };
}

export interface OrderStatusPresentation {
  readonly label: string;
  readonly badgeClass: string;
  readonly description: string;
}

export const ORDER_STATUS_META: Record<OrderStatus, OrderStatusPresentation> = {
  awaiting_payment: {
    label: 'Order Received',
    badgeClass: 'ds-badge ds-job-payment-pending',
    description: 'Your order has been received and is awaiting confirmation.',
  },
  paid: {
    label: 'Confirmed',
    badgeClass: 'ds-badge ds-job-paid',
    description: 'Your order is confirmed and being prepared for printing.',
  },
  queued: {
    label: 'Waiting in Queue',
    badgeClass: 'ds-badge ds-job-queued',
    description:
      'Your order is waiting in line and will start printing automatically.',
  },
  processing: {
    label: 'Processing',
    badgeClass: 'ds-badge qt-badge-processing',
    description: 'Your order is being prepared by the printing desk.',
  },
  downloading: {
    label: 'Preparing Document',
    badgeClass: 'ds-badge qt-badge-processing',
    description: 'Your document is being prepared and checked before printing.',
  },
  printing: {
    label: 'Printing',
    badgeClass: 'ds-badge ds-job-printing',
    description: 'Your document is currently printing.',
  },
  completed: {
    label: 'Printing Completed',
    badgeClass: 'ds-badge ds-job-completed',
    description: 'Your print job has been processed and is ready for pickup.',
  },
  failed: {
    label: 'Unable to Print',
    badgeClass: 'ds-badge ds-job-failed',
    description:
      'Something went wrong with your print job. Please contact the printing desk.',
  },
  cancelled: {
    label: 'Cancelled',
    badgeClass: 'ds-badge qt-badge-cancelled',
    description: 'This order was cancelled and will not be printed.',
  },
};

export const PAYMENT_STATUS_META: Record<
  PaymentStatus,
  { readonly label: string; readonly badgeClass: string }
> = {
  awaiting_payment: {
    label: 'Pending',
    badgeClass: 'ds-badge ds-badge-sm ds-job-payment-pending',
  },
  paid: {
    label: 'Confirmed',
    badgeClass: 'ds-badge ds-badge-sm ds-job-paid',
  },
  waived_test: {
    label: 'Campus Print',
    badgeClass: 'ds-badge ds-badge-sm ds-badge-neutral',
  },
  failed: {
    label: 'Unsuccessful',
    badgeClass: 'ds-badge ds-badge-sm ds-job-failed',
  },
  refunded: {
    label: 'Refunded',
    badgeClass: 'ds-badge ds-badge-sm ds-badge-neutral',
  },
};

export const CLEANUP_STATUS_META: Record<
  StorageCleanupStatus,
  {
    readonly label: string;
    readonly badgeClass: string;
    readonly description: string;
  }
> = {
  not_required: {
    label: 'Saved Safely',
    badgeClass: 'ds-badge ds-badge-sm ds-badge-neutral',
    description:
      'Your uploaded file is kept safe until your print job is completed.',
  },
  pending: {
    label: 'Removal Scheduled',
    badgeClass: 'ds-badge ds-badge-sm ds-badge-warning',
    description:
      'Printing is complete. Your uploaded file will be removed automatically shortly.',
  },
  deleted: {
    label: 'Automatically Removed',
    badgeClass: 'ds-badge ds-badge-sm ds-job-completed',
    description:
      'For your privacy, your uploaded file has been removed after printing completed.',
  },
  failed: {
    label: 'Removal Pending',
    badgeClass: 'ds-badge ds-badge-sm ds-badge-warning',
    description:
      'Your print job is complete. File removal will retry automatically without reprinting.',
  },
};
