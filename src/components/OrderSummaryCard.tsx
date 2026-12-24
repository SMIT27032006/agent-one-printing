import type { PrintColorMode, PrintDuplexMode } from '../design-system';
import type { ParsedDocument } from '../utils/documentUtils';
import type {
  CopiesValidationResult,
  PageRangeValidationResult,
} from '../utils/printValidation';
import type { PricingCalculationResult } from '../utils/pricingCalculator';
import { PRICING_UNAVAILABLE_MESSAGE } from '../config/pricingConfig';
import type { PageRangeMode } from './PrintConfigPanel';
import { ArrowRightIcon } from './Icons';

interface OrderSummaryCardProps {
  document: ParsedDocument | null;
  isReadingPdf: boolean;
  colorMode: PrintColorMode;
  duplexMode: PrintDuplexMode;
  copiesValidation: CopiesValidationResult;
  pageRangeMode: PageRangeMode;
  pageRangeValidation: PageRangeValidationResult;
  pricingResult: PricingCalculationResult;
  canProceed: boolean;
  blockerMessage: string | null;
  onProceed: () => void;
}

export function OrderSummaryCard({
  document: selectedDoc,
  isReadingPdf,
  colorMode,
  duplexMode,
  copiesValidation,
  pageRangeMode,
  pageRangeValidation,
  pricingResult,
  canProceed,
  blockerMessage,
  onProceed,
}: OrderSummaryCardProps) {
  const totalPagesLabel = isReadingPdf
    ? 'Checking…'
    : !selectedDoc
      ? '—'
      : selectedDoc.pageCount !== null
        ? `${selectedDoc.pageCount} ${selectedDoc.pageCount === 1 ? 'page' : 'pages'}`
        : selectedDoc.isEncrypted
          ? 'Unavailable (encrypted)'
          : 'Calculated before printing';

  const pageRangeDisplay = (() => {
    if (pageRangeMode === 'all') {
      if (selectedDoc && selectedDoc.pageCount !== null) {
        return `All pages (${selectedDoc.pageCount})`;
      }
      return 'All pages';
    }
    if (!pageRangeValidation.valid) {
      return 'Invalid range';
    }
    if (pageRangeValidation.selectedCount !== null) {
      return `${pageRangeValidation.normalized} (${pageRangeValidation.selectedCount} ${
        pageRangeValidation.selectedCount === 1 ? 'page' : 'pages'
      })`;
    }
    return pageRangeValidation.normalized;
  })();

  const copiesDisplay =
    copiesValidation.valid && copiesValidation.value !== null
      ? `${copiesValidation.value} ${copiesValidation.value === 1 ? 'copy' : 'copies'}`
      : 'Invalid quantity';

  return (
    <aside className="ds-card" aria-labelledby="summary-card-title">
      <div className="ds-card-header">
        <div>
          <h2 id="summary-card-title" className="ds-card-title">
            Order Summary
          </h2>
          <p className="ds-card-description">
            Updates live as you adjust your print options.
          </p>
        </div>
      </div>

      <div className="ds-card-body">
        <dl className="up-summary-list" aria-live="polite">
          <div className="up-summary-row">
            <dt className="up-summary-label">Document</dt>
            <dd
              className={`up-summary-value${!selectedDoc ? ' up-summary-value-muted' : ''}`}
              title={selectedDoc?.name}
            >
              {selectedDoc ? selectedDoc.name : 'No document selected'}
            </dd>
          </div>

          {selectedDoc && (
            <div className="up-summary-row">
              <dt className="up-summary-label">Format</dt>
              <dd className="up-summary-value">{selectedDoc.formatLabel}</dd>
            </div>
          )}

          <div className="up-summary-row">
            <dt className="up-summary-label">Page count</dt>
            <dd
              className={`up-summary-value ds-tabular${
                !selectedDoc || selectedDoc.pageCount === null
                  ? ' up-summary-value-muted'
                  : ''
              }`}
            >
              {totalPagesLabel}
            </dd>
          </div>

          <hr className="ds-divider" />

          <div className="up-summary-row">
            <dt className="up-summary-label">Ink mode</dt>
            <dd className="up-summary-value up-summary-value-inline">
              {colorMode === 'bw' ? (
                <>
                  <span className="ds-print-swatch-bw" aria-hidden="true" />
                  <span>Black &amp; White</span>
                </>
              ) : (
                <>
                  <span className="ds-print-swatch-colour" aria-hidden="true">
                    <span className="ds-print-swatch-c" />
                    <span className="ds-print-swatch-m" />
                    <span className="ds-print-swatch-y" />
                  </span>
                  <span>Colour</span>
                </>
              )}
            </dd>
          </div>

          <div className="up-summary-row">
            <dt className="up-summary-label">Print layout</dt>
            <dd className="up-summary-value">
              {duplexMode === 'single-sided' ? 'Single-sided' : 'Double-sided'}
            </dd>
          </div>

          <div className="up-summary-row">
            <dt className="up-summary-label">Copies</dt>
            <dd
              className={`up-summary-value ds-tabular${
                !copiesValidation.valid ? ' up-summary-value-error' : ''
              }`}
            >
              {copiesDisplay}
            </dd>
          </div>

          <div className="up-summary-row">
            <dt className="up-summary-label">Page range</dt>
            <dd
              className={`up-summary-value up-summary-value-wrap ds-tabular${
                pageRangeMode === 'custom' && !pageRangeValidation.valid
                  ? ' up-summary-value-error'
                  : ''
              }`}
            >
              {pageRangeDisplay}
            </dd>
          </div>
        </dl>

        <div className="up-summary-pricing">
          <p className="up-summary-pricing-title">Pricing</p>
          {pricingResult.status === 'calculated' && pricingResult.formattedTotal ? (
            <p className="up-summary-pricing-note ds-tabular">
              Estimated: {pricingResult.formattedTotal}
            </p>
          ) : selectedDoc?.requiresConversion && selectedDoc.pageCount === null ? (
            <p className="up-summary-pricing-note">
              Confirmed after document preparation.
            </p>
          ) : (
            <p className="up-summary-pricing-note">
              {PRICING_UNAVAILABLE_MESSAGE}
            </p>
          )}
        </div>

        <div className="up-summary-cta">
          <button
            type="button"
            className="ds-btn ds-btn-primary ds-btn-full"
            disabled={!canProceed}
            onClick={onProceed}
          >
            <span>Continue to Review</span>
            <ArrowRightIcon className="ds-icon ds-icon-xs" />
          </button>

          {blockerMessage && (
            <p className="up-summary-blocker" role="status">
              {blockerMessage}
            </p>
          )}
        </div>

        <p className="up-privacy-note">
          Your uploaded file is automatically removed after your print job is completed.
          No login or account required.
        </p>
      </div>
    </aside>
  );
}
