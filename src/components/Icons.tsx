interface IconProps {
  className?: string;
}

const baseProps = {
  viewBox: '0 0 24 24',
  fill: 'none',
  stroke: 'currentColor',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  'aria-hidden': true as const,
};

export function MenuIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M4 7h16M4 12h16M4 17h16" />
    </svg>
  );
}

export function CloseIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  );
}

export function ArrowRightIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M5 12h14M13 6l6 6-6 6" />
    </svg>
  );
}

export function UploadIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M12 15V4m0 0l-4 4m4-4l4 4" />
      <path d="M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2" />
    </svg>
  );
}

export function SlidersIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M4 7h10M18 7h2M4 12h4M12 12h8M4 17h12M20 17h0" />
      <circle cx="16" cy="7" r="2" />
      <circle cx="10" cy="12" r="2" />
      <circle cx="18" cy="17" r="2" />
    </svg>
  );
}

export function CreditCardIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M3 10h18M7 15h4" />
    </svg>
  );
}

export function PackageCheckIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M7 3h7l5 5v11a2 2 0 01-2 2H7a2 2 0 01-2-2V5a2 2 0 012-2z" />
      <path d="M14 3v5h5M9 14l2 2 4-4" />
    </svg>
  );
}

export function LayersIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M12 3l9 4.5-9 4.5-9-4.5L12 3z" />
      <path d="M3 12l9 4.5 9-4.5" />
      <path d="M3 16.5l9 4.5 9-4.5" />
    </svg>
  );
}

export function DuplexIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <rect x="4" y="4" width="11" height="14" rx="1.5" />
      <path d="M9 18v1a1.5 1.5 0 001.5 1.5h8A1.5 1.5 0 0020 19V8a1.5 1.5 0 00-1.5-1.5H15" />
      <path d="M7.5 9h4M7.5 12h4" />
    </svg>
  );
}

export function CalculatorIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <rect x="4" y="3" width="16" height="18" rx="2" />
      <path d="M8 7h8M8 12h2M14 12h2M8 16h2M14 16h2" />
    </svg>
  );
}

export function ActivityTrackIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M4 12h3l2.5-6 4 12 2.5-6H20" />
    </svg>
  );
}

export function InfoIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5M12 8h.01" />
    </svg>
  );
}

export function PaletteDotsIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <circle cx="8" cy="10" r="2.5" />
      <circle cx="16" cy="10" r="2.5" />
      <circle cx="12" cy="16" r="2.5" />
    </svg>
  );
}

export function ArrowLeftIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M19 12H5M11 6l-6 6 6 6" />
    </svg>
  );
}

export function FileTextIcon({ className = 'ds-icon ds-icon-md' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M7 3h7l5 5v11a2 2 0 01-2 2H7a2 2 0 01-2-2V5a2 2 0 012-2z" />
      <path d="M14 3v5h5M9 13h6M9 17h4" />
    </svg>
  );
}

export function CheckCircleIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <circle cx="12" cy="12" r="9" />
      <path d="M8.5 12.2l2.3 2.3 4.7-4.8" />
    </svg>
  );
}

export function AlertCircleIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8v4.5M12 16h.01" />
    </svg>
  );
}

export function TrashIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M4 7h16M9 7V5a1 1 0 011-1h4a1 1 0 011 1v2M6 7l1 12a2 2 0 002 2h6a2 2 0 002-2l1-12" />
      <path d="M10 11v6M14 11v6" />
    </svg>
  );
}

export function RefreshIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M20 11a8 8 0 00-14.3-4.9L4 8m0-4v4h4" />
      <path d="M4 13a8 8 0 0014.3 4.9L20 16m0 4v-4h-4" />
    </svg>
  );
}

export function MinusIcon({ className = 'ds-icon ds-icon-xs' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M5 12h14" />
    </svg>
  );
}

export function PlusIcon({ className = 'ds-icon ds-icon-xs' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M12 5v14M5 12h14" />
    </svg>
  );
}

export function BellIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M18 8A6 6 0 006 8c0 7-3 9-3 9h18s-3-2-3-9" />
      <path d="M13.73 21a2 2 0 01-3.46 0" />
    </svg>
  );
}

export function ClockIcon({ className = 'ds-icon ds-icon-xs' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </svg>
  );
}

export function ShieldIcon({ className = 'ds-icon' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M12 3l7 3v5c0 5-3.5 9-7 10-3.5-1-7-5-7-10V6l7-3z" />
      <path d="M9.5 12l2 2 3.5-3.5" />
    </svg>
  );
}

export function LogOutIcon({ className = 'ds-icon ds-icon-xs' }: IconProps) {
  return (
    <svg {...baseProps} className={className}>
      <path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4" />
      <path d="M16 17l5-5-5-5M21 12H9" />
    </svg>
  );
}

