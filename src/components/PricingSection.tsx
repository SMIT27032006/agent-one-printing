import { PRICING_CONFIG } from '../config/pricingConfig';
import { formatCurrencyValue } from '../utils/pricingCalculator';
import { ArrowRightIcon, InfoIcon } from './Icons';
import type { NoticeKind } from './FeatureNoticeModal';

interface PricingSectionProps {
  onOpenNotice: (notice: Exclude<NoticeKind, null>) => void;
}

function formatRateLabel(
  amount: number | null,
  basis: 'per-printed-side' | 'per-physical-sheet' | null
): string {
  if (amount === null || basis === null) return 'Rate TBD';
  const formatted = formatCurrencyValue(amount, PRICING_CONFIG);
  if (!formatted) return 'Rate TBD';
  return `${formatted} / ${basis === 'per-physical-sheet' ? 'sheet' : 'page'}`;
}

function Swatch({ kind }: { kind: 'bw' | 'colour' | 'none' }) {
  if (kind === 'bw') {
    return <span className="ds-print-swatch-bw" aria-hidden="true" />;
  }
  if (kind === 'colour') {
    return (
      <span className="ds-print-swatch-colour" aria-hidden="true">
        <span className="ds-print-swatch-c" />
        <span className="ds-print-swatch-m" />
        <span className="ds-print-swatch-y" />
      </span>
    );
  }
  return null;
}

export function PricingSection({ onOpenNotice }: PricingSectionProps) {
  const bw = PRICING_CONFIG.rates.bw;
  const colour = PRICING_CONFIG.rates.colour;
  const hasRates =
    bw.singleSidedPerPage !== null ||
    bw.doubleSidedRate !== null ||
    colour.singleSidedPerPage !== null ||
    colour.doubleSidedRate !== null;

  const badgeLabel = !hasRates
    ? 'Placeholder'
    : PRICING_CONFIG.isTestRates
      ? 'Test Rate'
      : 'Active';
  const badgeClass = !hasRates
    ? 'ds-badge ds-badge-sm ds-badge-neutral'
    : PRICING_CONFIG.isTestRates
      ? 'ds-badge ds-badge-sm ds-badge-warning'
      : 'ds-badge ds-badge-sm ds-badge-success';

  const pricingRows = [
    {
      id: 'bw',
      name: 'Black & White',
      format: 'A4 Standard',
      singleSided: formatRateLabel(bw.singleSidedPerPage, 'per-printed-side'),
      doubleSided: formatRateLabel(bw.doubleSidedRate, bw.doubleSidedBasis),
      swatch: 'bw' as const,
      configured: bw.singleSidedPerPage !== null && bw.doubleSidedRate !== null,
    },
    {
      id: 'colour',
      name: 'Colour',
      format: 'A4 Standard',
      singleSided: formatRateLabel(colour.singleSidedPerPage, 'per-printed-side'),
      doubleSided: formatRateLabel(colour.doubleSidedRate, colour.doubleSidedBasis),
      swatch: 'colour' as const,
      configured: colour.singleSidedPerPage !== null && colour.doubleSidedRate !== null,
    },
    {
      id: 'copies',
      name: 'Multiple Copies',
      format: 'Per Copy Multiplier',
      singleSided: 'Calculated per order',
      doubleSided: 'Calculated per order',
      swatch: 'none' as const,
      configured: hasRates,
    },
  ];

  return (
    <section
      id="pricing"
      className="hp-section hp-section-canvas"
      aria-labelledby="pricing-heading"
    >
      <div className="ds-container">
        <div className="hp-section-header">
          <p className="ds-overline">Pricing Preview</p>
          <h2 id="pricing-heading" className="hp-section-title">
            Clear, standardised printing rates
          </h2>
          <p className="hp-section-subtitle">
            Rates are structured by ink mode, sheet layout, and copy count so
            every order total is known before payment.
          </p>
        </div>

        <div className="ds-alert ds-alert-info hp-pricing-notice" role="note">
          <InfoIcon className="ds-icon hp-alert-icon" />
          <div>
            <p className="ds-alert-title">
              {!hasRates
                ? 'Pricing to be announced'
                : PRICING_CONFIG.isTestRates
                  ? 'Sample campus rates shown'
                  : 'Standard campus printing rates'}
            </p>
            <p className="ds-alert-description">
              {!hasRates
                ? 'Final per-page and per-sheet rates will appear here once published by the printing desk.'
                : PRICING_CONFIG.isTestRates
                  ? 'Estimated rates shown below are for demonstration purposes. Double-sided prints are counted per physical sheet.'
                  : 'Double-sided printing is calculated according to the campus printing desk rate schedule.'}
            </p>
          </div>
        </div>

        {/* Desktop & tablet corporate table */}
        <div className="ds-table-wrapper hp-pricing-desktop">
          <table className="ds-table">
            <thead>
              <tr>
                <th scope="col">Print Option</th>
                <th scope="col">Format</th>
                <th scope="col" className="ds-table-num">
                  Single-Sided
                </th>
                <th scope="col" className="ds-table-num">
                  Double-Sided
                </th>
                <th scope="col" className="ds-table-actions">
                  Status
                </th>
              </tr>
            </thead>
            <tbody>
              {pricingRows.map((row) => (
                <tr key={row.id}>
                  <td>
                    <span className="hp-pricing-option-cell">
                      <Swatch kind={row.swatch} />
                      <span>{row.name}</span>
                    </span>
                  </td>
                  <td className="ds-text-secondary">{row.format}</td>
                  <td className="ds-table-num">
                    <span
                      className={
                        row.configured && row.id !== 'copies'
                          ? 'ds-tabular'
                          : 'hp-pricing-rate-placeholder'
                      }
                    >
                      {row.singleSided}
                    </span>
                  </td>
                  <td className="ds-table-num">
                    <span
                      className={
                        row.configured && row.id !== 'copies'
                          ? 'ds-tabular'
                          : 'hp-pricing-rate-placeholder'
                      }
                    >
                      {row.doubleSided}
                    </span>
                  </td>
                  <td className="ds-table-actions">
                    <span className={badgeClass}>{badgeLabel}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {/* Mobile stacked pricing cards */}
        <div className="hp-pricing-mobile-list" aria-label="Printing pricing schedule">
          {pricingRows.map((row) => (
            <div key={row.id} className="hp-pricing-mobile-card">
              <div className="hp-pricing-mobile-head">
                <span className="hp-pricing-option-cell">
                  <Swatch kind={row.swatch} />
                  <span>{row.name}</span>
                </span>
                <span className={badgeClass}>{badgeLabel}</span>
              </div>
              <div className="hp-pricing-mobile-rows">
                <div className="hp-pricing-mobile-row">
                  <span className="ds-text-muted">Format</span>
                  <span className="ds-text-secondary">{row.format}</span>
                </div>
                <div className="hp-pricing-mobile-row">
                  <span className="ds-text-muted">Single-Sided</span>
                  <span
                    className={
                      row.configured && row.id !== 'copies'
                        ? 'ds-tabular'
                        : 'hp-pricing-rate-placeholder'
                    }
                  >
                    {row.singleSided}
                  </span>
                </div>
                <div className="hp-pricing-mobile-row">
                  <span className="ds-text-muted">Double-Sided</span>
                  <span
                    className={
                      row.configured && row.id !== 'copies'
                        ? 'ds-tabular'
                        : 'hp-pricing-rate-placeholder'
                    }
                  >
                    {row.doubleSided}
                  </span>
                </div>
              </div>
            </div>
          ))}
        </div>

        <div className="hp-pricing-footnote">
          <p className="hp-pricing-formula">
            Order calculation:{' '}
            <span className="ds-mono">
              Single-sided: pages &times; copies &times; rate &middot; Double-sided: ceil(pages / 2) &times; copies &times; rate
            </span>
          </p>
          <button
            type="button"
            className="ds-btn ds-btn-secondary ds-btn-sm"
            onClick={() => onOpenNotice('start-printing')}
          >
            <span>Start Printing</span>
            <ArrowRightIcon className="ds-icon ds-icon-xs" />
          </button>
        </div>
      </div>
    </section>
  );
}
