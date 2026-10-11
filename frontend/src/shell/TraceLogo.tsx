// The TRACE mark from the design: a cyan "T" trace with a terminal dot.

export function TraceLogo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" aria-label="TRACE" role="img" className="trace-logo">
      <path d="M12.5 10.5V25.5a2.75 2.75 0 0 0 5.5 0V15h4.75a4.75 4.75 0 0 0 0-9.5H9.5" strokeWidth={2.1} strokeLinecap="round"
            strokeLinejoin="round" style={{ stroke: "var(--t5)" }} />
      <path d="M7.5 10.5h5" strokeWidth={2.1} strokeLinecap="round" style={{ stroke: "var(--t5)" }} />
      <path d="M4 5.5h2.5" strokeWidth={2.1} strokeLinecap="round" style={{ stroke: "var(--t5)" }} />
      <circle cx={5.4} cy={10.5} r={2} style={{ fill: "var(--t5)" }} />
    </svg>
  );
}
