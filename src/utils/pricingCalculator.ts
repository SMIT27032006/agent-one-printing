import type { PrintColorMode, PrintDuplexMode } from '../design-system';
import {
  PRICING_CONFIG,
  PRICING_UNAVAILABLE_MESSAGE,
  type DuplexBillingBasis,
  type PricingConfig,
} from '../config/pricingConfig.ts';

export type PricingStatus =
  | 'calculated'
  | 'rates-unconfigured'
  | 'page-count-unavailable'
  | 'invalid-configuration';

export interface PrintGeometry {
  /** Selected logical PDF pages per single copy, or null if unknown. */
  selectedPagesPerCopy: number | null;
  /** Total printed sides across all copies (1 PDF page = 1 printed side). */
  totalPrintedSides: number | null;
  /** Physical sheets required per single copy. */
  sheetsPerCopy: number | null;
  /** Total physical sheets required across all copies. */
  totalPhysicalSheets: number | null;
}

export interface PricingCalculationInput {
  colorMode: PrintColorMode;
  duplexMode: PrintDuplexMode;
  /** Number of selected logical pages per copy, or null if unknown (e.g., encrypted PDF with "All pages"). */
  selectedPagesPerCopy: number | null;
  /** Validated copy quantity, or null if currently invalid. */
  copies: number | null;
  /** Whether the current print configuration has passed validation. */
  isConfigurationValid: boolean;
}

export interface PricingCalculationResult {
  status: PricingStatus;
  geometry: PrintGeometry;
  /** Configured rate matching the selected ink mode and layout, or null if unconfigured. */
  unitRate: number | null;
  /** Explicit billing basis for the selected layout, or null if unconfigured. */
  billingBasis: DuplexBillingBasis | null;
  /** Number of billable units matching `billingBasis`, or null if unavailable. */
  billableUnits: number | null;
  /** Final estimated total rounded to 2 decimals, or null when not calculable. */
  estimatedTotal: number | null;
  /** Formatted rate label (e.g. "₹2.00 / side"), or null when unavailable. */
  formattedUnitRate: string | null;
  /** Formatted total label, or null when not calculable. */
  formattedTotal: string | null;
  /** Human-readable explanation when total is unavailable. */
  unavailableReason: string | null;
}

export function calculatePrintGeometry(
  selectedPagesPerCopy: number | null,
  duplexMode: PrintDuplexMode,
  copies: number | null
): PrintGeometry {
  if (
    selectedPagesPerCopy === null ||
    selectedPagesPerCopy < 1 ||
    !Number.isInteger(selectedPagesPerCopy)
  ) {
    return {
      selectedPagesPerCopy: null,
      totalPrintedSides: null,
      sheetsPerCopy: null,
      totalPhysicalSheets: null,
    };
  }

  const sheetsPerCopy =
    duplexMode === 'double-sided'
      ? Math.ceil(selectedPagesPerCopy / 2)
      : selectedPagesPerCopy;

  if (copies === null || copies < 1 || !Number.isInteger(copies)) {
    return {
      selectedPagesPerCopy,
      totalPrintedSides: null,
      sheetsPerCopy,
      totalPhysicalSheets: null,
    };
  }

  return {
    selectedPagesPerCopy,
    totalPrintedSides: selectedPagesPerCopy * copies,
    sheetsPerCopy,
    totalPhysicalSheets: sheetsPerCopy * copies,
  };
}

export function formatCurrencyValue(
  amount: number,
  config: PricingConfig
): string | null {
  if (!config.currencyCode && !config.currencySymbol) {
    return null;
  }

  if (config.currencyCode) {
    try {
      return new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency: config.currencyCode,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }).format(amount);
    } catch {
      // Fall back to explicit configured symbol if locale currency code is custom.
    }
  }

  return config.currencySymbol
    ? `${config.currencySymbol}${amount.toFixed(2)}`
    : null;
}

function isValidConfiguredRate(rate: number | null): rate is number {
  return typeof rate === 'number' && Number.isFinite(rate) && rate >= 0;
}

/**
 * Pure, reusable pricing calculation engine.
 * Never invents rates, currency symbols, or duplex billing policies.
 */
export function calculatePrintPricing(
  input: PricingCalculationInput,
  config: PricingConfig = PRICING_CONFIG
): PricingCalculationResult {
  const geometry = calculatePrintGeometry(
    input.selectedPagesPerCopy,
    input.duplexMode,
    input.copies
  );

  const modeRates = config.rates[input.colorMode];
  const isDoubleSided = input.duplexMode === 'double-sided';

  const rawRate = isDoubleSided
    ? modeRates.doubleSidedRate
    : modeRates.singleSidedPerPage;

  const billingBasis: DuplexBillingBasis | null = isDoubleSided
    ? modeRates.doubleSidedBasis
    : 'per-printed-side';

  const hasCurrency = Boolean(config.currencyCode || config.currencySymbol);
  const hasValidRate = isValidConfiguredRate(rawRate) && billingBasis !== null && hasCurrency;

  const basisSuffix =
    billingBasis === 'per-physical-sheet'
      ? 'sheet'
      : billingBasis === 'per-printed-side'
        ? 'page'
        : null;

  const formattedUnitRate =
    hasValidRate && basisSuffix !== null
      ? `${formatCurrencyValue(rawRate, config)} / ${basisSuffix}`
      : null;

  if (!input.isConfigurationValid || input.copies === null) {
    return {
      status: 'invalid-configuration',
      geometry,
      unitRate: hasValidRate ? rawRate : null,
      billingBasis: hasValidRate ? billingBasis : null,
      billableUnits: null,
      estimatedTotal: null,
      formattedUnitRate,
      formattedTotal: null,
      unavailableReason: 'Resolve configuration validation errors before pricing can be calculated.',
    };
  }

  if (!hasValidRate || billingBasis === null) {
    return {
      status: 'rates-unconfigured',
      geometry,
      unitRate: null,
      billingBasis: null,
      billableUnits: null,
      estimatedTotal: null,
      formattedUnitRate: null,
      formattedTotal: null,
      unavailableReason: PRICING_UNAVAILABLE_MESSAGE,
    };
  }

  const billableUnits =
    billingBasis === 'per-physical-sheet'
      ? geometry.totalPhysicalSheets
      : geometry.totalPrintedSides;

  if (billableUnits === null) {
    return {
      status: 'page-count-unavailable',
      geometry,
      unitRate: rawRate,
      billingBasis,
      billableUnits: null,
      estimatedTotal: null,
      formattedUnitRate,
      formattedTotal: null,
      unavailableReason:
        'Exact page count is confirmed after preparing this document for printing, so the total will be finalized automatically.',
    };
  }

  const estimatedTotal = Math.round(rawRate * billableUnits * 100) / 100;

  return {
    status: 'calculated',
    geometry,
    unitRate: rawRate,
    billingBasis,
    billableUnits,
    estimatedTotal,
    formattedUnitRate,
    formattedTotal: formatCurrencyValue(estimatedTotal, config),
    unavailableReason: null,
  };
}
