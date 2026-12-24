import { useEffect, useRef, useState, type TouchEvent, type WheelEvent } from "react";
import type { ExecutionState, WorkforceAgentSnapshot } from "../../api/modules/agentCore";
import { FitIcon, MaximizeIcon, RefreshIcon, ZoomInIcon, ZoomOutIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";

interface LiveWorkflowCanvasProps {
  agent: WorkforceAgentSnapshot;
  execState: ExecutionState | null;
  liveStage: string | null;
}

interface WorkflowNode {
  id: string;
  label: string;
  detail: string;
}

const PIPELINE_NODES: readonly WorkflowNode[] = [
  { id: "request", label: "User Request", detail: "Validated prompt submitted to RunService." },
  { id: "core", label: "Agent Core", detail: "Loads per-agent profile & loop bounds." },
  { id: "memory", label: "Memory Retrieval", detail: "SQLite relevance retrieval (untrusted data)." },
  { id: "context", label: "Context Manager", detail: "Token budgeting & overflow compaction." },
  { id: "planning", label: "Planning", detail: "Structured task steps (no private CoT)." },
  { id: "provider", label: "AI Provider", detail: "Streams model response via adapter." },
  { id: "tools", label: "Tool Execution", detail: "Permission-checked ToolExecutor." },
  { id: "process", label: "Result Processing", detail: "Loop & no-progress evaluation." },
  { id: "response", label: "Final Response", detail: "Persisted to SQLite & Console." },
];

const STAGE_INDEX: Record<string, number> = {
  queued: 0,
  initializing: 1,
  retrieving_memory: 2,
  building_context: 3,
  context_compaction: 3,
  planning: 4,
  connecting_provider: 5,
  generating_response: 5,
  executing: 5,
  tool_running: 6,
  tool_call: 6,
  tool_skipped: 6,
  processing_results: 7,
  evaluating_progress: 7,
  saving: 8,
  completed: 9,
};

function pinchDist(touches: React.TouchList): number {
  const dx = touches[0]!.clientX - touches[1]!.clientX;
  const dy = touches[0]!.clientY - touches[1]!.clientY;
  return Math.hypot(dx, dy);
}

export function LiveWorkflowCanvas({ agent, execState, liveStage }: LiveWorkflowCanvasProps) {
  const stage = (liveStage ?? execState?.current_phase ?? agent.latest_run_status ?? "idle").toLowerCase();
  const isFailed = stage === "failed" || stage === "timed_out" || stage === "cancelled";
  const activeIdx = STAGE_INDEX[stage] ?? (isFailed ? 5 : -1);

  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [fullscreen, setFullscreen] = useState(false);
  const [selectedNode, setSelectedNode] = useState<string>("core");

  const dragRef = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const pinchRef = useRef<{ dist: number; zoom: number } | null>(null);

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFullscreen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullscreen]);

  const clampZoom = (next: number) => Math.max(0.5, Math.min(2.4, Number(next.toFixed(2))));

  const handleWheel = (e: WheelEvent<HTMLDivElement>) => {
    if (!fullscreen && !e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    setZoom((z) => clampZoom(z + (e.deltaY < 0 ? 0.12 : -0.12)));
  };

  const handleTouchStart = (e: TouchEvent<HTMLDivElement>) => {
    if (e.touches.length === 2) {
      pinchRef.current = { dist: pinchDist(e.touches), zoom };
      dragRef.current = null;
    } else if (e.touches.length === 1) {
      dragRef.current = {
        x: e.touches[0]!.clientX,
        y: e.touches[0]!.clientY,
        px: pan.x,
        py: pan.y,
      };
    }
  };

  const handleTouchMove = (e: TouchEvent<HTMLDivElement>) => {
    if (e.touches.length === 2 && pinchRef.current) {
      const ratio = pinchDist(e.touches) / Math.max(1, pinchRef.current.dist);
      setZoom(clampZoom(pinchRef.current.zoom * ratio));
    } else if (e.touches.length === 1 && dragRef.current) {
      setPan({
        x: dragRef.current.px + (e.touches[0]!.clientX - dragRef.current.x),
        y: dragRef.current.py + (e.touches[0]!.clientY - dragRef.current.y),
      });
    }
  };

  const selectedMeta = PIPELINE_NODES.find((n) => n.id === selectedNode) ?? PIPELINE_NODES[0]!;

  return (
    <div className={`mermaid-viewer ${fullscreen ? "mermaid-fullscreen" : ""}`}>
      <div className="mermaid-toolbar">
        <div className="mermaid-toolbar-left">
          <span className="mermaid-label">LIVE PIPELINE</span>
          <StatusBadge
            label={stage}
            tone={isFailed ? "error" : stage === "completed" ? "ok" : stage === "idle" ? "muted" : "warning"}
          />
          <span className="mermaid-zoom-pct">{Math.round(zoom * 100)}%</span>
        </div>
        <div className="mermaid-toolbar-actions">
          <button
            type="button"
            className="mermaid-btn"
            aria-label="Zoom out workflow"
            title="Zoom out"
            onClick={() => setZoom((z) => clampZoom(z - 0.2))}
          >
            <ZoomOutIcon />
          </button>
          <button
            type="button"
            className="mermaid-btn"
            aria-label="Zoom in workflow"
            title="Zoom in"
            onClick={() => setZoom((z) => clampZoom(z + 0.2))}
          >
            <ZoomInIcon />
          </button>
          <button
            type="button"
            className="mermaid-btn"
            aria-label="Reset workflow view"
            title="Reset zoom & pan"
            onClick={() => {
              setZoom(1);
              setPan({ x: 0, y: 0 });
            }}
          >
            <RefreshIcon width="14" height="14" />
          </button>
          <button
            type="button"
            className="mermaid-btn"
            aria-label="Fit workflow"
            title="Fit pipeline"
            onClick={() => {
              setZoom(0.75);
              setPan({ x: 0, y: 0 });
            }}
          >
            <FitIcon />
          </button>
          <button
            type="button"
            className="mermaid-btn"
            aria-label={fullscreen ? "Exit fullscreen" : "Fullscreen workflow"}
            title={fullscreen ? "Exit fullscreen" : "Fullscreen"}
            onClick={() => setFullscreen((v) => !v)}
          >
            <MaximizeIcon />
          </button>
        </div>
      </div>

      <div
        className="mermaid-viewport"
        style={{ minHeight: fullscreen ? "70dvh" : "220px" }}
        onWheel={handleWheel}
        onPointerDown={(e) => {
          dragRef.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y };
        }}
        onPointerMove={(e) => {
          if (!dragRef.current || e.buttons !== 1) return;
          setPan({
            x: dragRef.current.px + (e.clientX - dragRef.current.x),
            y: dragRef.current.py + (e.clientY - dragRef.current.y),
          });
        }}
        onPointerUp={() => {
          dragRef.current = null;
        }}
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={() => {
          dragRef.current = null;
          pinchRef.current = null;
        }}
      >
        <div
          className="mermaid-stage"
          style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }}
        >
          <svg viewBox="0 0 1120 132" width="980" height="132" role="img" aria-label="Agent execution pipeline">
            <defs>
              <marker
                id="wf-arrow"
                viewBox="0 0 10 10"
                refX="8"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)" />
              </marker>
            </defs>
            {PIPELINE_NODES.map((node, idx) => {
              const x = 16 + idx * 122;
              const isDone = activeIdx > idx || stage === "completed";
              const isCurr = activeIdx === idx;
              const isSel = selectedNode === node.id;
              const stroke = isFailed && isCurr
                ? "var(--error-text)"
                : isCurr
                  ? "var(--accent)"
                  : isDone
                    ? "var(--success-text)"
                    : "var(--border-subtle)";
              const statusText = isFailed && isCurr
                ? "✕ failed"
                : isCurr
                  ? "● active"
                  : isDone
                    ? "✓ done"
                    : "○ ready";
              return (
                <g
                  key={node.id}
                  role="button"
                  tabIndex={0}
                  aria-label={`${node.label}: ${statusText}`}
                  aria-pressed={isSel}
                  className="wf-node"
                  onClick={() => setSelectedNode(node.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      setSelectedNode(node.id);
                    }
                  }}
                >
                  <title>{`${node.label} (${statusText})`}</title>
                  {idx > 0 ? (
                    <line
                      x1={x - 16}
                      y1="64"
                      x2={x - 2}
                      y2="64"
                      stroke={isDone || isCurr ? "var(--accent)" : "var(--border-subtle)"}
                      strokeWidth="2"
                      strokeDasharray={isCurr ? "4 3" : undefined}
                      markerEnd="url(#wf-arrow)"
                    />
                  ) : null}
                  <rect
                    x={x}
                    y="32"
                    width="106"
                    height="64"
                    rx="10"
                    fill={isSel ? "var(--fill-2)" : "var(--bg-surface)"}
                    stroke={stroke}
                    strokeWidth={isSel || isCurr ? "2.4" : "1.5"}
                  />
                  <text
                    x={x + 53}
                    y="58"
                    textAnchor="middle"
                    fill="var(--label)"
                    fontSize="11"
                    fontWeight="600"
                  >
                    {node.label}
                  </text>
                  <text
                    x={x + 53}
                    y="78"
                    textAnchor="middle"
                    fill={isDone || isCurr ? stroke : "var(--label-2)"}
                    fontSize="10"
                    fontWeight="500"
                  >
                    {statusText}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      </div>

      <div className="wf-node-detail">
        <div className="toolbar-row" style={{ gap: "8px" }}>
          <p className="row-title" style={{ margin: 0 }}>{selectedMeta.label}</p>
          <span className="muted-copy mono" style={{ fontSize: "var(--text-caption-1)" }}>
            Drag to pan · Pinch or Ctrl+wheel to zoom
          </span>
        </div>
        <p className="muted-copy" style={{ margin: "0.25rem 0 0" }}>
          {selectedMeta.detail}
          {selectedNode === "provider" ? ` (${agent.provider_name ?? "No provider"} · ${agent.model})` : ""}
          {selectedNode === "memory" && execState ? ` (${execState.memory_refs.length} retrieved, ${execState.saved_memory_refs.length} saved)` : ""}
          {selectedNode === "tools" && execState ? ` (${execState.tool_call_count} tool calls)` : ""}
          {selectedNode === "context" && execState?.context_metrics?.estimated_input_tokens
            ? ` (est. ${execState.context_metrics.estimated_input_tokens.toLocaleString()} / ${(execState.context_metrics.context_window ?? agent.context_window).toLocaleString()} tokens)`
            : ""}
        </p>
      </div>
    </div>
  );
}
