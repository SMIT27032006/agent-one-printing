/**
 * CENTRAL PRINTING RATE CONFIGURATION
 * ---------------------------------------------------------------------------
 * Single source of truth for shop printing rates and duplex billing policy.
 *
 * Current values are temporary test rates explicitly chosen by the owner:
 *   - Currency: INR (₹)
 *   - B&W Single-Sided:    ₹2.00 / page
 *   - B&W Double-Sided:    ₹3.00 / physical sheet
 *   - Colour Single-Sided: ₹10.00 / page
 *   - Colour Double-Sided: ₹18.00 / physical sheet
 *   - Duplex billing basis: per-physical-sheet (ceil(pages / 2) × copies)
 *
 * Update ONLY this file to switch to final production shop rates later.
 */

export type DuplexBillingBasis = 'per-printed-side' | 'per-physical-sheet';

export interface InkModeRateConfig {
  /** Rate per printed page for single-sided printing, or null if unconfigured. */
  singleSidedPerPage: number | null;
  /** Rate for double-sided printing according to `doubleSidedBasis`, or null if unconfigured. */
  doubleSidedRate: number | null;
  /** Explicit duplex billing policy. Never assumed when null. */
  doubleSidedBasis: DuplexBillingBasis | null;
}

export interface PricingConfig {
  /** ISO 4217 currency code (e.g. 'INR'), or null until configured. */
  currencyCode: string | null;
  /** Currency symbol (e.g. '₹'), or null until configured. */
  currencySymbol: string | null;
  /** Flag indicating whether rates are temporary test rates rather than final shop rates. */
  isTestRates: boolean;
  rates: {
    bw: InkModeRateConfig;
    colour: InkModeRateConfig;
  };
}

export const PRICING_UNAVAILABLE_MESSAGE =
  'Printing rates will be confirmed before payment.';

export const PRICING_PAYMENT_BLOCKED_REASON =
  'Payment cannot proceed until shop printing rates are configured.';

export const PRICING_CONFIG: PricingConfig = {
  currencyCode: 'INR',
  currencySymbol: '₹',
  isTestRates: true,
  rates: {
    bw: {
      singleSidedPerPage: 2,
      doubleSidedRate: 3,
      doubleSidedBasis: 'per-physical-sheet',
    },
    colour: {
      singleSidedPerPage: 10,
      doubleSidedRate: 18,
      doubleSidedBasis: 'per-physical-sheet',
    },
  },
};
