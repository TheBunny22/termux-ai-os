import { useEffect, useState } from "react";
import {
  FitIcon,
  MaximizeIcon,
  PlayIcon,
  RefreshIcon,
  SearchIcon,
  StopIcon,
  ZoomInIcon,
  ZoomOutIcon,
} from "../../../components/ui/Icons";
import { StatusBadge } from "../../../components/ui/StatusBadge";
import type { WsConnectionStatus } from "../../../api/ws";
import type { RackState } from "./officeArt";
import { ActivityFeed, AgentPanel, ApprovalsPanel, ProvidersPanel, ToolsPanel } from "./OfficePanels";
import {
  APPROVALS_ROOM,
  OfficeScene,
  PROVIDERS_ROOM,
  TOOLS_ROOM,
  type RoomKey,
} from "./OfficeScene";
import {
  clampZoom,
  DEPARTMENTS,
  isBusy,
  STATIONS,
  stationOf,
  type DepartmentId,
  type OfficeAgentView,
  type StationId,
} from "./officeModel";
import type { OfficeData } from "./useOfficeLive";

interface OfficeFlatProps {
  data: OfficeData;
  views: OfficeAgentView[];
  connection: WsConnectionStatus;
  onNavigate?: (path: string) => void;
  /** Shown when this phone can also draw the 3D office. */
  onLeave?: () => void;
}

const FOCUS_ZOOM = 1.8;

/** The simple drawing of the office, for devices without 3D graphics and for saving battery. */
export function OfficeFlat({ data, views, connection, onNavigate, onLeave }: OfficeFlatProps) {
  const { live, approvals, tools, providers } = data;
  const [selected, setSelected] = useState<RoomKey>("");
  const [filter, setFilter] = useState("");
  const [zoom, setZoom] = useState(1);
  const [resetCount, setResetCount] = useState(0);
  const [focusCount, setFocusCount] = useState(0);
  const [fullscreen, setFullscreen] = useState(false);
  const [animate, setAnimate] = useState(true);
  const [showLabels, setShowLabels] = useState(true);
  const [showLinks, setShowLinks] = useState(true);
  const [showFeed, setShowFeed] = useState(true);

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setZoom(1);
      setFullscreen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [fullscreen]);

  const activeTools = new Set(
    views.filter((v) => v.tool && v.activity !== "approval").map((v) => v.tool!),
  );
  const sourceOf = new Map((tools ?? []).map((t) => [t.name, t.source_type]));
  const stations = (Object.keys(STATIONS) as StationId[])
    .filter((id) => (tools ?? []).some((t) => stationOf(t.name, t.source_type) === id))
    .map((id) => ({
      id,
      active: [...activeTools].some((name) => stationOf(name, sourceOf.get(name)) === id),
    }));
  const racks = (providers ?? []).map((p) => ({
    id: p.id,
    state: (views.some((v) => v.usesProvider && v.agent.provider_id === p.id)
      ? "active"
      : !p.enabled || p.lastTestStatus === "error"
        ? "problem"
        : "ready") as RackState,
  }));

  const departments = [...new Set(views.map((v) => v.department))];
  const matches = (key: RoomKey): boolean => {
    if (!filter) return true;
    const view = views.find((v) => v.agent.agent_id === key);
    if (filter === "busy") return view ? isBusy(view.activity) : key === APPROVALS_ROOM && approvals.length > 0;
    if (filter === "tools") return view ? view.tool !== null : key === TOOLS_ROOM;
    if (filter === "providers") return view ? view.usesProvider : key === PROVIDERS_ROOM;
    return view?.department === filter;
  };

  const room = selected || views[0]?.agent.agent_id || APPROVALS_ROOM;
  const selectedView = views.find((v) => v.agent.agent_id === room) ?? (room.startsWith("room:") ? null : views[0]);
  const shownRoom = selectedView ? selectedView.agent.agent_id : room;
  const busyCount = views.filter((v) => isBusy(v.activity)).length;

  const reset = () => {
    setZoom(1);
    setResetCount((n) => n + 1);
  };
  const review = () => {
    if (fullscreen) setZoom(1);
    setFullscreen(false);
    // The banner at the top of every page is the one place where approvals are answered.
    window.setTimeout(() => {
      document.querySelector(".approval-banner")?.scrollIntoView({ block: "center" });
    }, 0);
  };

  return (
    <>
        <div className={`mermaid-viewer ${fullscreen ? "mermaid-fullscreen office-fullscreen" : ""}`}>
          <div className="mermaid-toolbar">
            <div className="mermaid-toolbar-left">
              <StatusBadge
                label={connection === "connected" ? "Live" : connection === "disconnected" ? "Not Live" : "Reconnecting"}
                tone={connection === "connected" ? "ok" : connection === "disconnected" ? "muted" : "warning"}
              />
              <span className="mermaid-label">
                {busyCount} of {views.length} working
              </span>
            </div>
            <div className="office-tools" role="toolbar" aria-label="Office view">
              <button type="button" className="mermaid-btn office-btn" aria-label="Zoom out office" onClick={() => setZoom((z) => clampZoom(z - 0.25))}>
                <ZoomOutIcon />
              </button>
              <button type="button" className="mermaid-btn office-btn" aria-label="Zoom in office" onClick={() => setZoom((z) => clampZoom(z + 0.25))}>
                <ZoomInIcon />
              </button>
              <button
                type="button"
                className="mermaid-btn office-btn"
                aria-label="Focus selected room"
                onClick={() => {
                  setZoom(FOCUS_ZOOM);
                  setFocusCount((n) => n + 1);
                }}
              >
                <SearchIcon />
              </button>
              <button type="button" className="mermaid-btn office-btn" aria-label={fullscreen ? "Show whole office" : "Reset office view"} onClick={reset}>
                {fullscreen ? <FitIcon /> : <RefreshIcon />}
              </button>
              <button type="button" className="mermaid-btn office-btn" aria-label={animate ? "Pause animations" : "Play animations"} onClick={() => setAnimate((v) => !v)}>
                {animate ? <StopIcon /> : <PlayIcon />}
              </button>
              <button type="button" className="mermaid-btn office-btn" aria-label={fullscreen ? "Exit fullscreen office" : "Fullscreen office"} onClick={() => {
                  setZoom(1);
                  setResetCount(0);
                  setFullscreen((v) => !v);
                }}>
                <MaximizeIcon />
              </button>
            </div>
          </div>
          <div className="office-options">
            <select className="input office-filter" aria-label="Highlight rooms" value={filter} onChange={(e) => setFilter(e.target.value)}>
              <option value="">Whole office</option>
              <option value="busy">Working now</option>
              <option value="tools">Using tools</option>
              <option value="providers">Waiting for a model</option>
              {departments.map((id: DepartmentId) => (
                <option key={id} value={id}>
                  {DEPARTMENTS[id].name}
                </option>
              ))}
            </select>
            <label className="office-check">
              <input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} />
              Labels
            </label>
            <label className="office-check">
              <input type="checkbox" checked={showLinks} onChange={(e) => setShowLinks(e.target.checked)} />
              Connections
            </label>
            {onLeave ? (
              <button type="button" className="btn btn-secondary btn-compact" onClick={onLeave}>
                Show in 3D
              </button>
            ) : null}
            <label className="office-check">
              <input type="checkbox" checked={showFeed} onChange={(e) => setShowFeed(e.target.checked)} />
              Activity
            </label>
          </div>
          <OfficeScene
            views={views}
            stations={stations}
            racks={racks}
            handoffs={live.handoffs}
            approvalCount={approvals.length}
            selected={shownRoom}
            onSelect={setSelected}
            dimmed={(key) => !matches(key)}
            showLabels={showLabels}
            showLinks={showLinks}
            animate={animate}
            fullscreen={fullscreen}
            zoom={zoom}
            onZoom={setZoom}
            resetCount={resetCount}
            focusCount={focusCount}
          />
        </div>
        <div className="office-panels">
          {selectedView ? (
            <AgentPanel
              key={selectedView.agent.agent_id}
              view={selectedView}
              recent={live.feed.filter((e) => e.agentId === selectedView.agent.agent_id)}
              onNavigate={onNavigate}
            />
          ) : room === TOOLS_ROOM ? (
            <ToolsPanel tools={tools ?? []} uses={live.toolUses} views={views} active={activeTools} />
          ) : room === PROVIDERS_ROOM ? (
            <ProvidersPanel providers={providers ?? []} views={views} onNavigate={onNavigate} />
          ) : (
            <ApprovalsPanel approvals={approvals} onReview={review} />
          )}
          {showFeed ? <ActivityFeed feed={live.feed} views={views} /> : null}
        </div>
    </>
  );
}
