import type { PrintColorMode, PrintDuplexMode } from '../design-system';
import {
  MAX_COPIES,
  MIN_COPIES,
  type CopiesValidationResult,
  type PageRangeValidationResult,
} from '../utils/printValidation';
import { MinusIcon, PlusIcon } from './Icons';

export type PageRangeMode = 'all' | 'custom';

interface PrintConfigPanelProps {
  colorMode: PrintColorMode;
  duplexMode: PrintDuplexMode;
  copiesRaw: string;
  copiesValidation: CopiesValidationResult;
  pageRangeMode: PageRangeMode;
  customRangeRaw: string;
  pageRangeValidation: PageRangeValidationResult;
  totalPages: number | null;
  onColorModeChange: (mode: PrintColorMode) => void;
  onDuplexModeChange: (mode: PrintDuplexMode) => void;
  onCopiesChange: (raw: string) => void;
  onStepCopies: (delta: number) => void;
  onPageRangeModeChange: (mode: PageRangeMode) => void;
  onCustomRangeChange: (raw: string) => void;
}

export function PrintConfigPanel({
  colorMode,
  duplexMode,
  copiesRaw,
  copiesValidation,
  pageRangeMode,
  customRangeRaw,
  pageRangeValidation,
  totalPages,
  onColorModeChange,
  onDuplexModeChange,
  onCopiesChange,
  onStepCopies,
  onPageRangeModeChange,
  onCustomRangeChange,
}: PrintConfigPanelProps) {
  const canDecrement = copiesValidation.valid
    ? (copiesValidation.value ?? MIN_COPIES) > MIN_COPIES
    : false;
  const canIncrement = copiesValidation.valid
    ? (copiesValidation.value ?? MIN_COPIES) < MAX_COPIES
    : true;

  return (
    <section className="ds-card" aria-labelledby="config-card-title">
      <div className="ds-card-header">
        <div>
          <h2 id="config-card-title" className="ds-card-title">
            2. Print Configuration
          </h2>
          <p className="ds-card-description">
            Choose ink mode, layout, copy quantity, and pages to print.
          </p>
        </div>
      </div>

      <div className="ds-card-body up-config-sections">
        {/* Ink Mode */}
        <div className="up-control-group">
          <div className="up-control-label-row">
            <span id="ink-mode-label" className="ds-label">
              Ink mode
            </span>
          </div>
          <div
            className="ds-option-grid"
            role="radiogroup"
            aria-labelledby="ink-mode-label"
          >
            <button
              type="button"
              role="radio"
              aria-checked={colorMode === 'bw'}
              className="ds-option-card"
              onClick={() => onColorModeChange('bw')}
            >
              <span className="ds-option-card-title">
                <span className="ds-print-swatch-bw" aria-hidden="true" />
                <span>Black &amp; White</span>
              </span>
              <span className="ds-option-card-meta">
                Standard monochrome output
              </span>
            </button>

            <button
              type="button"
              role="radio"
              aria-checked={colorMode === 'colour'}
              className="ds-option-card"
              onClick={() => onColorModeChange('colour')}
            >
              <span className="ds-option-card-title">
                <span className="ds-print-swatch-colour" aria-hidden="true">
                  <span className="ds-print-swatch-c" />
                  <span className="ds-print-swatch-m" />
                  <span className="ds-print-swatch-y" />
                </span>
                <span>Colour</span>
              </span>
              <span className="ds-option-card-meta">
                Full-colour charts &amp; graphics
              </span>
            </button>
          </div>
        </div>

        {/* Print Layout */}
        <div className="up-control-group">
          <div className="up-control-label-row">
            <span id="print-layout-label" className="ds-label">
              Print layout
            </span>
          </div>
          <div
            className="ds-option-grid"
            role="radiogroup"
            aria-labelledby="print-layout-label"
          >
            <button
              type="button"
              role="radio"
              aria-checked={duplexMode === 'single-sided'}
              className="ds-option-card"
              onClick={() => onDuplexModeChange('single-sided')}
            >
              <span className="ds-option-card-title">Single-sided</span>
              <span className="ds-option-card-meta">
                One page per sheet
              </span>
            </button>

            <button
              type="button"
              role="radio"
              aria-checked={duplexMode === 'double-sided'}
              className="ds-option-card"
              onClick={() => onDuplexModeChange('double-sided')}
            >
              <span className="ds-option-card-title">Double-sided</span>
              <span className="ds-option-card-meta">
                Front and back of each sheet
              </span>
            </button>
          </div>
        </div>

        <hr className="ds-divider" />

        {/* Copies & Page Range */}
        <div className="up-config-split">
          <div className="ds-field">
            <label htmlFor="copies-input" className="ds-field-label">
              Number of copies
            </label>
            <div className="up-copies-row">
              <div
                className={`ds-stepper${!copiesValidation.valid ? ' up-stepper-invalid' : ''}`}
              >
                <button
                  type="button"
                  className="ds-stepper-btn"
                  aria-label="Decrease copies"
                  disabled={!canDecrement}
                  onClick={() => onStepCopies(-1)}
                >
                  <MinusIcon />
                </button>
                <input
                  id="copies-input"
                  type="text"
                  inputMode="numeric"
                  pattern="[0-9]*"
                  className="ds-stepper-value"
                  value={copiesRaw}
                  aria-invalid={!copiesValidation.valid}
                  aria-describedby={
                    !copiesValidation.valid ? 'copies-error' : 'copies-hint'
                  }
                  onChange={(event) => onCopiesChange(event.target.value)}
                />
                <button
                  type="button"
                  className="ds-stepper-btn"
                  aria-label="Increase copies"
                  disabled={!canIncrement}
                  onClick={() => onStepCopies(1)}
                >
                  <PlusIcon />
                </button>
              </div>
            </div>
            {!copiesValidation.valid ? (
              <p id="copies-error" className="ds-field-error" role="alert">
                {copiesValidation.error}
              </p>
            ) : (
              <p id="copies-hint" className="ds-field-hint">
                Minimum {MIN_COPIES}, maximum {MAX_COPIES} copies.
              </p>
            )}
          </div>

          <div className="ds-field">
            <span id="page-range-group-label" className="ds-field-label">
              Page range
            </span>
            <div
              className="up-range-options"
              role="radiogroup"
              aria-labelledby="page-range-group-label"
            >
              <label className="ds-check">
                <input
                  type="radio"
                  name="page-range-mode"
                  value="all"
                  checked={pageRangeMode === 'all'}
                  onChange={() => onPageRangeModeChange('all')}
                />
                <span>
                  All pages
                  {totalPages !== null && (
                    <span className="ds-text-muted ds-tabular">
                      {' '}
                      (1&ndash;{totalPages})
                    </span>
                  )}
                </span>
              </label>

              <label className="ds-check">
                <input
                  type="radio"
                  name="page-range-mode"
                  value="custom"
                  checked={pageRangeMode === 'custom'}
                  onChange={() => onPageRangeModeChange('custom')}
                />
                <span>Custom page range</span>
              </label>

              {pageRangeMode === 'custom' && (
                <div className="up-range-input-wrap ds-field">
                  <label htmlFor="custom-range-input" className="ds-sr-only">
                    Custom page range
                  </label>
                  <input
                    id="custom-range-input"
                    type="text"
                    className={`ds-input ds-input-sm ds-page-range-input${
                      !pageRangeValidation.valid ? ' ds-input-invalid' : ''
                    }`}
                    placeholder={
                      totalPages !== null
                        ? `e.g. 1-${Math.min(3, totalPages)}${totalPages > 4 ? `, ${totalPages}` : ''}`
                        : 'e.g. 1-3, 5'
                    }
                    value={customRangeRaw}
                    aria-invalid={!pageRangeValidation.valid}
                    aria-describedby={
                      !pageRangeValidation.valid
                        ? 'custom-range-error'
                        : 'custom-range-hint'
                    }
                    onChange={(event) => onCustomRangeChange(event.target.value)}
                  />
                  {!pageRangeValidation.valid ? (
                    <p
                      id="custom-range-error"
                      className="ds-field-error"
                      role="alert"
                    >
                      {pageRangeValidation.error}
                    </p>
                  ) : (
                    <p id="custom-range-hint" className="ds-field-hint ds-tabular">
                      {pageRangeValidation.selectedCount !== null
                        ? `${pageRangeValidation.selectedCount} ${
                            pageRangeValidation.selectedCount === 1 ? 'page' : 'pages'
                          } selected (${pageRangeValidation.normalized})`
                        : 'Use commas and hyphens, e.g. 1-3, 5.'}
                    </p>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

