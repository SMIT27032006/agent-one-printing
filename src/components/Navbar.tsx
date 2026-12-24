import { useEffect, useState } from 'react';
import { BrandMark } from './BrandMark';
import { CloseIcon, MenuIcon } from './Icons';
import type { NoticeKind } from './FeatureNoticeModal';

interface NavbarProps {
  onOpenNotice: (notice: Exclude<NoticeKind, null>) => void;
}

export function Navbar({ onOpenNotice }: NavbarProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuOpen(false);
      }
    };
    const handleResize = () => {
      if (window.innerWidth > 820) {
        setMenuOpen(false);
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', handleResize);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', handleResize);
    };
  }, []);

  const handleNotice = (kind: Exclude<NoticeKind, null>) => {
    setMenuOpen(false);
    onOpenNotice(kind);
  };

  return (
    <header className="hp-header">
      <div className="ds-container hp-nav-inner">
        <a href="#home" className="hp-brand" aria-label="Xerox Printing home">
          <BrandMark className="hp-brand-mark" />
          <span>Xerox Printing</span>
        </a>

        <nav className="hp-nav-links" aria-label="Primary navigation">
          <a href="#home" className="hp-nav-link">
            Home
          </a>
          <a href="#how-it-works" className="hp-nav-link">
            How It Works
          </a>
          <a href="#pricing" className="hp-nav-link">
            Pricing
          </a>
          <button
            type="button"
            className="hp-nav-link"
            onClick={() => handleNotice('track-order')}
          >
            Track Order
          </button>
        </nav>

        <div className="hp-nav-actions">
          <button
            type="button"
            className="ds-btn ds-btn-primary ds-btn-sm"
            onClick={() => handleNotice('start-printing')}
          >
            Get Started
          </button>
        </div>

        <button
          type="button"
          className="ds-btn ds-btn-ghost ds-btn-sm ds-btn-icon hp-mobile-toggle"
          aria-label={menuOpen ? 'Close navigation menu' : 'Open navigation menu'}
          aria-expanded={menuOpen}
          aria-controls="mobile-navigation"
          onClick={() => setMenuOpen((open) => !open)}
        >
          {menuOpen ? <CloseIcon /> : <MenuIcon />}
        </button>
      </div>

      <div
        id="mobile-navigation"
        className="hp-mobile-drawer"
        data-open={menuOpen ? 'true' : 'false'}
      >
        <nav aria-label="Mobile navigation">
          <ul className="hp-mobile-nav-list">
            <li>
              <a
                href="#home"
                className="hp-mobile-nav-link"
                onClick={() => setMenuOpen(false)}
              >
                Home
              </a>
            </li>
            <li>
              <a
                href="#how-it-works"
                className="hp-mobile-nav-link"
                onClick={() => setMenuOpen(false)}
              >
                How It Works
              </a>
            </li>
            <li>
              <a
                href="#pricing"
                className="hp-mobile-nav-link"
                onClick={() => setMenuOpen(false)}
              >
                Pricing
              </a>
            </li>
            <li>
              <button
                type="button"
                className="hp-mobile-nav-link"
                onClick={() => handleNotice('track-order')}
              >
                Track Order
              </button>
            </li>
          </ul>
          <div className="hp-mobile-cta">
            <button
              type="button"
              className="ds-btn ds-btn-primary ds-btn-full"
              onClick={() => handleNotice('start-printing')}
            >
              Get Started
            </button>
          </div>
        </nav>
      </div>
    </header>
  );
}

