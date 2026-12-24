import { useEffect, useRef } from 'react';
import { CloseIcon, InfoIcon } from './Icons';

export type NoticeKind = 'start-printing' | 'track-order' | null;

interface FeatureNoticeModalProps {
  notice: NoticeKind;
  onClose: () => void;
}

const NOTICE_CONTENT: Record<
  Exclude<NoticeKind, null>,
  { title: string; subtitle: string; body: string; note: string }
> = {
  'start-printing': {
    title: 'Online Printing Coming Soon',
    subtitle: 'Ordering and document upload are not yet active.',
    body: 'This preview introduces the student-facing Xerox Printing interface. Document upload, print option configuration, online payment, and automated printing will be enabled in upcoming development phases.',
    note: 'No files are uploaded and no charges are processed in this build.',
  },
  'track-order': {
    title: 'Order Tracking Coming Soon',
    subtitle: 'Live order lookup is not yet connected.',
    body: 'Once backend order management and automated printer integration are connected, you will be able to enter your order reference here to follow its status from upload through collection.',
    note: 'There are no active orders or printer connections in this build.',
  },
};

export function FeatureNoticeModal({ notice, onClose }: FeatureNoticeModalProps) {
  const closeButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!notice) return;

    const previouslyFocused = document.activeElement as HTMLElement | null;
    closeButtonRef.current?.focus();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    document.body.style.overflow = 'hidden';

    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.body.style.overflow = '';
      previouslyFocused?.focus();
    };
  }, [notice, onClose]);

  if (!notice) return null;

  const content = NOTICE_CONTENT[notice];

  return (
    <div
      className="ds-modal-backdrop"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="ds-modal ds-modal-sm"
        role="dialog"
        aria-modal="true"
        aria-labelledby="feature-notice-title"
        aria-describedby="feature-notice-description"
      >
        <div className="ds-modal-header">
          <div>
            <h2 id="feature-notice-title" className="ds-modal-title">
              {content.title}
            </h2>
            <p className="ds-modal-subtitle">{content.subtitle}</p>
          </div>
          <button
            ref={closeButtonRef}
            type="button"
            className="ds-btn ds-btn-ghost ds-btn-sm ds-btn-icon"
            aria-label="Close dialog"
            onClick={onClose}
          >
            <CloseIcon className="ds-icon" />
          </button>
        </div>

        <div className="ds-modal-body">
          <p id="feature-notice-description" className="ds-body">
            {content.body}
          </p>
          <div className="ds-alert ds-alert-info hp-modal-alert">
            <InfoIcon className="ds-icon hp-alert-icon" />
            <p className="ds-body-sm ds-alert-description">{content.note}</p>
          </div>
        </div>

        <div className="ds-modal-footer">
          <button type="button" className="ds-btn ds-btn-primary ds-btn-sm" onClick={onClose}>
            Understood
          </button>
        </div>
      </div>
    </div>
  );
}

