import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import { BrandMark } from '../components/BrandMark';
import {
  AlertCircleIcon,
  ArrowLeftIcon,
  BellIcon,
  CheckCircleIcon,
  ClockIcon,
  InfoIcon,
  RefreshIcon,
} from '../components/Icons';
import {
  isSupabaseConfigured,
  SUPABASE_NOT_CONFIGURED_MESSAGE,
} from '../lib/supabaseClient';
import {
  getLocalTrackingHistory,
  type LocalTrackingEntry,
} from '../services/orderSubmissionService';
import {
  fetchOrderByTrackingId,
  type OrderTrackingResult,
} from '../services/printQueueService';
import {
  CLEANUP_STATUS_META,
  ORDER_STATUS_META,
} from '../types/database';
import {
  buildNotificationsForTrackedOrder,
  buildOrderTimeline,
  formatOrderTimestamp,
  getPrinterNoticeMessage,
  isOrderConfirmedCompleted,
  isOrderOutcomeUncertain,
  normalizeTrackingId,
  parseTrackingHashParam,
  sanitizeStudentMessage,
  type PublicTrackedOrder,
  type TrackingNotificationItem,
} from '../utils/orderTrackingUtils';

interface QueueTrackingPageProps {
  onBackHome: () => void;
}

const POLL_INTERVAL_MS = 6_000;
const READ_NOTIFS_KEY = 'xp_tracking_notif_read_v1';

function readLocalReadIds(): Set<string> {
  try {
    const raw = window.localStorage.getItem(READ_NOTIFS_KEY);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? new Set(parsed.map(String)) : new Set();
  } catch {
    return new Set();
  }
}

function saveLocalReadIds(ids: Set<string>): void {
  try {
    window.localStorage.setItem(
      READ_NOTIFS_KEY,
      JSON.stringify(Array.from(ids).slice(-200))
    );
  } catch {
    // Ignore storage quota errors
  }
}

export function QueueTrackingPage({ onBackHome }: QueueTrackingPageProps) {
  const [trackingInput, setTrackingInput] = useState(
    () => parseTrackingHashParam(window.location.hash) ?? ''
  );
  const [activeTrackingId, setActiveTrackingId] = useState<string | null>(null);
  const [trackedOrder, setTrackedOrder] = useState<PublicTrackedOrder | null>(
    null
  );
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [infoMessage, setInfoMessage] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState(false);

  const [recentOnDevice, setRecentOnDevice] = useState<LocalTrackingEntry[]>(
    () => getLocalTrackingHistory()
  );
  const [readIds, setReadIds] = useState<Set<string>>(() => readLocalReadIds());
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const autoLoadedHashRef = useRef<string | null>(null);

  const applyResult = useCallback((result: OrderTrackingResult) => {
    switch (result.status) {
      case 'found':
        setActiveTrackingId(result.trackingId);
        setTrackedOrder(result.order);
        setErrorMessage(null);
        setInfoMessage(null);
        setCopiedId(false);
        break;
      case 'not-found':
        setActiveTrackingId(null);
        setTrackedOrder(null);
        setErrorMessage(null);
        setInfoMessage(result.message);
        break;
      case 'rate-limited':
      case 'error':
        setInfoMessage(null);
        setErrorMessage(result.message);
        break;
      case 'not-configured':
        setActiveTrackingId(null);
        setTrackedOrder(null);
        setErrorMessage(null);
        setInfoMessage(result.message);
        break;
    }
  }, []);

  const lookupTrackingId = useCallback(
    async (rawId: string, showSpinner = false) => {
      if (!isSupabaseConfigured) return;
      if (showSpinner) {
        setIsLoading(true);
        setErrorMessage(null);
        setInfoMessage(null);
      }
      const result = await fetchOrderByTrackingId(rawId);
      if (showSpinner) {
        setIsLoading(false);
      }
      applyResult(result);
    },
    [applyResult]
  );

  // Auto-load deep-linked #track?tid=TRK-... without requiring login
  useEffect(() => {
    setRecentOnDevice(getLocalTrackingHistory());
    const tid = parseTrackingHashParam(window.location.hash);
    if (tid && autoLoadedHashRef.current !== tid) {
      autoLoadedHashRef.current = tid;
      setTrackingInput(tid);
      void lookupTrackingId(tid, true);
    }
  }, [lookupTrackingId]);

  // Automatic status polling while active or waiting on PDF cleanup
  useEffect(() => {
    if (!activeTrackingId || !trackedOrder || !isSupabaseConfigured) return;
    const isTerminal =
      (isOrderConfirmedCompleted(trackedOrder) ||
        trackedOrder.order_status === 'failed' ||
        trackedOrder.order_status === 'cancelled') &&
      (trackedOrder.storage_cleanup_status === 'deleted' ||
        trackedOrder.storage_cleanup_status === 'not_required');

    if (isTerminal) return;

    const timer = window.setInterval(() => {
      void lookupTrackingId(activeTrackingId, false);
    }, POLL_INTERVAL_MS);

    return () => window.clearInterval(timer);
  }, [activeTrackingId, trackedOrder, lookupTrackingId]);

  const notifications = useMemo(() => {
    if (!activeTrackingId || !trackedOrder) return [];
    return buildNotificationsForTrackedOrder(
      activeTrackingId,
      trackedOrder,
      readIds
    );
  }, [activeTrackingId, trackedOrder, readIds]);

  const unreadCount = useMemo(
    () => notifications.filter((n) => !n.is_read).length,
    [notifications]
  );

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const cleaned = normalizeTrackingId(trackingInput);
    if (!cleaned) return;
    setTrackingInput(cleaned);
    await lookupTrackingId(cleaned, true);
  };

  const handleMarkNotificationRead = (item: TrackingNotificationItem) => {
    if (item.is_read) return;
    const next = new Set(readIds);
    next.add(item.id);
    setReadIds(next);
    saveLocalReadIds(next);
  };

  const handleMarkAllRead = () => {
    const next = new Set(readIds);
    for (const item of notifications) {
      next.add(item.id);
    }
    setReadIds(next);
    saveLocalReadIds(next);
  };

  const timeline = trackedOrder ? buildOrderTimeline(trackedOrder) : null;
  const printerNotice = trackedOrder
    ? getPrinterNoticeMessage(trackedOrder)
    : null;
  const isUncertain = trackedOrder
    ? isOrderOutcomeUncertain(trackedOrder)
    : false;
  const cleanupStatus = trackedOrder?.storage_cleanup_status ?? 'not_required';
  const cleanupMeta = CLEANUP_STATUS_META[cleanupStatus];
  const orderStatusMeta = trackedOrder
    ? ORDER_STATUS_META[trackedOrder.order_status]
    : null;

  return (
    <div className="up-page" data-theme="dark">
      <header className="up-header">
        <div className="ds-container up-header-inner">
          <button
            type="button"
            className="up-brand-btn"
            onClick={onBackHome}
            aria-label="Xerox Printing — return to homepage"
          >
            <BrandMark className="hp-brand-mark" />
            <span>Xerox Printing</span>
          </button>

          <div className="qt-header-actions">
            {trackedOrder && (
              <button
                type="button"
                className="ds-btn ds-btn-secondary ds-btn-sm qt-notif-trigger"
                aria-expanded={notificationsOpen}
                aria-controls="order-notifications-panel"
                onClick={() => setNotificationsOpen((prev) => !prev)}
              >
                <BellIcon className="ds-icon ds-icon-xs" />
                <span className="up-header-back-label-long">Notifications</span>
                {unreadCount > 0 && (
                  <span
                    className="qt-unread-badge"
                    aria-label={`${unreadCount} unread notifications`}
                  >
                    {unreadCount}
                  </span>
                )}
              </button>
            )}

            <button
              type="button"
              className="ds-btn ds-btn-secondary ds-btn-sm"
              onClick={onBackHome}
            >
              <ArrowLeftIcon className="ds-icon ds-icon-xs" />
              <span>
                Back<span className="up-header-back-label-long"> to Home</span>
              </span>
            </button>
          </div>
        </div>
      </header>

      <main className="up-main">
        <div className="ds-container">
          <div className="up-page-header">
            <p className="ds-overline">Order Tracking</p>
            <h1 className="up-page-title">Track your print order</h1>
            <p className="up-page-subtitle">
              Enter your unique Tracking ID below — no login or account needed.
              Status updates automatically until printing completes.
            </p>
          </div>

          <div className="qt-layout">
            {!isSupabaseConfigured && (
              <div className="ds-alert ds-alert-warning" role="note">
                <AlertCircleIcon className="ds-icon up-alert-icon-warning" />
                <div>
                  <p className="ds-alert-title">
                    Service temporarily unavailable
                  </p>
                  <p className="ds-alert-description">
                    {SUPABASE_NOT_CONFIGURED_MESSAGE}
                  </p>
                </div>
              </div>
            )}

            {/* Tracking ID Lookup Card */}
            <section className="ds-card" aria-labelledby="track-lookup-title">
              <div className="ds-card-header">
                <div>
                  <h2 id="track-lookup-title" className="ds-card-title">
                    Enter Tracking ID
                  </h2>
                  <p className="ds-card-description">
                    Your personal Tracking ID shows only your own print order.
                  </p>
                </div>
                {trackedOrder && (
                  <span className="qt-live-chip">
                    <span
                      className="qt-live-dot"
                      data-live="true"
                      aria-hidden="true"
                    />
                    Auto-updating
                  </span>
                )}
              </div>

              <div className="ds-card-body">
                <form
                  className="qt-search-row"
                  onSubmit={(e) => void handleSubmit(e)}
                >
                  <div className="ds-field qt-search-field">
                    <label htmlFor="tracking-id-input" className="ds-field-label">
                      Tracking ID
                    </label>
                    <input
                      id="tracking-id-input"
                      type="text"
                      className="ds-input ds-mono"
                      placeholder="TRK-XXXXX-XXXXX-XXXXX-XXXXX"
                      autoComplete="off"
                      spellCheck={false}
                      value={trackingInput}
                      disabled={!isSupabaseConfigured || isLoading}
                      onChange={(e) => setTrackingInput(e.target.value)}
                    />
                  </div>
                  <button
                    type="submit"
                    className="ds-btn ds-btn-primary"
                    disabled={
                      !isSupabaseConfigured ||
                      isLoading ||
                      trackingInput.trim().length === 0
                    }
                  >
                    {isLoading ? (
                      <>
                        <span
                          className="ds-spinner ds-spinner-sm ds-spinner-inverse"
                          aria-hidden="true"
                        />
                        <span>Checking…</span>
                      </>
                    ) : (
                      <span>Check Status</span>
                    )}
                  </button>
                </form>

                {errorMessage && (
                  <div
                    className="ds-alert ds-alert-error up-upload-alert"
                    role="alert"
                  >
                    <AlertCircleIcon className="ds-icon up-alert-icon-error" />
                    <p className="ds-alert-description">{errorMessage}</p>
                  </div>
                )}

                {infoMessage && (
                  <div
                    className="ds-alert ds-alert-info up-upload-alert"
                    role="status"
                  >
                    <InfoIcon className="ds-icon hp-alert-icon" />
                    <p className="ds-alert-description">{infoMessage}</p>
                  </div>
                )}
              </div>
            </section>

            {/* In-Site Notifications Panel */}
            {notificationsOpen && trackedOrder && (
              <section
                id="order-notifications-panel"
                className="ds-card"
                aria-labelledby="notifications-panel-title"
              >
                <div className="ds-card-header">
                  <div>
                    <h2
                      id="notifications-panel-title"
                      className="ds-card-title"
                    >
                      Order Notifications
                    </h2>
                    <p className="ds-card-description">
                      Events for your tracked order only. Private links and
                      internal details are never shown.
                    </p>
                  </div>
                  {unreadCount > 0 && (
                    <button
                      type="button"
                      className="ds-btn ds-btn-secondary ds-btn-sm"
                      onClick={handleMarkAllRead}
                    >
                      Mark all read
                    </button>
                  )}
                </div>
                <div className="ds-card-body">
                  <ul className="qt-notif-list">
                    {notifications.map((item) => (
                      <li key={item.id}>
                        <button
                          type="button"
                          className={`qt-notif-item${item.is_read ? '' : ' is-unread'}`}
                          data-kind={item.notification_type}
                          onClick={() => handleMarkNotificationRead(item)}
                        >
                          <div className="qt-notif-top">
                            <span className="qt-notif-title">
                              {!item.is_read && (
                                <span
                                  className="qt-notif-unread-dot"
                                  aria-hidden="true"
                                />
                              )}
                              {item.title}
                            </span>
                            <span className="qt-notif-time">
                              {formatOrderTimestamp(item.created_at)}
                            </span>
                          </div>
                          <p className="qt-notif-msg">{item.message}</p>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              </section>
            )}

            {/* Tracked Order Details & 5-Step Timeline */}
            {trackedOrder && activeTrackingId && orderStatusMeta && timeline && (
              <>
                <section
                  className="ds-card"
                  aria-labelledby="tracked-status-title"
                >
                  <div className="ds-card-header">
                    <div style={{ minWidth: 0 }}>
                      <h2 id="tracked-status-title" className="ds-card-title">
                        {trackedOrder.document_name}
                      </h2>
                      <p
                        className="ds-card-description ds-mono"
                        style={{ wordBreak: 'break-all' }}
                      >
                        {activeTrackingId}
                      </p>
                    </div>
                    <div className="qt-header-actions">
                      <button
                        type="button"
                        className="ds-btn ds-btn-ghost ds-btn-sm"
                        onClick={() => {
                          void navigator.clipboard?.writeText(activeTrackingId);
                          setCopiedId(true);
                        }}
                      >
                        {copiedId ? 'Copied!' : 'Copy ID'}
                      </button>
                      <button
                        type="button"
                        className="ds-btn ds-btn-secondary ds-btn-sm"
                        onClick={() =>
                          void lookupTrackingId(activeTrackingId, true)
                        }
                      >
                        <RefreshIcon className="ds-icon ds-icon-xs" />
                        <span>Refresh</span>
                      </button>
                    </div>
                  </div>

                  <div className="ds-card-body">
                    <div className="qt-metrics-grid">
                      <div className="qt-metric-card">
                        <p className="qt-metric-label">Current status</p>
                        <p
                          className="qt-metric-value"
                          style={{ fontSize: 'var(--text-base)' }}
                        >
                          {isUncertain
                            ? 'Print Outcome Uncertain'
                            : orderStatusMeta.label}
                        </p>
                      </div>

                      <div className="qt-metric-card">
                        <p className="qt-metric-label">Jobs ahead</p>
                        <p className="qt-metric-value">
                          {trackedOrder.jobs_ahead !== null ? (
                            trackedOrder.jobs_ahead
                          ) : (
                            <span className="qt-metric-muted">—</span>
                          )}
                        </p>
                      </div>

                      <div className="qt-metric-card">
                        <p className="qt-metric-label">Pages &times; Copies</p>
                        <p className="qt-metric-value">
                          {trackedOrder.document_page_count}p &times;{' '}
                          {trackedOrder.copies}
                        </p>
                      </div>
                    </div>

                    <div className="qt-status-panel">
                      <div className="qt-status-header">
                        <span
                          className={
                            isUncertain
                              ? 'ds-badge ds-badge-warning'
                              : orderStatusMeta.badgeClass
                          }
                        >
                          <span className="ds-status-dot" aria-hidden="true" />
                          {isUncertain
                            ? 'Print Outcome Uncertain'
                            : orderStatusMeta.label}
                        </span>
                      </div>

                      <p className="qt-status-message">
                        {isUncertain
                          ? 'The print outcome could not be confirmed automatically. Do not resubmit this order yet; please check with the print counter first.'
                          : orderStatusMeta.description}
                      </p>

                      <div className="qt-timestamps-row">
                        <span className="qt-timestamp-chip">
                          <ClockIcon className="ds-icon ds-icon-xs" />
                          Submitted:{' '}
                          {formatOrderTimestamp(trackedOrder.created_at)}
                        </span>
                        <span className="qt-timestamp-chip">
                          <ClockIcon className="ds-icon ds-icon-xs" />
                          Latest update:{' '}
                          {formatOrderTimestamp(trackedOrder.updated_at)}
                        </span>
                      </div>

                      {printerNotice && (
                        <div
                          className={`ds-alert ds-alert-${printerNotice.severity} up-upload-alert`}
                          role="status"
                        >
                          <AlertCircleIcon className="ds-icon up-alert-icon-warning" />
                          <p className="ds-alert-description">
                            {printerNotice.message}
                          </p>
                        </div>
                      )}

                      {timeline.terminalException && (
                        <div
                          className={`ds-alert ${
                            timeline.terminalException.kind === 'uncertain'
                              ? 'ds-alert-warning'
                              : timeline.terminalException.kind === 'failed'
                                ? 'ds-alert-error'
                                : 'ds-alert-info'
                          } up-upload-alert`}
                          role="alert"
                        >
                          <AlertCircleIcon
                            className={`ds-icon ${
                              timeline.terminalException.kind === 'failed'
                                ? 'up-alert-icon-error'
                                : 'up-alert-icon-warning'
                            }`}
                          />
                          <div>
                            <p className="ds-alert-title">
                              {timeline.terminalException.title}
                            </p>
                            <p className="ds-alert-description">
                              {sanitizeStudentMessage(
                                timeline.terminalException.message
                              )}
                            </p>
                          </div>
                        </div>
                      )}
                    </div>

                    <div className="qt-timeline-section">
                      <h3 className="qt-section-subtitle">
                        Print Progress Timeline
                      </h3>
                      <ol
                        className="qt-timeline"
                        aria-label="Order progress timeline"
                      >
                        {timeline.steps.map((step, index) => (
                          <li
                            key={step.key}
                            className="qt-timeline-step"
                            data-state={step.state}
                            aria-current={
                              step.state === 'active' ? 'step' : undefined
                            }
                          >
                            <div
                              className="qt-timeline-marker"
                              aria-hidden="true"
                            >
                              {step.state === 'done' ? (
                                <CheckCircleIcon className="ds-icon ds-icon-xs" />
                              ) : step.state === 'failed' ||
                                step.state === 'uncertain' ? (
                                <AlertCircleIcon className="ds-icon ds-icon-xs" />
                              ) : (
                                <span>{index + 1}</span>
                              )}
                            </div>
                            <div className="qt-timeline-content">
                              <div className="qt-timeline-row">
                                <span className="qt-timeline-label">
                                  {step.label}
                                </span>
                                {step.timestamp && (
                                  <span className="qt-timeline-time">
                                    {formatOrderTimestamp(step.timestamp)}
                                  </span>
                                )}
                              </div>
                              <p className="qt-timeline-desc">
                                {step.description}
                              </p>
                            </div>
                          </li>
                        ))}
                      </ol>
                    </div>

                    <dl className="qt-details-grid">
                      <div>
                        <dt className="rv-meta-label">Number of pages</dt>
                        <dd className="rv-meta-value ds-tabular">
                          {trackedOrder.document_page_count}{' '}
                          {trackedOrder.document_page_count === 1
                            ? 'page'
                            : 'pages'}
                        </dd>
                      </div>
                      <div>
                        <dt className="rv-meta-label">Copies</dt>
                        <dd className="rv-meta-value ds-tabular">
                          {trackedOrder.copies}{' '}
                          {trackedOrder.copies === 1 ? 'copy' : 'copies'}
                        </dd>
                      </div>
                      <div>
                        <dt className="rv-meta-label">Colour mode</dt>
                        <dd className="rv-meta-value">
                          {trackedOrder.print_mode === 'black_white'
                            ? 'Black & White'
                            : 'Colour'}
                        </dd>
                      </div>
                      <div>
                        <dt className="rv-meta-label">Print layout</dt>
                        <dd className="rv-meta-value">
                          {trackedOrder.print_sides === 'single'
                            ? 'Single-sided'
                            : 'Double-sided'}
                        </dd>
                      </div>
                      <div>
                        <dt className="rv-meta-label">Page range</dt>
                        <dd className="rv-meta-value ds-mono">
                          {trackedOrder.page_range}
                        </dd>
                      </div>
                      <div>
                        <dt className="rv-meta-label">Latest status update</dt>
                        <dd className="rv-meta-value">
                          {formatOrderTimestamp(trackedOrder.updated_at)}
                        </dd>
                      </div>
                    </dl>
                  </div>
                </section>

                {/* Separate File Privacy & Removal Status Card */}
                <section
                  className="ds-card"
                  aria-labelledby="pdf-cleanup-status-title"
                >
                  <div className="ds-card-header">
                    <div>
                      <h2
                        id="pdf-cleanup-status-title"
                        className="ds-card-title"
                      >
                        Document Privacy Status
                      </h2>
                      <p className="ds-card-description">
                        Shown separately from your print status. For privacy,
                        your uploaded file is removed after printing finishes.
                      </p>
                    </div>
                    <span className={cleanupMeta.badgeClass}>
                      <span className="ds-status-dot" aria-hidden="true" />
                      {cleanupMeta.label}
                    </span>
                  </div>
                  <div className="ds-card-body">
                    <p className="ds-body-sm qt-cleanup-desc">
                      {cleanupMeta.description}
                    </p>
                    {trackedOrder.storage_cleaned_at && (
                      <p className="qt-cleanup-time">
                        Removed on:{' '}
                        {formatOrderTimestamp(trackedOrder.storage_cleaned_at)}
                      </p>
                    )}
                  </div>
                </section>
              </>
            )}

            {/* Browser-Local Recent Tracking IDs (no server list, no accounts) */}
            {recentOnDevice.length > 0 && (
              <section
                className="ds-card"
                aria-labelledby="recent-device-orders-title"
              >
                <div className="ds-card-header">
                  <div>
                    <h2
                      id="recent-device-orders-title"
                      className="ds-card-title"
                    >
                      Recent Orders on This Device
                    </h2>
                    <p className="ds-card-description">
                      Saved only in your browser for convenience. Tap any entry
                      to check its latest status.
                    </p>
                  </div>
                </div>
                <div className="ds-card-body">
                  <ul className="qt-recent-list">
                    {recentOnDevice.map((entry) => (
                      <li key={entry.trackingId}>
                        <button
                          type="button"
                          className={`qt-recent-row${
                            activeTrackingId === entry.trackingId
                              ? ' is-selected'
                              : ''
                          }`}
                          onClick={() => {
                            setTrackingInput(entry.trackingId);
                            void lookupTrackingId(entry.trackingId, true);
                          }}
                        >
                          <div className="qt-recent-main">
                            <span className="qt-recent-id ds-mono">
                              {entry.trackingId}
                            </span>
                            <span className="qt-recent-meta">
                              {entry.documentName}
                            </span>
                          </div>
                          <span className="qt-recent-time">
                            {formatOrderTimestamp(entry.submittedAt)}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              </section>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
