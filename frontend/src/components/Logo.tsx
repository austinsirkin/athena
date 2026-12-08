import { Link } from "react-router";

/**
 * Athena mark: an "A" peak whose crossbar is a heartbeat trace, on a rounded
 * tile. Original artwork; colours come from the theme tokens.
 */
export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      aria-hidden="true"
      focusable="false"
      className="logo-mark"
    >
      <defs>
        <linearGradient id="athena-logo-grad" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--color-sky-300)" />
          <stop offset="1" stopColor="var(--color-sky-600)" />
        </linearGradient>
      </defs>
      <rect x="1" y="1" width="46" height="46" rx="13" fill="url(#athena-logo-grad)" />
      <path
        d="M12 37 L24 10 L36 37"
        fill="none"
        stroke="#fff"
        strokeWidth="4.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M9 28 H17 L20 23 L24 32 L27.5 26 H39"
        fill="none"
        stroke="var(--color-navy-900)"
        strokeWidth="3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** Logo + wordmark. Always links to the signed-in user's dashboard. */
export function Logo({ linked = true }: { linked?: boolean }) {
  const content = (
    <>
      <LogoMark />
      <span className="logo-wordmark">Athena</span>
    </>
  );
  if (!linked) return <span className="logo">{content}</span>;
  return (
    <Link to="/" className="logo" aria-label="Athena, go to your dashboard">
      {content}
    </Link>
  );
}
