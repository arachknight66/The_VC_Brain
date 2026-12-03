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
      <rect x="2" y="2" width="20" height="20" rx="5" fill="currentColor" />
      <path
        d="M7.5 8.5L12 16L16.5 8.5"
        stroke="var(--brand-mark-ink, #ffffff)"
        strokeWidth="1.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="12" cy="8.5" r="1.4" fill="var(--brand-mark-ink, #ffffff)" />
    </svg>
  );
}
