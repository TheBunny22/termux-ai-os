import { AlertCircleIcon, CheckCircleIcon, ClockIcon, MinusCircleIcon } from "./Icons";

type BadgeTone = "ok" | "warning" | "error" | "muted";

interface StatusBadgeProps {
  label: string;
  tone: BadgeTone;
}

function ToneIcon({ tone }: { tone: BadgeTone }) {
  switch (tone) {
    case "ok":
      return <CheckCircleIcon />;
    case "warning":
      return <ClockIcon />;
    case "error":
      return <AlertCircleIcon />;
    case "muted":
      return <MinusCircleIcon />;
  }
}

export function StatusBadge({ label, tone }: StatusBadgeProps) {
  return (
    <span className={`badge badge-${tone}`}>
      <ToneIcon tone={tone} />
      <span>{label}</span>
    </span>
  );
}
