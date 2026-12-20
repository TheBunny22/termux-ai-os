import { AlertCircleIcon } from "./Icons";

interface PreviewBannerProps {
  text?: string;
}

export function PreviewBanner({
  text = "Preview Mode — This view uses isolated local mock data while backend APIs are built in upcoming milestones.",
}: PreviewBannerProps) {
  return (
    <div className="preview-banner" role="note">
      <AlertCircleIcon />
      <span>{text}</span>
    </div>
  );
}
