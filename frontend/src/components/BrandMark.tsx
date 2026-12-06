export default function BrandMark({ size = 36 }: { size?: number }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 40 40"
      width={size}
      height={size}
      fill="none"
      aria-hidden="true"
      className="brand-svg"
    >
      <defs>
        <linearGradient id="sh-brand-bg" x1="20" y1="2" x2="20" y2="38" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#14251F" />
          <stop offset="100%" stopColor="#176B52" />
        </linearGradient>
      </defs>
      <rect x="1.5" y="1.5" width="37" height="37" rx="10.5" fill="url(#sh-brand-bg)" />
      <path
        d="M26.5 11.2H16.5A3.8 3.8 0 0 0 16.5 18.8H23.5"
        stroke="#A6D7AD"
        strokeWidth="3.3"
        strokeLinecap="round"
      />
      <path
        d="M16.5 21.2H23.5A3.8 3.8 0 0 1 23.5 28.8H13.5"
        stroke="#FFFFFF"
        strokeWidth="3.3"
        strokeLinecap="round"
      />
    </svg>
  );
}
