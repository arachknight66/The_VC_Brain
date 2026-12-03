export function BrandMark({ size = 24 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className="brand-mark-svg"
    >
      <rect x="2" y="2" width="20" height="20" rx="4" fill="currentColor" />
      <path
        d="M7 7.5L12 16.5L17 7.5"
        stroke="var(--brand-mark-ink, #ffffff)"
        strokeWidth="1.8"
        strokeLinecap="square"
        strokeLinejoin="miter"
      />
      <line x1="9.5" y1="7.5" x2="14.5" y2="7.5" stroke="var(--brand-mark-ink, #ffffff)" strokeWidth="1.4" />
    </svg>
  );
}
