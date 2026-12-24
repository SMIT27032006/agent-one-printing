import { useEffect, useRef, useState } from 'react';
import { BrandMark } from '../components/BrandMark';
import {
  AlertCircleIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckCircleIcon,
  CloseIcon,
  FileTextIcon,
  InfoIcon,
  RefreshIcon,
  SlidersIcon,
} from '../components/Icons';
import {
  PRICING_PAYMENT_BLOCKED_REASON,
  PRICING_UNAVAILABLE_MESSAGE,
} from '../config/pricingConfig';
import { usePrintOrder } from '../state/usePrintOrder';
import { formatFileSize } from '../utils/pdfUtils';
import {
  saveLocalTrackingId,
  submitDirectTestOrder,
  type DirectOrderSuccess,
} from '../services/orderSubmissionService';

interface OrderReviewPageProps {
  onBackToEdit: () => void;
  onBackHome: () => void;
  onTrackOrder: (orderNumber?: string) => void;
}

export function OrderReviewPage({
  onBackToEdit,
  onBackHome,
  onTrackOrder,
}: OrderReviewPageProps) {
  const {
    selectedDoc,
    colorMode,
    duplexMode,
    copiesValidation,
    pageRangeMode,
    pageRangeValidation,
    pricingResult,
  } = usePrintOrder();

  const [showPaymentNotice, setShowPaymentNotice] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [uploadStatusLabel, setUploadStatusLabel] = useState<string>('Submitting Order…');
  const [uploadPercent, setUploadPercent] = useState<number | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submittedOrder, setSubmittedOrder] = useState<DirectOrderSuccess | null>(null);
  const [copiedTrackingId, setCopiedTrackingId] = useState(false);
  const closeModalBtnRef = useRef<HTMLButtonElement>(null);

  const handleDirectSubmit = async () => {
    if (!selectedDoc || !copiesValidation.valid || !copiesValidation.value) return;
    if (selectedDoc.category === 'pdf' && selectedDoc.pageCount === null) {
      setSubmitError('We could not read the page count for this PDF. Please choose a different file.');
      return;
    }

    setIsSubmitting(true);
    setUploadPercent(0);
    setUploadStatusLabel('Preparing your document…');
    setSubmitError(null);
    setSubmittedOrder(null);

    const normalizedRange =
      pageRangeMode === 'all'
        ? selectedDoc.pageCount !== null
          ? `1-${selectedDoc.pageCount}`
          : 'all'
        : pageRangeValidation.normalized;

    const result = await submitDirectTestOrder({
      file: selectedDoc.file,
      documentName: selectedDoc.name,
      documentPageCount: selectedDoc.pageCount ?? 1,
      contentType: selectedDoc.mimeType,
      colorMode,
      duplexMode,
      copies: copiesValidation.value,
      pageRange: normalizedRange,
      onProgress: ({ percent, stage, uploadedBytes, totalBytes }) => {
        setUploadPercent(percent);
        if (stage === 'preparing') {
          setUploadStatusLabel('Preparing your document…');
        } else if (stage === 'queuing') {
          setUploadStatusLabel('Placing your order…');
        } else if (percent !== null) {
          const uploadedMb = (uploadedBytes / (1024 * 1024)).toFixed(1);
          const totalMb = (totalBytes / (1024 * 1024)).toFixed(1);
          setUploadStatusLabel(`Uploading ${percent}% (${uploadedMb}/${totalMb} MB)`);
        } else {
          setUploadStatusLabel('Uploading your document…');
        }
      },
    });

    setIsSubmitting(false);

    if (!result.ok) {
      setSubmitError(result.error);
      return;
    }

    if (result.data.tracking_id) {
      saveLocalTrackingId(result.data.tracking_id, selectedDoc.name);
    }
    setCopiedTrackingId(false);
    setSubmittedOrder(result.data);
    setShowPaymentNotice(true);
  };

  useEffect(() => {
    if (!showPaymentNotice) return;

    const previouslyFocused = document.activeElement as HTMLElement | null;
    closeModalBtnRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setShowPaymentNotice(false);
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    document.body.style.overflow = 'hidden';

    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.body.style.overflow = '';
      previouslyFocused?.focus();
    };
  }, [showPaymentNotice]);

  const { geometry } = pricingResult;

  const isConfigurationValid =
    copiesValidation.valid && pageRangeValidation.valid;

  const canContinueToPayment =
    selectedDoc !== null &&
    isConfigurationValid &&
    (pricingResult.status === 'calculated' ||
      (pricingResult.status === 'page-count-unavailable' &&
        selectedDoc.requiresConversion &&
        selectedDoc.pageCount === null));

  const billingPolicyLabel =
    pricingResult.billingBasis === 'per-physical-sheet'
      ? 'Per physical sheet'
      : pricingResult.billingBasis === 'per-printed-side'
        ? 'Per printed page'
        : 'Not configured';

  const pageRangeDisplay = (() => {
    if (!selectedDoc) return '—';
    if (pageRangeMode === 'all') {
      return selectedDoc.pageCount !== null
        ? `All pages (1–${selectedDoc.pageCount})`
        : 'All pages';
    }
    if (!pageRangeValidation.valid) {
      return 'Invalid range';
    }
    return pageRangeValidation.normalized;
  })();

  const copiesDisplay =
    copiesValidation.valid && copiesValidation.value !== null
      ? `${copiesValidation.value} ${copiesValidation.value === 1 ? 'copy' : 'copies'}`
      : 'Invalid quantity';

  const formatMetric = (value: number | null, singular: string, plural: string) =>
    value === null ? '—' : `${value} ${value === 1 ? singular : plural}`;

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

          <button
            type="button"
            className="ds-btn ds-btn-secondary ds-btn-sm"
            onClick={onBackToEdit}
          >
            <ArrowLeftIcon className="ds-icon ds-icon-xs" />
            <span>
              Back<span className="up-header-back-label-long"> to Edit</span>
            </span>
          </button>
        </div>
      </header>

      <main className="up-main">
        <div className="ds-container">
          {!selectedDoc ? (
            <div className="rv-empty-wrapper">
              <div className="ds-empty-state">
                <span className="ds-empty-icon" aria-hidden="true">
                  <FileTextIcon className="ds-icon ds-icon-lg" />
                </span>
                <h1 className="ds-empty-title">No document ready for review</h1>
                <p className="ds-empty-description">
                  Select a supported document (PDF, JPG, JPEG, PNG, DOC, DOCX,
                  PPT, PPTX, XLS, XLSX, or TXT) and configure your print
                  settings before reviewing your order. Documents remain in
                  browser memory and are cleared when the page is reloaded.
                </p>
                <div className="ds-empty-actions">
                  <button
                    type="button"
                    className="ds-btn ds-btn-primary"
                    onClick={onBackToEdit}
                  >
                    <span>Upload Document</span>
                    <ArrowRightIcon className="ds-icon ds-icon-xs" />
                  </button>
                  <button
                    type="button"
                    className="ds-btn ds-btn-secondary"
                    onClick={onBackHome}
                  >
                    Back to Home
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <>
              <div className="up-page-header">
                <p className="ds-overline">Order Review</p>
                <h1 className="up-page-title">Review your print order</h1>
                <p className="up-page-subtitle">
                  Confirm your selected PDF, print configuration, page output,
                  and pricing status before proceeding.
                </p>
              </div>

              <ol className="rv-steps" aria-label="Order progress">
                <li className="rv-step" data-state="done">
                  <span className="rv-step-dot" aria-hidden="true">
                    <CheckCircleIcon className="ds-icon ds-icon-xs" />
                  </span>
                  <span>Upload &amp; Configure</span>
                </li>
                <li className="rv-step-sep" aria-hidden="true">
                  &rsaquo;
                </li>
                <li className="rv-step" data-state="active" aria-current="step">
                  <span className="rv-step-dot" aria-hidden="true">
                    2
                  </span>
                  <span>Review Order</span>
                </li>
                <li className="rv-step-sep" aria-hidden="true">
                  &rsaquo;
                </li>
                <li className="rv-step" data-state="upcoming">
                  <span className="rv-step-dot" aria-hidden="true">
                    3
                  </span>
                  <span>Track Order</span>
                </li>
              </ol>

              {!isConfigurationValid && (
                <div
                  className="ds-alert ds-alert-error hp-pricing-notice"
                  role="alert"
                >
                  <AlertCircleIcon className="ds-icon up-alert-icon-error" />
                  <div>
                    <p className="ds-alert-title">
                      Print configuration needs attention
                    </p>
                    <p className="ds-alert-description">
                      {!copiesValidation.valid
                        ? copiesValidation.error
                        : pageRangeValidation.error}
                    </p>
                  </div>
                </div>
              )}

              <div className="up-workspace">
                <div className="up-config-column">
                  {/* Document Details */}
                  <section
                    className="ds-card"
                    aria-labelledby="review-doc-title"
                  >
                    <div className="ds-card-header">
                      <div>
                        <h2 id="review-doc-title" className="ds-card-title">
                          Document Details
                        </h2>
                        <p className="ds-card-description">
                          Verified locally in your browser.
                        </p>
                      </div>
                      <button
                        type="button"
                        className="ds-btn ds-btn-secondary ds-btn-sm"
                        onClick={onBackToEdit}
                      >
                        <RefreshIcon className="ds-icon ds-icon-xs" />
                        <span>Replace File</span>
                      </button>
                    </div>

                    <div className="ds-card-body">
                      <div className="rv-doc-row">
                        <div className="rv-doc-identity">
                          <span className="rv-doc-icon" aria-hidden="true">
                            <FileTextIcon />
                          </span>
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <p className="rv-doc-name" title={selectedDoc.name}>
                              {selectedDoc.name}
                            </p>
                            <p className="ds-meta">{selectedDoc.formatLabel} Document</p>
                          </div>
                        </div>
                        <span className="ds-badge ds-badge-sm ds-job-uploaded">
                          <span className="ds-status-dot" aria-hidden="true" />
                          Ready
                        </span>
                      </div>

                      <dl className="rv-meta-grid">
                        <div>
                          <dt className="rv-meta-label">Page count</dt>
                          <dd className="rv-meta-value ds-tabular">
                            {selectedDoc.pageCount !== null
                              ? `${selectedDoc.pageCount} ${
                                  selectedDoc.pageCount === 1 ? 'page' : 'pages'
                                }`
                              : 'Confirmed before printing'}
                          </dd>
                        </div>
                        <div>
                          <dt className="rv-meta-label">File size</dt>
                          <dd className="rv-meta-value ds-tabular">
                            {formatFileSize(selectedDoc.sizeBytes)}
                          </dd>
                        </div>
                        <div>
                          <dt className="rv-meta-label">Format</dt>
                          <dd className="rv-meta-value">
                            {selectedDoc.formatLabel} ({selectedDoc.extension})
                          </dd>
                        </div>
                      </dl>

                      {selectedDoc.pageCountWarning && (
                        <div
                          className="ds-alert ds-alert-warning up-upload-alert"
                          role="note"
                        >
                          <AlertCircleIcon className="ds-icon up-alert-icon-warning" />
                          <p className="ds-alert-description">
                            {selectedDoc.pageCountWarning}
                          </p>
                        </div>
                      )}
                    </div>
                  </section>

                  {/* Print Configuration */}
                  <section
                    className="ds-card"
                    aria-labelledby="review-config-title"
                  >
                    <div className="ds-card-header">
                      <div>
                        <h2 id="review-config-title" className="ds-card-title">
                          Print Configuration
                        </h2>
                        <p className="ds-card-description">
                          Selected settings for this print job.
                        </p>
                      </div>
                      <button
                        type="button"
                        className="ds-btn ds-btn-secondary ds-btn-sm"
                        onClick={onBackToEdit}
                      >
                        <SlidersIcon className="ds-icon ds-icon-xs" />
                        <span>Edit Print Settings</span>
                      </button>
                    </div>

                    <div className="ds-card-body">
                      <dl className="rv-spec-grid">
                        <div className="rv-spec-tile">
                          <dt className="rv-meta-label">Ink mode</dt>
                          <dd className="rv-spec-value">
                            {colorMode === 'bw' ? (
                              <>
                                <span
                                  className="ds-print-swatch-bw"
                                  aria-hidden="true"
                                />
                                <span>Black &amp; White</span>
                              </>
                            ) : (
                              <>
                                <span
                                  className="ds-print-swatch-colour"
                                  aria-hidden="true"
                                >
                                  <span className="ds-print-swatch-c" />
                                  <span className="ds-print-swatch-m" />
                                  <span className="ds-print-swatch-y" />
                                </span>
                                <span>Colour</span>
                              </>
                            )}
                          </dd>
                        </div>

                        <div className="rv-spec-tile">
                          <dt className="rv-meta-label">Print layout</dt>
                          <dd className="rv-spec-value">
                            {duplexMode === 'single-sided'
                              ? 'Single-sided'
                              : 'Double-sided'}
                          </dd>
                        </div>

                        <div className="rv-spec-tile">
                          <dt className="rv-meta-label">Number of copies</dt>
                          <dd
                            className={`rv-spec-value ds-tabular${
                              !copiesValidation.valid
                                ? ' up-summary-value-error'
                                : ''
                            }`}
                          >
                            {copiesDisplay}
                          </dd>
                        </div>

                        <div className="rv-spec-tile">
                          <dt className="rv-meta-label">Selected page range</dt>
                          <dd
                            className={`rv-spec-value ds-tabular${
                              pageRangeMode === 'custom' &&
                              !pageRangeValidation.valid
                                ? ' up-summary-value-error'
                                : ''
                            }`}
                          >
                            {pageRangeDisplay}
                          </dd>
                        </div>
                      </dl>

                      {/* Distinct separation of pages, printed sides, and physical sheets */}
                      <div className="rv-geometry-section">
                        <h3 className="rv-geometry-heading">Output Breakdown</h3>
                        <dl className="rv-geometry-grid">
                          <div className="rv-geometry-card">
                            <dt className="rv-meta-label">
                              Pages selected (per copy)
                            </dt>
                            <dd className="rv-geometry-num">
                              {formatMetric(
                                geometry.selectedPagesPerCopy,
                                'page',
                                'pages'
                              )}
                            </dd>
                          </div>

                          <div className="rv-geometry-card">
                            <dt className="rv-meta-label">
                              Printed sides (total)
                            </dt>
                            <dd className="rv-geometry-num">
                              {formatMetric(
                                geometry.totalPrintedSides,
                                'side',
                                'sides'
                              )}
                            </dd>
                          </div>

                          <div className="rv-geometry-card">
                            <dt className="rv-meta-label">
                              Physical sheets (total)
                            </dt>
                            <dd className="rv-geometry-num">
                              {formatMetric(
                                geometry.totalPhysicalSheets,
                                'sheet',
                                'sheets'
                              )}
                            </dd>
                          </div>
                        </dl>
                        <p className="rv-geometry-note">
                          {duplexMode === 'double-sided'
                            ? 'Double-sided prints 2 pages per sheet (front and back). Odd page counts leave the final back side blank.'
                            : 'Single-sided prints 1 page on each sheet.'}
                        </p>
                      </div>
                    </div>
                  </section>
                </div>

                {/* Right Column: Order Summary & Pricing */}
                <div className="up-summary-column">
                  <aside
                    className="ds-card"
                    aria-labelledby="review-summary-title"
                  >
                    <div className="ds-card-header">
                      <div>
                        <h2 id="review-summary-title" className="ds-card-title">
                          Order Summary
                        </h2>
                        <p className="ds-card-description">
                          Calculated from your actual document and settings.
                        </p>
                      </div>
                    </div>

                    <div className="ds-card-body">
                      <dl className="up-summary-list">
                        <div className="up-summary-row">
                          <dt className="up-summary-label">Pages selected</dt>
                          <dd
                            className={`up-summary-value ds-tabular${
                              geometry.selectedPagesPerCopy === null
                                ? ' up-summary-value-muted'
                                : ''
                            }`}
                          >
                            {geometry.selectedPagesPerCopy !== null
                              ? `${geometry.selectedPagesPerCopy} ${
                                  geometry.selectedPagesPerCopy === 1
                                    ? 'page'
                                    : 'pages'
                                }`
                              : 'Unavailable'}
                          </dd>
                        </div>

                        <div className="up-summary-row">
                          <dt className="up-summary-label">Copies</dt>
                          <dd
                            className={`up-summary-value ds-tabular${
                              !copiesValidation.valid
                                ? ' up-summary-value-error'
                                : ''
                            }`}
                          >
                            {copiesDisplay}
                          </dd>
                        </div>

                        <div className="up-summary-row">
                          <dt className="up-summary-label">Configuration</dt>
                          <dd className="up-summary-value">
                            {colorMode === 'bw' ? 'B&W' : 'Colour'} &middot;{' '}
                            {duplexMode === 'single-sided'
                              ? 'Single-sided'
                              : 'Double-sided'}
                          </dd>
                        </div>

                        <hr className="ds-divider" />

                        <div className="up-summary-row">
                          <dt className="up-summary-label">Applicable rate</dt>
                          <dd
                            className={`up-summary-value ds-tabular${
                              pricingResult.formattedUnitRate === null
                                ? ' up-summary-value-muted'
                                : ''
                            }`}
                          >
                            {pricingResult.formattedUnitRate ?? 'Unavailable'}
                          </dd>
                        </div>

                        <div className="up-summary-row">
                          <dt className="up-summary-label">Billing basis</dt>
                          <dd
                            className={`up-summary-value${
                              pricingResult.billingBasis === null
                                ? ' up-summary-value-muted'
                                : ''
                            }`}
                          >
                            {billingPolicyLabel}
                          </dd>
                        </div>
                      </dl>

                      <div className="rv-pricing-box">
                        <div className="rv-pricing-row">
                          <span className="up-summary-pricing-title">
                            Estimated amount
                          </span>
                          {pricingResult.status === 'calculated' &&
                          pricingResult.formattedTotal ? (
                            <span className="ds-price-total-amount">
                              {pricingResult.formattedTotal}
                            </span>
                          ) : (
                            <span className="ds-badge ds-badge-sm ds-badge-neutral">
                              Pending rates
                            </span>
                          )}
                        </div>

                        {pricingResult.status === 'rates-unconfigured' && (
                          <p className="rv-pricing-message">
                            {PRICING_UNAVAILABLE_MESSAGE}
                          </p>
                        )}

                        {pricingResult.status === 'page-count-unavailable' && (
                          <p className="rv-pricing-message">
                            {pricingResult.unavailableReason}
                          </p>
                        )}

                        {pricingResult.status === 'invalid-configuration' && (
                          <p className="rv-pricing-message up-summary-value-error">
                            {pricingResult.unavailableReason}
                          </p>
                        )}
                      </div>

                      {pricingResult.status === 'rates-unconfigured' && (
                        <div
                          className="ds-alert ds-alert-warning rv-warning-alert"
                          role="note"
                        >
                          <AlertCircleIcon className="ds-icon up-alert-icon-warning" />
                          <p className="ds-alert-description">
                            {PRICING_PAYMENT_BLOCKED_REASON}
                          </p>
                        </div>
                      )}

                      {submitError && (
                        <div
                          className="ds-alert ds-alert-error rv-warning-alert"
                          role="alert"
                        >
                          <AlertCircleIcon className="ds-icon up-alert-icon-error" />
                          <p className="ds-alert-description">{submitError}</p>
                        </div>
                      )}

                      {isSubmitting && uploadPercent !== null && (
                        <div className="ds-progress rv-warning-alert" aria-label="Upload progress">
                          <div
                            className="ds-progress-bar"
                            style={{ width: `${uploadPercent}%` }}
                          />
                        </div>
                      )}

                      <div className="rv-actions">
                        <button
                          type="button"
                          className="ds-btn ds-btn-primary ds-btn-full"
                          disabled={!canContinueToPayment || isSubmitting}
                          onClick={() => void handleDirectSubmit()}
                        >
                          {isSubmitting ? (
                            <>
                              <span
                                className="ds-spinner ds-spinner-sm ds-spinner-inverse"
                                aria-hidden="true"
                              />
                              <span>{uploadStatusLabel}</span>
                            </>
                          ) : (
                            <>
                              <span>Submit Print Order</span>
                              <ArrowRightIcon className="ds-icon ds-icon-xs" />
                            </>
                          )}
                        </button>

                        <button
                          type="button"
                          className="ds-btn ds-btn-secondary ds-btn-full"
                          disabled={isSubmitting}
                          onClick={onBackToEdit}
                        >
                          <ArrowLeftIcon className="ds-icon ds-icon-xs" />
                          <span>Back to Edit</span>
                        </button>
                      </div>

                      <p className="up-privacy-note">
                        No account needed. You&apos;ll receive a personal Tracking
                        ID right after submitting, and your file is automatically
                        removed once printing finishes.
                      </p>
                    </div>
                  </aside>
                </div>
              </div>
            </>
          )}
        </div>
      </main>

      {showPaymentNotice && (
        <div
          className="ds-modal-backdrop"
          role="presentation"
          onClick={(event) => {
            if (event.target === event.currentTarget) {
              setShowPaymentNotice(false);
            }
          }}
        >
          <div
            className="ds-modal ds-modal-sm"
            role="dialog"
            aria-modal="true"
            aria-labelledby="payment-notice-title"
          >
            <div className="ds-modal-header">
              <div>
                <h2 id="payment-notice-title" className="ds-modal-title">
                  {submittedOrder ? 'Order Submitted' : 'Order Notice'}
                </h2>
                <p className="ds-modal-subtitle">
                  {submittedOrder
                    ? 'Your document has been received and is waiting to print.'
                    : 'Current order status.'}
                </p>
              </div>
              <button
                ref={closeModalBtnRef}
                type="button"
                className="ds-btn ds-btn-ghost ds-btn-sm ds-btn-icon"
                aria-label="Close dialog"
                onClick={() => setShowPaymentNotice(false)}
              >
                <CloseIcon className="ds-icon" />
              </button>
            </div>
            <div className="ds-modal-body">
              {submittedOrder ? (
                <>
                  {submittedOrder.tracking_id ? (
                    <div className="up-review-summary">
                      <div className="up-summary-row">
                        <span className="up-summary-label">Your Tracking ID</span>
                        <button
                          type="button"
                          className="ds-btn ds-btn-ghost ds-btn-sm"
                          onClick={() => {
                            if (submittedOrder.tracking_id) {
                              void navigator.clipboard?.writeText(
                                submittedOrder.tracking_id
                              );
                              setCopiedTrackingId(true);
                            }
                          }}
                        >
                          {copiedTrackingId ? 'Copied!' : 'Copy ID'}
                        </button>
                      </div>
                      <p
                        className="ds-mono"
                        style={{
                          margin: '8px 0 4px',
                          fontSize: '15px',
                          fontWeight: 600,
                          wordBreak: 'break-all',
                        }}
                      >
                        {submittedOrder.tracking_id}
                      </p>
                      <p className="ds-body-sm" style={{ margin: 0 }}>
                        Save this Tracking ID to check your print status anytime
                        — no login or account required.
                      </p>
                    </div>
                  ) : (
                    <div className="ds-alert ds-alert-warning" role="note">
                      <AlertCircleIcon className="ds-icon up-alert-icon-warning" />
                      <p className="ds-body-sm ds-alert-description">
                        Your order was received, though a Tracking ID could not be
                        displayed right now. Please check with the printing desk.
                      </p>
                    </div>
                  )}
                  <div className="ds-alert ds-alert-info hp-modal-alert" role="note">
                    <InfoIcon className="ds-icon hp-alert-icon" />
                    <p className="ds-body-sm ds-alert-description">
                      Your order is waiting to be processed. Use your Tracking ID
                      to follow progress and see when it is ready for pickup.
                    </p>
                  </div>
                </>
              ) : (
                <p className="ds-body-sm">No order was submitted.</p>
              )}
            </div>
            <div className="ds-modal-footer">
              {submittedOrder?.tracking_id && (
                <button
                  type="button"
                  className="ds-btn ds-btn-primary ds-btn-sm"
                  onClick={() => {
                    const tid = submittedOrder.tracking_id;
                    setShowPaymentNotice(false);
                    onTrackOrder(tid);
                  }}
                >
                  <span>Track Order</span>
                  <ArrowRightIcon className="ds-icon ds-icon-xs" />
                </button>
              )}
              <button
                type="button"
                className={`ds-btn ${submittedOrder?.tracking_id ? 'ds-btn-secondary' : 'ds-btn-primary'} ds-btn-sm`}
                onClick={() => setShowPaymentNotice(false)}
              >
                {submittedOrder ? 'Close' : 'Understood'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

