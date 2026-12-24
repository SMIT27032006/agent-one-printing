interface BrandMarkProps {
  className?: string;
}

/**
 * Minimal geometric emblem representing stacked, precision-aligned print sheets.
 */
export function BrandMark({ className }: BrandMarkProps) {
  return (
    <svg
      className={className}
      width="28"
      height="28"
      viewBox="0 0 28 28"
      fill="none"
      aria-hidden="true"
    >
      <rect width="28" height="28" rx="6" fill="var(--color-brand-primary)" />
      <rect
        x="7"
        y="6.5"
        width="10.5"
        height="13"
        rx="1.5"
        fill="rgba(255, 255, 255, 0.28)"
      />
      <rect x="10.5" y="8.5" width="10.5" height="13" rx="1.5" fill="#FFFFFF" />
      <path
        d="M13 12.25H18.5M13 15H18.5M13 17.75H16.25"
        stroke="var(--color-brand-primary)"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
    </svg>
  );
}

