import type { ReactNode } from "react";

interface SectionHeaderProps {
  title: string;
  actions?: ReactNode;
}

export function SectionHeader({ title, actions }: SectionHeaderProps) {
  return (
    <div className="section-header">
      <h2>{title}</h2>
      {actions ? (
        <div className="action-group">{actions}</div>
      ) : null}
    </div>
  );
}
