/** A page corner with one passage marked: the claim, and the line it rests on. */
export function BrandMark({ size = 24 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" className="brand-mark-svg">
      <rect x="2" y="2" width="20" height="20" rx="4" fill="#14181f" />
      <path d="M7 7l5 10 5-10" stroke="#ffffff" strokeWidth="2" strokeLinejoin="miter" />
      <rect x="6" y="17.25" width="12" height="2.25" fill="#ffe27a" />
    </svg>
  );
}
