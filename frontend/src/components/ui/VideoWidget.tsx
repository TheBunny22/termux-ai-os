/** Reusable inline video player with native controls, mobile playsInline, and download. */
import { DownloadIcon } from "./Icons";

interface VideoWidgetProps {
  src: string;
  downloadUrl?: string;
  title?: string;
}

export function isSafeVideoUrl(raw: string): boolean {
  const trimmed = raw.trim();
  if (!trimmed) return false;
  if (trimmed.startsWith("/api/")) return true;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}

export function isVideoFilename(raw: string): boolean {
  const clean = raw.split("?")[0].split("#")[0].toLowerCase();
  return clean.endsWith(".mp4") || clean.endsWith(".webm") || clean.endsWith(".mov");
}

export function VideoWidget({ src, downloadUrl, title }: VideoWidgetProps) {
  if (!isSafeVideoUrl(src)) return null;
  const label = title || src.split("?")[0].split("/").pop() || "video.mp4";
  const dlHref = downloadUrl && isSafeVideoUrl(downloadUrl) ? downloadUrl : src;

  return (
    <div
      className="video-widget"
      style={{
        border: "1px solid var(--border-subtle, rgba(148,163,184,.25))",
        borderRadius: 12,
        overflow: "hidden",
        background: "#090d16",
        maxWidth: "100%",
        margin: "8px 0",
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: 8,
          padding: "6px 10px",
          borderBottom: "1px solid var(--border-subtle, rgba(148,163,184,.18))",
          fontSize: 12,
          color: "var(--text-muted, #94a3b8)",
        }}
      >
        <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {label}
        </span>
        <a
          href={dlHref}
          download={label}
          className="btn btn-secondary btn-compact"
          style={{ flexShrink: 0, textDecoration: "none", display: "inline-flex", gap: 4 }}
        >
          <DownloadIcon width="13" height="13" />
          <span>Download</span>
        </a>
      </div>
      <video
        src={src}
        controls
        playsInline
        preload="metadata"
        style={{ display: "block", width: "100%", maxHeight: 360, background: "#000" }}
      >
        Your browser does not support HTML5 video playback.
      </video>
    </div>
  );
}
