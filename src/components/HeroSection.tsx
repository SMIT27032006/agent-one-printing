import { ArrowRightIcon } from './Icons';
import type { NoticeKind } from './FeatureNoticeModal';

interface HeroSectionProps {
  onOpenNotice: (notice: Exclude<NoticeKind, null>) => void;
}

export function HeroSection({ onOpenNotice }: HeroSectionProps) {
  return (
    <section id="home" className="hp-hero" aria-labelledby="hero-heading">
      <div className="ds-container hp-hero-grid">
        <div>
          <span className="hp-hero-eyebrow">Campus Automated Printing Service</span>

          <h1 id="hero-heading" className="hp-hero-title">
            Your Documents. Printed. Ready.
          </h1>

          <p className="hp-hero-copy">
            Upload your PDF, image, Word, PowerPoint, Excel, or TXT file from
            your phone or laptop, choose your print preferences, submit in
            seconds, and collect your pages from the college printing desk. No
            account needed.
          </p>

          <div className="hp-hero-actions">
            <button
              type="button"
              className="ds-btn ds-btn-primary ds-btn-lg"
              onClick={() => onOpenNotice('start-printing')}
            >
              <span>Start Printing</span>
              <ArrowRightIcon />
            </button>
            <a href="#how-it-works" className="ds-btn ds-btn-secondary ds-btn-lg">
              How It Works
            </a>
          </div>

          <div className="hp-hero-meta" aria-label="Supported capabilities">
            <span className="hp-hero-meta-item">
              <span className="ds-print-swatch-bw" aria-hidden="true" />
              Black &amp; White
            </span>
            <span className="hp-hero-meta-dot" aria-hidden="true" />
            <span className="hp-hero-meta-item">
              <span className="ds-print-swatch-colour" aria-hidden="true">
                <span className="ds-print-swatch-c" />
                <span className="ds-print-swatch-m" />
                <span className="ds-print-swatch-y" />
              </span>
              Colour
            </span>
            <span className="hp-hero-meta-dot" aria-hidden="true" />
            <span className="hp-hero-meta-item">Single &amp; Double-Sided</span>
            <span className="hp-hero-meta-dot" aria-hidden="true" />
            <span className="hp-hero-meta-item">Transparent Pricing</span>
          </div>
        </div>

        {/* Tasteful editorial print-layout schematic (no fake order or printer data) */}
        <div
          className="hp-visual-frame"
          aria-label="Illustration of layered A4 document print sheets and print specification options"
        >
          <div className="hp-visual-header">
            <span className="hp-visual-caption">Print Layout Preview</span>
            <span className="hp-visual-caption">210 &times; 297 mm</span>
          </div>

          <div className="hp-sheet-stage" aria-hidden="true">
            <div className="hp-sheet-back" />
            <div className="hp-sheet-mid" />
            <div className="hp-sheet-front">
              <div className="hp-sheet-mark-row">
                <span className="hp-sheet-a4">A4 SHEET</span>
                <span className="ds-print-swatch-colour">
                  <span className="ds-print-swatch-c" />
                  <span className="ds-print-swatch-m" />
                  <span className="ds-print-swatch-y" />
                  <span className="ds-print-swatch-k" />
                </span>
              </div>

              <div className="hp-sheet-lines">
                <div className="hp-line hp-line-title" />
                <div className="hp-line" />
                <div className="hp-line hp-line-sm" />
                <div className="hp-line-accent">
                  <span className="hp-line-bar" />
                  <span className="hp-line-bar hp-line-bar-strong" />
                  <span className="hp-line-bar hp-line-bar-mid" />
                  <span className="hp-line-bar" />
                </div>
                <div className="hp-line" />
                <div className="hp-line hp-line-sm" />
                <div className="hp-line hp-line-xs" />
              </div>

              <div className="hp-sheet-footer">
                <span className="hp-visual-caption">Duplex Ready</span>
                <span className="hp-visual-caption">01 / 04</span>
              </div>
            </div>
          </div>

          <div className="hp-spec-strip">
            <div className="hp-spec-cell">
              <span className="hp-spec-label">Ink Mode</span>
              <span className="hp-spec-value">
                <span className="ds-print-swatch-bw" aria-hidden="true" />
                B&amp;W / Colour
              </span>
            </div>
            <div className="hp-spec-cell">
              <span className="hp-spec-label">Sides</span>
              <span className="hp-spec-value">Simplex / Duplex</span>
            </div>
            <div className="hp-spec-cell">
              <span className="hp-spec-label">Quantity</span>
              <span className="hp-spec-value">1+ Copies</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

