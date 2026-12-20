interface SparklineProps {
  values: number[];
  label: string;
  tone?: "accent" | "ok" | "warning";
}

export function Sparkline({ values, label, tone = "accent" }: SparklineProps) {
  if (values.length < 2) {
    return null;
  }
  const width = 180;
  const height = 42;
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 100);
  const span = Math.max(max - min, 1);

  const points = values
    .map((val, idx) => {
      const x = (idx / (values.length - 1)) * width;
      const y = height - ((val - min) / span) * (height - 6) - 3;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg
      className={`sparkline sparkline-${tone}`}
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={label}
      preserveAspectRatio="none"
    >
      <polyline fill="none" stroke="currentColor" strokeWidth="2.2" points={points} />
    </svg>
  );
}
