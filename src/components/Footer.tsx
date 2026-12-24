import { BrandMark } from './BrandMark';
import type { NoticeKind } from './FeatureNoticeModal';

interface FooterProps {
  onOpenNotice: (notice: Exclude<NoticeKind, null>) => void;
}

export function Footer({ onOpenNotice }: FooterProps) {
  return (
    <footer className="hp-footer">
      <div className="ds-container">
        <div className="hp-footer-grid">
          <div>
            <a href="#home" className="hp-brand" aria-label="Xerox Printing home">
              <BrandMark className="hp-brand-mark" />
              <span>Xerox Printing</span>
            </a>
            <p className="hp-footer-tagline">
              Modern, hassle-free online document printing for students, faculty,
              and campus departments. No account required.
            </p>
          </div>

          <div>
            <h2 className="hp-footer-heading">Quick Links</h2>
            <ul className="hp-footer-list">
              <li>
                <a href="#home" className="hp-footer-link">
                  Home
                </a>
              </li>
              <li>
                <a href="#how-it-works" className="hp-footer-link">
                  How It Works
                </a>
              </li>
              <li>
                <a href="#features" className="hp-footer-link">
                  Features
                </a>
              </li>
              <li>
                <a href="#pricing" className="hp-footer-link">
                  Pricing
                </a>
              </li>
              <li>
                <button
                  type="button"
                  className="hp-footer-link"
                  onClick={() => onOpenNotice('track-order')}
                >
                  Track Order
                </button>
              </li>
            </ul>
          </div>

          <div>
            <h2 className="hp-footer-heading">Campus Printing Desk</h2>
            <ul className="hp-footer-list">
              <li className="hp-footer-contact-item">
                <span className="hp-footer-contact-label">Location: </span>
                <span>College Printing &amp; Xerox Counter</span>
              </li>
              <li className="hp-footer-contact-item">
                <span className="hp-footer-contact-label">Hours: </span>
                <span>Monday &ndash; Saturday, during campus hours</span>
              </li>
              <li className="hp-footer-contact-item">
                <span className="hp-footer-contact-label">Support: </span>
                <span>Visit the printing desk with your Tracking ID</span>
              </li>
            </ul>
          </div>
        </div>

        <div className="hp-footer-bottom">
          <span>&copy; 2026 Xerox Printing &mdash; College Printing Service.</span>
          <span>Fast, private, login-free document printing.</span>
        </div>
      </div>
    </footer>
  );
}

