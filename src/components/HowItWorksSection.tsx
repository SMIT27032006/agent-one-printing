import {
  CheckCircleIcon,
  PackageCheckIcon,
  SlidersIcon,
  UploadIcon,
} from './Icons';

const STEPS = [
  {
    number: '01',
    title: 'Upload your document',
    description:
      'Choose a PDF, image, Word, PowerPoint, Excel, or TXT file right from your phone or laptop—no flash drives, emails, or account sign-in required.',
    icon: UploadIcon,
  },
  {
    number: '02',
    title: 'Choose print settings',
    description:
      'Pick Black & White or Colour, number of copies, page range, and single- or double-sided layout.',
    icon: SlidersIcon,
  },
  {
    number: '03',
    title: 'Get your Tracking ID',
    description:
      'Review your order summary, submit in one click, and receive a personal Tracking ID to follow progress.',
    icon: CheckCircleIcon,
  },
  {
    number: '04',
    title: 'Collect your prints',
    description:
      'Check your Tracking ID and head straight to the college printing desk when your pages are ready.',
    icon: PackageCheckIcon,
  },
] as const;

export function HowItWorksSection() {
  return (
    <section
      id="how-it-works"
      className="hp-section hp-section-canvas"
      aria-labelledby="how-it-works-heading"
    >
      <div className="ds-container">
        <div className="hp-section-header">
          <p className="ds-overline">How It Works</p>
          <h2 id="how-it-works-heading" className="hp-section-title">
            Four steps from file to finished prints
          </h2>
          <p className="hp-section-subtitle">
            A structured workflow designed to remove wait times and make
            document printing predictable from start to collection.
          </p>
        </div>

        <ol className="hp-steps-grid">
          {STEPS.map((step) => {
            const Icon = step.icon;
            return (
              <li key={step.number} className="hp-step-card">
                <div className="hp-step-top">
                  <span className="hp-icon-box" aria-hidden="true">
                    <Icon />
                  </span>
                  <span className="hp-step-num">{step.number}</span>
                </div>
                <h3 className="hp-step-title">{step.title}</h3>
                <p className="hp-step-copy">{step.description}</p>
              </li>
            );
          })}
        </ol>
      </div>
    </section>
  );
}

