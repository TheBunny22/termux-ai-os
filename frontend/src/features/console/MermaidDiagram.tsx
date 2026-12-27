import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type PointerEvent,
  type TouchEvent,
  type WheelEvent,
} from "react";
import {
  CheckIcon,
  CloseIcon,
  CodeIcon,
  CopyIcon,
  DownloadIcon,
  FitIcon,
  MaximizeIcon,
  RefreshIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from "../../components/ui/Icons";
import { highlightCode } from "./codeHighlight";

interface MermaidDiagramProps {
  code: string;
}

const MIN_SCALE = 0.25;
const MAX_SCALE = 4;
const ZOOM_STEP = 0.25;
const MAX_CANVAS_PX = 4096;

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function isDarkMode(): boolean {
  if (typeof document === "undefined") return false;
  const attr = document.documentElement.dataset.theme;
  if (attr === "dark") return true;
  if (attr === "light") return false;
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches
  );
}

function sanitizeSvgElement(svgEl: SVGSVGElement): void {
  const forbidden = svgEl.querySelectorAll("script, foreignObject > script, iframe, object, embed");
  forbidden.forEach((node) => node.remove());
  const all = [svgEl, ...Array.from(svgEl.querySelectorAll("*"))];
  for (const el of all) {
    for (const attr of Array.from(el.attributes)) {
      const name = attr.name.toLowerCase();
      if (name.startsWith("on")) {
        el.removeAttribute(attr.name);
      } else if (
        (name === "href" || name === "xlink:href") &&
        /^\s*(javascript|data|vbscript):/i.test(attr.value)
      ) {
        el.removeAttribute(attr.name);
      }
    }
  }
}

function parseSvgDimensions(svgText: string): { width: number; height: number; normalized: string } {
  const fallback = { width: 800, height: 480, normalized: svgText };
  if (typeof DOMParser === "undefined") return fallback;
  try {
    const doc = new DOMParser().parseFromString(svgText, "image/svg+xml");
    const svgEl = doc.querySelector("svg");
    if (!svgEl) return fallback;
    sanitizeSvgElement(svgEl);

    let width = 800;
    let height = 480;
    const vb = svgEl.getAttribute("viewBox");
    if (vb) {
      const parts = vb.trim().split(/[\s,]+/).map(Number);
      if (parts.length === 4 && Number.isFinite(parts[2]) && Number.isFinite(parts[3])) {
        width = Math.max(1, parts[2]!);
        height = Math.max(1, parts[3]!);
      }
    } else {
      const wAttr = parseFloat(svgEl.getAttribute("width") ?? "");
      const hAttr = parseFloat(svgEl.getAttribute("height") ?? "");
      if (Number.isFinite(wAttr) && wAttr > 0) width = wAttr;
      if (Number.isFinite(hAttr) && hAttr > 0) height = hAttr;
      svgEl.setAttribute("viewBox", `0 0 ${width} ${height}`);
    }

    if (!svgEl.getAttribute("xmlns")) {
      svgEl.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    }
    svgEl.setAttribute("width", String(width));
    svgEl.setAttribute("height", String(height));
    const serialized = new XMLSerializer().serializeToString(svgEl);
    return { width, height, normalized: serialized };
  } catch {
    return fallback;
  }
}

function triggerDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function touchDistance(touches: React.TouchList): number {
  const a = touches[0]!;
  const b = touches[1]!;
  return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
}

export function MermaidDiagram({ code }: MermaidDiagramProps) {
  const rawId = useId();
  const renderId = useMemo(() => `tao-mermaid-${rawId.replace(/[^a-zA-Z0-9_-]/g, "")}`, [rawId]);
  const [svgMarkup, setSvgMarkup] = useState<string>("");
  const [dimensions, setDimensions] = useState<{ width: number; height: number }>({
    width: 800,
    height: 480,
  });
  const [renderError, setRenderError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [showSource, setShowSource] = useState(false);
  const [copied, setCopied] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);

  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [fullscreen, setFullscreen] = useState(false);
  const [dragging, setDragging] = useState(false);

  const viewportRef = useRef<HTMLDivElement | null>(null);
  const svgMountRef = useRef<HTMLDivElement | null>(null);
  const dragStartRef = useRef<{ x: number; y: number; ox: number; oy: number } | null>(null);
  const pinchRef = useRef<{ dist: number; scale: number } | null>(null);
  const seqRef = useRef(0);

  const highlighted = useMemo(() => highlightCode(code, "mermaid"), [code]);

  useEffect(() => {
    let cancelled = false;
    const seq = ++seqRef.current;
    setLoading(true);
    setRenderError(null);
    setExportError(null);

    const renderDiagram = async () => {
      try {
        const mod = await import("mermaid");
        const mermaid = mod.default;
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: "strict",
          theme: isDarkMode() ? "dark" : "default",
          fontFamily:
            'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
        });
        const uniqueId = `${renderId}-${seq}`;
        const result = await mermaid.render(uniqueId, code);
        if (cancelled) return;
        const parsed = parseSvgDimensions(result.svg);
        setDimensions({ width: parsed.width, height: parsed.height });
        setSvgMarkup(parsed.normalized);
        setRenderError(null);
      } catch (err) {
        if (cancelled) return;
        setSvgMarkup("");
        setRenderError(
          err instanceof Error ? err.message : "Could not render Mermaid diagram syntax.",
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    void renderDiagram();
    return () => {
      cancelled = true;
    };
  }, [code, renderId]);

  // Mount sanitized SVG safely without dangerouslySetInnerHTML.
  useEffect(() => {
    const mount = svgMountRef.current;
    if (!mount || !svgMarkup || showSource) return;
    if (typeof DOMParser === "undefined") return;
    const doc = new DOMParser().parseFromString(svgMarkup, "image/svg+xml");
    const svgEl = doc.querySelector("svg");
    if (!svgEl) return;
    sanitizeSvgElement(svgEl);
    svgEl.removeAttribute("style");
    mount.replaceChildren(document.importNode(svgEl, true));
  }, [svgMarkup, showSource, fullscreen]);

  const fitToContainer = useCallback(() => {
    const vp = viewportRef.current;
    if (!vp) return;
    const pad = 24;
    const availW = Math.max(120, vp.clientWidth - pad);
    const availH = Math.max(120, vp.clientHeight - pad);
    const next = clamp(Math.min(availW / dimensions.width, availH / dimensions.height, 1.5), MIN_SCALE, MAX_SCALE);
    setScale(Number(next.toFixed(2)));
    setOffset({ x: 0, y: 0 });
  }, [dimensions.height, dimensions.width]);

  // Fit automatically once rendered or when toggling fullscreen.
  useEffect(() => {
    if (!svgMarkup || showSource) return;
    const id = window.requestAnimationFrame(() => fitToContainer());
    return () => window.cancelAnimationFrame(id);
  }, [svgMarkup, showSource, fullscreen, fitToContainer]);

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setFullscreen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [fullscreen]);

  const resetZoom = () => {
    setScale(1);
    setOffset({ x: 0, y: 0 });
  };

  const adjustZoom = (delta: number) => {
    setScale((prev) => clamp(Number((prev + delta).toFixed(2)), MIN_SCALE, MAX_SCALE));
  };

  const handleWheel = (event: WheelEvent<HTMLDivElement>) => {
    // Require Ctrl/Meta outside fullscreen so normal vertical page scroll works smoothly.
    if (!fullscreen && !event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    const factor = event.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP;
    adjustZoom(factor);
  };

  const handlePointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.pointerType === "touch" || event.button !== 0) return;
    dragStartRef.current = { x: event.clientX, y: event.clientY, ox: offset.x, oy: offset.y };
    setDragging(true);
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };

  const handlePointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragStartRef.current) return;
    setOffset({
      x: dragStartRef.current.ox + (event.clientX - dragStartRef.current.x),
      y: dragStartRef.current.oy + (event.clientY - dragStartRef.current.y),
    });
  };

  const handlePointerEnd = () => {
    dragStartRef.current = null;
    setDragging(false);
  };

  const handleTouchStart = (event: TouchEvent<HTMLDivElement>) => {
    if (event.touches.length === 2) {
      pinchRef.current = { dist: touchDistance(event.touches), scale };
      dragStartRef.current = null;
    } else if (event.touches.length === 1 && (scale > 1 || fullscreen)) {
      const t = event.touches[0]!;
      dragStartRef.current = { x: t.clientX, y: t.clientY, ox: offset.x, oy: offset.y };
    }
  };

  const handleTouchMove = (event: TouchEvent<HTMLDivElement>) => {
    if (event.touches.length === 2 && pinchRef.current) {
      const dist = touchDistance(event.touches);
      if (pinchRef.current.dist > 0) {
        const nextScale = clamp(
          Number((pinchRef.current.scale * (dist / pinchRef.current.dist)).toFixed(2)),
          MIN_SCALE,
          MAX_SCALE,
        );
        setScale(nextScale);
      }
      return;
    }
    if (event.touches.length === 1 && dragStartRef.current) {
      const t = event.touches[0]!;
      setOffset({
        x: dragStartRef.current.ox + (t.clientX - dragStartRef.current.x),
        y: dragStartRef.current.oy + (t.clientY - dragStartRef.current.y),
      });
    }
  };

  const handleTouchEnd = () => {
    pinchRef.current = null;
    dragStartRef.current = null;
  };

  const handleCopy = async () => {
    try {
      await navigator.clipboard?.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard may be unavailable on insecure origins.
    }
  };

  const handleExportSvg = () => {
    if (!svgMarkup) return;
    setExportError(null);
    const blob = new Blob([svgMarkup], { type: "image/svg+xml;charset=utf-8" });
    triggerDownload(blob, "termux-ai-os-diagram.svg");
  };

  const handleExportPng = () => {
    if (!svgMarkup) return;
    setExportError(null);
    try {
      const naturalMax = Math.max(dimensions.width, dimensions.height, 1);
      const exportScale = clamp(Math.min(2, MAX_CANVAS_PX / naturalMax), 0.5, 3);
      const outW = Math.round(dimensions.width * exportScale);
      const outH = Math.round(dimensions.height * exportScale);
      const bg = isDarkMode() ? "#141418" : "#ffffff";

      const svgBlob = new Blob([svgMarkup], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(svgBlob);
      const img = new Image();
      img.onload = () => {
        try {
          const canvas = document.createElement("canvas");
          canvas.width = outW;
          canvas.height = outH;
          const ctx = canvas.getContext("2d");
          if (!ctx) {
            setExportError("Canvas export is unavailable in this browser.");
            return;
          }
          ctx.fillStyle = bg;
          ctx.fillRect(0, 0, outW, outH);
          ctx.drawImage(img, 0, 0, outW, outH);
          canvas.toBlob((pngBlob) => {
            if (pngBlob) {
              triggerDownload(pngBlob, "termux-ai-os-diagram.png");
            } else {
              setExportError("PNG export failed on this browser.");
            }
          }, "image/png");
        } catch {
          setExportError("PNG export blocked by browser canvas security.");
        } finally {
          URL.revokeObjectURL(url);
        }
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        setExportError("Failed to rasterize SVG into PNG.");
      };
      img.src = url;
    } catch {
      setExportError("PNG export is unavailable.");
    }
  };

  const viewer = (
    <div className={`chat-mermaid ${fullscreen ? "chat-mermaid-fullscreen" : ""}`}>
      <div className="chat-mermaid-toolbar" role="toolbar" aria-label="Diagram controls">
        <span className="chat-mermaid-label mono">mermaid</span>
        <div className="chat-mermaid-actions">
          <button
            type="button"
            className="chat-mermaid-btn"
            onClick={() => adjustZoom(-ZOOM_STEP)}
            aria-label="Zoom out"
            title="Zoom out"
            disabled={showSource || !svgMarkup}
          >
            <ZoomOutIcon />
          </button>
          <span className="chat-mermaid-zoom mono" aria-label={`Zoom ${Math.round(scale * 100)} percent`}>
            {Math.round(scale * 100)}%
          </span>
          <button
            type="button"
            className="chat-mermaid-btn"
            onClick={() => adjustZoom(ZOOM_STEP)}
            aria-label="Zoom in"
            title="Zoom in"
            disabled={showSource || !svgMarkup}
          >
            <ZoomInIcon />
          </button>
          <button
            type="button"
            className="chat-mermaid-btn"
            onClick={fitToContainer}
            aria-label="Fit diagram"
            title="Fit to view"
            disabled={showSource || !svgMarkup}
          >
            <FitIcon />
          </button>
          <button
            type="button"
            className="chat-mermaid-btn"
            onClick={resetZoom}
            aria-label="Reset zoom"
            title="Reset zoom (100%)"
            disabled={showSource || !svgMarkup}
          >
            <RefreshIcon width="14" height="14" />
          </button>
          <button
            type="button"
            className={`chat-mermaid-btn ${showSource ? "chat-mermaid-btn-active" : ""}`}
            onClick={() => setShowSource((v) => !v)}
            aria-label={showSource ? "Show diagram" : "Show source"}
            title={showSource ? "Show diagram" : "Show source"}
          >
            <CodeIcon />
          </button>
          <button
            type="button"
            className="chat-mermaid-btn chat-mermaid-btn-text"
            onClick={handleExportSvg}
            aria-label="Export SVG"
            title="Export complete SVG"
            disabled={!svgMarkup}
          >
            <DownloadIcon width="13" height="13" />
            <span>SVG</span>
          </button>
          <button
            type="button"
            className="chat-mermaid-btn chat-mermaid-btn-text"
            onClick={handleExportPng}
            aria-label="Export PNG"
            title="Export high-resolution PNG"
            disabled={!svgMarkup}
          >
            <DownloadIcon width="13" height="13" />
            <span>PNG</span>
          </button>
          <button
            type="button"
            className="chat-mermaid-btn"
            onClick={() => setFullscreen((v) => !v)}
            aria-label={fullscreen ? "Exit full screen" : "View full screen"}
            title={fullscreen ? "Exit full screen" : "Full screen"}
          >
            {fullscreen ? <CloseIcon width="15" height="15" /> : <MaximizeIcon />}
          </button>
        </div>
      </div>

      {exportError ? (
        <p className="chat-mermaid-error" role="alert">
          {exportError}
        </p>
      ) : null}

      {showSource || renderError ? (
        <div className="chat-mermaid-source">
          {renderError ? (
            <div className="chat-mermaid-error" role="alert">
              <span>Diagram preview unavailable: {renderError}</span>
              {/dynamically imported module|loading chunk/i.test(renderError) ? (
                <button
                  type="button"
                  className="chat-micro-btn"
                  onClick={() => window.location.reload()}
                >
                  Reload app
                </button>
              ) : null}
            </div>
          ) : null}
          <div className="chat-codeblock-header">
            <span className="chat-codeblock-lang mono">mermaid source</span>
            <button
              type="button"
              className="chat-micro-btn"
              onClick={handleCopy}
              aria-label={copied ? "Code copied" : "Copy code"}
            >
              {copied ? <CheckIcon /> : <CopyIcon />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
          </div>
          <pre className="chat-codeblock-pre">
            <code className="mono">{highlighted}</code>
          </pre>
        </div>
      ) : loading ? (
        <div className="chat-mermaid-loading">
          <span className="spinner chat-activity-spinner" aria-hidden="true" />
          <span>Rendering diagram…</span>
        </div>
      ) : (
        <div
          ref={viewportRef}
          className={`chat-mermaid-viewport ${dragging ? "chat-mermaid-dragging" : ""} ${
            scale > 1 || fullscreen ? "chat-mermaid-pan-enabled" : ""
          }`}
          onWheel={handleWheel}
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={handlePointerEnd}
          onPointerCancel={handlePointerEnd}
          onTouchStart={handleTouchStart}
          onTouchMove={handleTouchMove}
          onTouchEnd={handleTouchEnd}
        >
          <div
            ref={svgMountRef}
            className="chat-mermaid-canvas"
            style={{
              width: `${dimensions.width}px`,
              height: `${dimensions.height}px`,
              transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale})`,
            }}
          />
        </div>
      )}
    </div>
  );

  if (!fullscreen) return viewer;

  return (
    <div
      className="chat-mermaid-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Full-screen Mermaid diagram viewer"
    >
      {viewer}
    </div>
  );
}
