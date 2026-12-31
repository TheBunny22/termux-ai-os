import { useState } from "react";
import { CheckIcon, CopyIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";

interface ArtifactViewerProps {
  open: boolean;
  language: string;
  code: string;
  onClose: () => void;
}

const PREVIEWABLE = new Set(["html", "htm", "svg"]);

function extensionFor(lang: string): string {
  const clean = lang.toLowerCase();
  if (clean === "typescript" || clean === "ts") return "ts";
  if (clean === "javascript" || clean === "js") return "js";
  if (clean === "python" || clean === "py") return "py";
  if (clean === "markdown" || clean === "md") return "md";
  if (clean === "html" || clean === "htm") return "html";
  if (clean === "svg") return "svg";
  if (clean === "json") return "json";
  return "txt";
}

export function ArtifactViewer({ open, language, code, onClose }: ArtifactViewerProps) {
  const canPreview = PREVIEWABLE.has(language.toLowerCase());
  const [mode, setMode] = useState<"preview" | "source">(canPreview ? "preview" : "source");
  const [reloadKey, setReloadKey] = useState(0);
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard?.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard may be restricted on non-HTTPS origins.
    }
  };

  const handleDownload = () => {
    const blob = new Blob([code], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `artifact.${extensionFor(language)}`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const activeMode = canPreview ? mode : "source";

  return (
    <Modal
      open={open}
      title={`${language || "code"} artifact`}
      description={`${code.split("\n").length} line(s) · sandboxed view`}
      onClose={onClose}
      footer={
        <div className="action-group">
          {canPreview ? (
            <>
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                onClick={() => setReloadKey((k) => k + 1)}
              >
                Refresh
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-compact"
                onClick={() => setMode((m) => (m === "preview" ? "source" : "preview"))}
              >
                {activeMode === "preview" ? "View Source" : "Preview"}
              </button>
            </>
          ) : null}
          <button
            type="button"
            className="btn btn-secondary btn-compact"
            onClick={handleCopy}
          >
            {copied ? <CheckIcon /> : <CopyIcon />}
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>
          <button
            type="button"
            className="btn btn-primary btn-compact"
            onClick={handleDownload}
          >
            Download
          </button>
        </div>
      }
    >
      {activeMode === "preview" ? (
        <iframe
          key={reloadKey}
          title="Sandboxed artifact preview"
          sandbox=""
          srcDoc={code}
          className="artifact-preview-frame"
          style={{ background: "#ffffff", colorScheme: "light" }}
        />
      ) : (
        <pre className="skill-instructions mono">{code}</pre>
      )}
    </Modal>
  );
}
