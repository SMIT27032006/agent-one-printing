import {
  ActivityTrackIcon,
  CalculatorIcon,
  DuplexIcon,
  LayersIcon,
  PaletteDotsIcon,
} from './Icons';

const LIFECYCLE_STAGES = [
  { label: 'Submitted', className: 'ds-badge ds-badge-sm ds-job-uploaded' },
  { label: 'Waiting', className: 'ds-badge ds-badge-sm ds-job-queued' },
  { label: 'Processing', className: 'ds-badge ds-badge-sm ds-job-paid' },
  { label: 'Printing', className: 'ds-badge ds-badge-sm ds-job-printing' },
  { label: 'Completed', className: 'ds-badge ds-badge-sm ds-job-completed' },
] as const;

export function FeaturesSection() {
  return (
    <section
      id="features"
      className="hp-section hp-section-surface"
      aria-labelledby="features-heading"
    >
      <div className="ds-container">
        <div className="hp-section-header">
          <p className="ds-overline">Features</p>
          <h2 id="features-heading" className="hp-section-title">
            Everything needed for everyday academic and office printing
          </h2>
          <p className="hp-section-subtitle">
            Clear configuration options, upfront cost calculation, and
            structured order visibility without unnecessary complexity.
          </p>
        </div>

        <div className="hp-features-top">
          <article className="hp-feature-card">
            <div className="hp-feature-header">
              <span className="hp-icon-box" aria-hidden="true">
                <PaletteDotsIcon />
              </span>
              <h3 className="hp-feature-title">
                Black &amp; White and Colour printing
              </h3>
            </div>
            <p className="hp-feature-copy">
              Switch effortlessly between crisp monochrome output for notes and
              assignments or full-colour printing for diagrams, charts, and
              presentations.
            </p>
            <div className="hp-feature-detail" aria-hidden="true">
              <span className="hp-mode-chip">
                <span className="ds-print-swatch-bw" />
                Black &amp; White
              </span>
              <span className="hp-mode-chip">
                <span className="ds-print-swatch-colour">
                  <span className="ds-print-swatch-c" />
                  <span className="ds-print-swatch-m" />
                  <span className="ds-print-swatch-y" />
                </span>
                Colour
              </span>
            </div>
          </article>

          <article className="hp-feature-card">
            <div className="hp-feature-header">
              <span className="hp-icon-box" aria-hidden="true">
                <ActivityTrackIcon />
              </span>
              <h3 className="hp-feature-title">Live order tracking</h3>
            </div>
            <p className="hp-feature-copy">
              Every print job follows clear, standardised lifecycle states so
              you know exactly where your order stands before walking to the
              counter.
            </p>
            <div className="hp-feature-detail">
              <div
                className="hp-lifecycle-row"
                aria-label="Order progress stages: Submitted, Waiting, Processing, Printing, Completed"
              >
                {LIFECYCLE_STAGES.map((stage, index) => (
                  <span
                    key={stage.label}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 'var(--space-1-5)' }}
                  >
                    <span className={stage.className}>{stage.label}</span>
                    {index < LIFECYCLE_STAGES.length - 1 && (
                      <span className="hp-lifecycle-sep" aria-hidden="true">
                        &rsaquo;
                      </span>
                    )}
                  </span>
                ))}
              </div>
            </div>
          </article>
        </div>

        <div className="hp-features-bottom">
          <article className="hp-feature-card">
            <div className="hp-feature-header">
              <span className="hp-icon-box" aria-hidden="true">
                <DuplexIcon />
              </span>
              <h3 className="hp-feature-title">
                Single-sided &amp; Double-sided
              </h3>
            </div>
            <p className="hp-feature-copy">
              Choose single-sided sheets for formal submissions or double-sided
              printing to reduce paper usage and keep multi-page packets
              compact.
            </p>
          </article>

          <article className="hp-feature-card">
            <div className="hp-feature-header">
              <span className="hp-icon-box" aria-hidden="true">
                <LayersIcon />
              </span>
              <h3 className="hp-feature-title">Multiple copies</h3>
            </div>
            <p className="hp-feature-copy">
              Set the exact copy count and page range for handouts, group
              reports, or project booklets in a single organised print job.
            </p>
          </article>

          <article className="hp-feature-card">
            <div className="hp-feature-header">
              <span className="hp-icon-box" aria-hidden="true">
                <CalculatorIcon />
              </span>
              <h3 className="hp-feature-title">Transparent pricing</h3>
            </div>
            <p className="hp-feature-copy">
              Review a clear estimate based on your page count, ink mode,
              sides, and copies before submitting—no surprises at pickup.
            </p>
          </article>
        </div>
      </div>
    </section>
  );
}

