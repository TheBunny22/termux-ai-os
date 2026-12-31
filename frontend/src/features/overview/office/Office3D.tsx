import { AnimatePresence, domAnimation, LazyMotion, m, MotionConfig } from "motion/react";
import { Component, lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Vector3 } from "three";
import type { WsConnectionStatus } from "../../../api/ws";
import {
  ClockIcon, CloseIcon, FitIcon, HistoryIcon, MaximizeIcon, PlayIcon, SettingsIcon, ZoomInIcon, ZoomOutIcon,
} from "../../../components/ui/Icons";
import { agentFileUrl, agentSetupApi } from "../../../api/modules/agentSetup";
import { VideoWidget, isVideoFilename } from "../../../components/ui/VideoWidget";
import { StatusBadge } from "../../../components/ui/StatusBadge";
import { ActivityFeed, AgentPanel, ApprovalsPanel, ProvidersPanel, ToolsPanel } from "./OfficePanels";
import { ACTIVITY_META, callText, DEPARTMENTS, isBusy, isOpenCall, STATIONS, stationOf, type OfficeAgentView, type StationId } from "./officeModel";
import { DETAILS, useNight, wantsStillness, type Detail } from "./officeSettings";
import { OfficeStick } from "./OfficeStick";
import { displayName } from "./scene/behaviour";
import type { StickState } from "./scene/Visitor";
import type { CameraOrder, RackView, StationView } from "./scene/OfficeWorld";
import { PromptBar, TaskPanel } from "./OfficePrompt";
import type { OfficeData } from "./useOfficeLive";
import { belongsTo, isOpenTask, outcomeOf, useOfficeTasks } from "./useOfficeTasks";

const OfficeWorld = lazy(() => import("./scene/OfficeWorld"));

class Guard extends Component<{ onBroken: () => void; children: ReactNode }, { broken: boolean }> {
  override state = { broken: false };
  static getDerivedStateFromError() {
    return { broken: true };
  }
  override componentDidCatch() {
    this.props.onBroken();
  }
  override render() {
    return this.state.broken ? null : this.props.children;
  }
}

interface Office3DProps {
  data: OfficeData;
  views: OfficeAgentView[];
  connection: WsConnectionStatus;
  detail: Exclude<Detail, "flat">;
  onDetail: (detail: Detail) => void;
  onBroken: () => void;
  onNavigate?: (path: string) => void;
}

const TOOLS = "room:tools";
const PROVIDERS = "room:providers";
const APPROVALS = "room:approvals";
const FEED = "feed";
const TASK = "task:";
const SPRING = { type: "spring", stiffness: 380, damping: 38 } as const;

export function Office3D({ data, views, connection, detail, onDetail, onBroken, onNavigate }: Office3DProps) {
  const { live, approvals, tools, providers } = data;
  const night = useNight();
  const [selected, setSelected] = useState("");
  const [lit, setLit] = useState("");
  const [fullscreen, setFullscreen] = useState(false);
  const [moving, setMoving] = useState(() => !wantsStillness());
  const [showTags, setShowTags] = useState(true);
  const [showLinks, setShowLinks] = useState(true);
  const [menu, setMenu] = useState(false);
  const [ready, setReady] = useState(false);
  const [order, setOrder] = useState<CameraOrder>({ n: 0, to: "all" });
  const [anchors] = useState(() => new Map<string, Vector3>());
  const [played] = useState(() => new Set<string>());
  const { tasks, parents, send, stop } = useOfficeTasks();
  const [to, setTo] = useState("");
  /** Agent whose task the camera follows; empty when the person looks around. */
  const [followed, setFollowed] = useState("");
  /** Walking through the office with a character of one's own. */
  const [walk, setWalk] = useState(false);
  const [firstPerson, setFirstPerson] = useState(false);
  const [near, setNear] = useState("");
  const [talk, setTalk] = useState("");
  const stick = useRef<StickState>({ x: 0, y: 0 });
  const wasFull = useRef(false);
  const tags = useRef<HTMLDivElement>(null);

  const go = useCallback((to: string) => setOrder((o) => ({ n: o.n + 1, to })), []);
  const choose = useCallback(
    (key: string) => {
      setMenu(false);
      if (walk && key && !key.startsWith(TASK) && key !== FEED) {
        // While walking, a tap on somebody or something means: go there.
        setTalk("");
        go(key === APPROVALS ? "approval" : key);
        return;
      }
      setSelected(key);
      if (key.startsWith(TASK) || walk) return;
      if (key) setFollowed("");
      if (key && !key.startsWith("room:") && key !== FEED) {
        setTo(key);
        go(key);
      }
      if (key === TOOLS || key === PROVIDERS) go("infrastructure");
      if (key === APPROVALS) go("approval");
    },
    [go, walk],
  );
  const startWalk = () => {
    wasFull.current = fullscreen;
    setFullscreen(true);
    setSelected("");
    setMenu(false);
    setFollowed("");
    setWalk(true);
  };
  const stopWalk = useCallback(() => {
    stick.current = { x: 0, y: 0 };
    setWalk(false);
    setNear("");
    setTalk("");
    setSelected("");
    setFullscreen(wasFull.current);
  }, []);
  const onNear = useCallback((key: string) => {
    setNear(key);
    // Walking away ends the conversation; the task itself goes on.
    setTalk((t) => (t && t !== key ? "" : t));
  }, []);
  const interact = useCallback(() => {
    if (!near) return;
    if (near.startsWith("room:")) setSelected(near);
    else {
      setSelected("");
      setTo(near);
      setTalk(near);
    }
  }, [near]);

  useEffect(() => {
    if (!fullscreen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (talk) setTalk("");
        else if (selected) setSelected("");
        else if (walk) stopWalk();
        else setFullscreen(false);
      } else if (walk && e.code === "KeyE" && !e.repeat && !(e.target instanceof HTMLElement && e.target.closest("input, textarea, select"))) {
        e.preventDefault();
        interact();
      }
    };
    const before = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = before;
      window.removeEventListener("keydown", onKey);
    };
  }, [fullscreen, walk, talk, selected, stopWalk, interact]);

  const activeTools = useMemo(
    () => new Set(views.filter((v) => v.tool && v.activity !== "approval").map((v) => v.tool!)),
    [views],
  );
  const stations = useMemo<StationView[]>(
    () =>
      (Object.keys(STATIONS) as StationId[])
        .map((id) => {
          const names = (tools ?? []).filter((t) => t.enabled && stationOf(t.name, t.source_type) === id).map((t) => t.name);
          const past = live.calls.filter((c) => !isOpenCall(c) && names.includes(c.tool)).at(-1);
          return { id, tools: names, active: names.find((n) => activeTools.has(n)) ?? null, last: past ? callText(past) : null };
        })
        .filter((s) => s.tools.length > 0),
    [tools, activeTools, live.calls],
  );
  const racks = useMemo<RackView[]>(
    () =>
      (providers ?? []).map((p) => {
        const open = views.filter((v) => v.usesProvider && v.agent.provider_id === p.id);
        const [status, color] = open.length
          ? [open[0]!.model.split("/").pop()!, "#5b9bff"]
          : !p.enabled
            ? ["Disabled", "#8b98ab"]
            : p.lastTestStatus === "error"
              ? ["Last test failed", "#ff6b6b"]
              : p.lastTestStatus === "ok"
                ? ["Ready", "#3ddc97"]
                : ["Untested", "#ffb648"];
        return { id: p.id, name: p.name, status, color, active: open.length > 0 };
      }),
    [providers, views],
  );

  const busy = views.filter((v) => isBusy(v.activity)).length;
  const departments = [...new Set(views.map((v) => v.department))];
  const view = views.find((v) => v.agent.agent_id === selected);
  const last = live.feed[0];
  const who = last ? views.find((v) => v.agent.agent_id === last.agentId) : undefined;
  const roomTags = [
    { key: APPROVALS, name: approvals.length ? `${approvals.length} to approve` : "Approvals", label: `Approval desk, ${approvals.length} waiting`, busy: approvals.length > 0 },
    { key: TOOLS, name: "Tools", label: `Tool room, ${stations.filter((s) => s.active).length} stations in use`, busy: activeTools.size > 0 },
    { key: PROVIDERS, name: "AI models", label: `AI providers, ${racks.filter((r) => r.active).length} in use`, busy: racks.some((r) => r.active) },
  ].filter((r) => r.key === APPROVALS || (r.key === TOOLS ? stations.length : racks.length));

  const recipient = views.find((v) => v.agent.agent_id === to)?.agent.agent_id ?? views[0]?.agent.agent_id ?? "";
  const give = async (prompt: string) => {
    await send(recipient, prompt);
    setTo(recipient);
    setMenu(false);
    setSelected("");
    if (!walk) setFollowed(recipient);
  };
  const stepsOf = (agentId: string) => {
    const task = tasks[agentId];
    return task ? live.feed.filter((f) => belongsTo(task, f.runId, parents)) : [];
  };

  // The camera goes where the followed task is really being worked on.
  const following = followed ? tasks[followed] : undefined;
  const callsOf = (agentId: string) => {
    const task = tasks[agentId];
    return task ? live.calls.filter((c) => belongsTo(task, c.runId, parents)) : [];
  };
  const call = following ? callsOf(followed).at(-1) : undefined;
  let scene = followed;
  if (following && call && isOpenTask(following)) {
    if (call.status === "waiting") scene = "approval";
    else if (call.tool !== "agent_delegate" || !isOpenCall(call)) scene = `${call.agentId}@${stations.find((s) => s.tools.includes(call.tool))?.id ?? stationOf(call.tool)}`;
    const mate = live.handoffs.find((h) => h.status === "active" && belongsTo(following, h.leadRunId, parents));
    const there = mate && views.find((v) => v.agent.slug === mate.toSlug);
    if (there && (call.tool === "agent_delegate" || call.runId !== mate.id)) scene = there.agent.agent_id;
  }
  const shownScene = useRef("");
  useEffect(() => {
    if (scene && scene !== shownScene.current && !walk) go(scene);
    shownScene.current = scene;
  }, [scene, go, walk]);
  const release = useCallback(() => setFollowed(""), []);

  const nearView = views.find((v) => v.agent.agent_id === near);
  const nearText = nearView
    ? `Talk to ${displayName(nearView.agent.name)}`
    : near === TOOLS ? "Look at the tools" : near === PROVIDERS ? "Look at the AI models" : "Open the approval desk";

  const review = () => {
    if (walk) stopWalk();
    setFullscreen(false);
    // The banner at the top of every page is the one place where approvals are answered.
    window.setTimeout(() => {
      document.querySelector(".approval-banner")?.scrollIntoView({ block: "center" });
    }, 0);
  };

  const panel = view ? (
    <AgentPanel view={view} recent={live.feed.filter((e) => e.agentId === view.agent.agent_id)} onNavigate={onNavigate} />
  ) : selected === TOOLS ? (
    <ToolsPanel tools={tools ?? []} uses={live.toolUses} views={views} active={activeTools} />
  ) : selected === PROVIDERS ? (
    <ProvidersPanel providers={providers ?? []} views={views} onNavigate={onNavigate} />
  ) : selected === APPROVALS ? (
    <ApprovalsPanel approvals={approvals} onReview={review} />
  ) : selected.startsWith(TASK) && tasks[selected.slice(TASK.length)] ? (
    <TaskPanel
      task={tasks[selected.slice(TASK.length)]!} views={views} steps={stepsOf(selected.slice(TASK.length))}
      calls={callsOf(selected.slice(TASK.length))} onNavigate={onNavigate}
    />
  ) : selected === FEED ? (
    <ActivityFeed feed={live.feed} views={views} />
  ) : null;

  const [showVideos, setShowVideos] = useState(false);
  const [videoItems, setVideoItems] = useState<Array<{ key: string; name: string; src: string; dl: string }>>([]);
  const [videosLoading, setVideosLoading] = useState(false);
  const [activeVideoKey, setActiveVideoKey] = useState<string>("");

  const openVideos = useCallback(async () => {
    setShowVideos(true);
    setVideosLoading(true);
    try {
      const found: Array<{ key: string; name: string; src: string; dl: string }> = [];
      for (const v of views) {
        try {
          const files = await agentSetupApi.listFiles(v.agent.agent_id);
          for (const f of files) {
            if (isVideoFilename(f.path)) {
              const dl = agentFileUrl(v.agent.agent_id, f.path);
              found.push({
                key: `${v.agent.agent_id}:${f.path}`,
                name: `${displayName(v.agent.name)} · ${f.path}`,
                src: `${dl}&inline=1`,
                dl,
              });
            }
          }
        } catch {
          // Ignore agents whose file listing fails.
        }
      }
      setVideoItems(found);
      if (found[0]) setActiveVideoKey((prev) => prev || found[0]!.key);
    } finally {
      setVideosLoading(false);
    }
  }, [views]);

  const activeVideo = videoItems.find((item) => item.key === activeVideoKey) ?? videoItems[0] ?? null;

  return (
    <LazyMotion features={domAnimation} strict>
      <MotionConfig reducedMotion="user">
        <div className={`hq ${fullscreen ? "hq-full" : ""} ${walk ? "hq-walking" : ""}`}>
          <Guard onBroken={onBroken}>
            <Suspense fallback={null}>
              <OfficeWorld
                views={views} stations={stations} racks={racks} handoffs={live.handoffs} feed={live.feed} calls={live.calls} played={played} onCameraTouch={release}
                live={connection === "connected"} waiting={approvals.length} selected={selected} lit={lit} onSelect={choose}
                moving={moving} quality={detail} night={night} showLinks={showLinks} fullscreen={fullscreen}
                covered={panel ? 0.5 : 0} camera={order} anchors={anchors} tags={tags} onReady={() => setReady(true)}
                walk={walk} firstPerson={firstPerson} stick={stick} talk={talk} onNear={onNear}
              />
            </Suspense>
          </Guard>
          <AnimatePresence>
            {ready ? null : (
              <m.div key="wait" className="hq-loading" role="status" exit={{ opacity: 0 }} transition={{ duration: 0.4 }}>
                Opening the office…
              </m.div>
            )}
          </AnimatePresence>

          <div ref={tags} className={`hq-tags ${showTags ? "" : "hq-tags-off"}`}>
            {views.map((v) => {
              const meta = ACTIVITY_META[v.activity];
              const works = isBusy(v.activity);
              const fits = !lit || lit === v.department || (lit === "busy" && works);
              return (
                <button
                  key={v.agent.agent_id}
                  type="button"
                  data-anchor={v.agent.agent_id}
                  data-rank={selected === v.agent.agent_id ? 9 : works ? 5 : 2}
                  className={`hq-tag hq-tone-${v.activity === "idle" ? "muted" : meta.tone} ${fits ? "" : "hq-tag-faded"}`}
                  aria-label={[v.agent.name, DEPARTMENTS[v.department].name, meta.label, v.tool].filter(Boolean).join(", ")}
                  onClick={() => choose(v.agent.agent_id)}
                >
                  <i aria-hidden="true" />
                  <b>{displayName(v.agent.name)}</b>
                  {v.activity === "idle" ? null : <span>{meta.label}</span>}
                </button>
              );
            })}
            {Object.values(tasks).map((task) => {
              const step = stepsOf(task.agentId)[0];
              const outcome = outcomeOf(task);
              if (selected.startsWith(TASK)) return null;
              return (
                <button key={`say-${task.agentId}`} type="button" data-anchor={task.agentId} data-bubble="1" className="hq-say" onClick={() => choose(TASK + task.agentId)}>
                  <span>{outcome ?? step?.text ?? "Sending the task…"}</span>
                  {outcome ? <b>Read more</b> : null}
                </button>
              );
            })}
            {roomTags.map((r) => (
              <button
                key={r.key}
                type="button"
                data-anchor={r.key}
                data-rank={r.key === APPROVALS && r.busy ? 8 : 1}
                className={`hq-tag hq-tag-room ${!r.busy ? "" : r.key === APPROVALS ? "hq-tone-warning" : "hq-tag-active"}`}
                aria-label={r.label}
                onClick={() => choose(r.key)}
              >
                <b>{r.name}</b>
              </button>
            ))}
          </div>

          <div className="hq-top">
            <StatusBadge
              label={connection === "connected" ? "Live" : connection === "disconnected" ? "Not Live" : "Reconnecting"}
              tone={connection === "connected" ? "ok" : connection === "disconnected" ? "muted" : "warning"}
            />
            <span className="hq-count">
              <strong>{busy}</strong> of {views.length} working
            </span>
            <span className="hq-count hq-wide">
              <strong>{activeTools.size}</strong> of {(tools ?? []).length} tools in use
            </span>
            <span className="hq-count hq-wide">
              <strong>{(providers ?? []).length}</strong> providers
            </span>
          </div>

          <div className="hq-side" role="toolbar" aria-label="Office view" aria-orientation="vertical">
            {walk ? (
              <>
                <button type="button" className="hq-btn" aria-label="Stop walking" onClick={stopWalk}>
                  <CloseIcon />
                </button>
                <button type="button" className="hq-btn" aria-label={firstPerson ? "See yourself from behind" : "See through your own eyes"} onClick={() => setFirstPerson((v) => !v)}>
                  {firstPerson ? <ZoomOutIcon /> : <ZoomInIcon />}
                </button>
              </>
            ) : (
              <>
            <button type="button" className="hq-btn" aria-label={fullscreen ? "Exit fullscreen office" : "Fullscreen office"} onClick={() => setFullscreen((v) => !v)}>
              <MaximizeIcon />
            </button>
            <button type="button" className="hq-btn" aria-label="Show whole office" onClick={() => { setSelected(""); setFollowed(""); go("all"); }}>
              <FitIcon />
            </button>
            <button type="button" className="hq-btn hq-zoom" aria-label="Zoom in office" onClick={() => go("in")}>
              <ZoomInIcon />
            </button>
            <button type="button" className="hq-btn hq-zoom" aria-label="Zoom out office" onClick={() => go("out")}>
              <ZoomOutIcon />
            </button>
              </>
            )}
            <button type="button" className="hq-btn" aria-label="Office options" aria-expanded={menu} onClick={() => setMenu((v) => !v)}>
              <SettingsIcon />
            </button>
          </div>

          <AnimatePresence>
            {menu ? (
              <m.div key="menu" className="hq-menu" initial={{ opacity: 0, x: 12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: 12 }} transition={{ duration: 0.16 }}>
                <label>
                  Point out
                  <select
                    className="input"
                    value={lit}
                    onChange={(e) => {
                      setLit(e.target.value);
                      go(e.target.value && e.target.value !== "busy" ? e.target.value : "all");
                    }}
                  >
                    <option value="">Everyone</option>
                    <option value="busy">Working now</option>
                    {departments.map((id) => (
                      <option key={id} value={id}>
                        {DEPARTMENTS[id].name}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Picture quality
                  <select className="input" value={detail} onChange={(e) => onDetail(e.target.value as Detail)}>
                    {(Object.keys(DETAILS) as Detail[]).map((id) => (
                      <option key={id} value={id}>
                        {DETAILS[id]}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="office-check">
                  <input type="checkbox" checked={moving} onChange={(e) => setMoving(e.target.checked)} />
                  Animations
                </label>
                <label className="office-check">
                  <input type="checkbox" checked={showTags} onChange={(e) => setShowTags(e.target.checked)} />
                  Name tags
                </label>
                <label className="office-check">
                  <input type="checkbox" checked={showLinks} onChange={(e) => setShowLinks(e.target.checked)} />
                  Connections
                </label>
              </m.div>
            ) : null}
          </AnimatePresence>

          <AnimatePresence>
            {approvals.length > 0 && !panel && !talk ? (
              <m.button key="ask" type="button" className="hq-ask" initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={SPRING} onClick={() => choose(APPROVALS)}>
                <ClockIcon />
                {approvals[0]!.agent_name.length > 28 ? "An agent" : displayName(approvals[0]!.agent_name)} needs your approval
              </m.button>
            ) : null}
          </AnimatePresence>

          {walk ? (
            <>
              {talk || panel ? null : <OfficeStick stick={stick} />}
              {near && !talk && !panel ? (
                <button type="button" className="hq-act" onClick={interact}>
                  {nearText}
                </button>
              ) : null}
              <p className="hq-hint">Stick or W A S D: walk. Drag: look around. Tap someone: go to them.</p>
            </>
          ) : (
            <div style={{ display: "flex", gap: 8 }}>
              <button type="button" className="hq-walk" onClick={startWalk}>
                <PlayIcon />
                Walk around
              </button>
              <button type="button" className="hq-walk" onClick={() => void openVideos()}>
                <PlayIcon />
                Videos
              </button>
            </div>
          )}

          {showVideos ? (
            <div
              className="hq-panel"
              role="dialog"
              aria-label="Workspace videos"
              style={{ maxWidth: 460, zIndex: 40 }}
            >
              <button
                type="button"
                className="hq-btn hq-close"
                aria-label="Close videos"
                onClick={() => setShowVideos(false)}
              >
                <CloseIcon />
              </button>
              <h3 style={{ margin: "0 0 8px" }}>Workspace Videos</h3>
              {videosLoading ? (
                <p className="text-muted-sm">Loading videos…</p>
              ) : !activeVideo ? (
                <p className="text-muted-sm">No .mp4 / .webm / .mov files found in agent workspaces.</p>
              ) : (
                <>
                  {videoItems.length > 1 ? (
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
                      {videoItems.map((item) => (
                        <button
                          key={item.key}
                          type="button"
                          className={
                            item.key === activeVideo.key
                              ? "btn btn-primary btn-compact"
                              : "btn btn-secondary btn-compact"
                          }
                          onClick={() => setActiveVideoKey(item.key)}
                        >
                          {item.name}
                        </button>
                      ))}
                    </div>
                  ) : null}
                  <VideoWidget
                    src={activeVideo.src}
                    downloadUrl={activeVideo.dl}
                    title={activeVideo.name}
                  />
                </>
              )}
            </div>
          ) : null}

          {panel || walk ? null : (
            <button type="button" className="hq-latest" aria-label="Open office activity" onClick={() => choose(FEED)}>
              <HistoryIcon />
              <AnimatePresence mode="wait" initial={false}>
                <m.span key={last?.id ?? "none"} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }} transition={{ duration: 0.14 }}>
                  {last ? (
                    <>
                      {who ? <b>{displayName(who.agent.name)}: </b> : null}
                      {last.text}
                    </>
                  ) : (
                    "No activity yet"
                  )}
                </m.span>
              </AnimatePresence>
            </button>
          )}

          {walk && !talk ? null : (<PromptBar
            key={talk} focus={Boolean(talk)} onClose={talk ? () => setTalk("") : undefined}
            views={talk ? views.filter((v) => v.agent.agent_id === talk) : views} to={recipient} onTo={setTo} working={Boolean(tasks[recipient] && isOpenTask(tasks[recipient]))}
            onSend={give} onStop={() => stop(recipient)}
          />)}

          <AnimatePresence>
            {panel ? (
              <m.div key="panel" className="hq-panel" initial={{ opacity: 0, y: 40 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 40 }} transition={SPRING}>
                <button type="button" className="hq-btn hq-close" aria-label="Close details" onClick={() => setSelected("")}>
                  <CloseIcon />
                </button>
                <AnimatePresence mode="wait" initial={false}>
                  <m.div key={selected} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.12 }}>
                    {panel}
                  </m.div>
                </AnimatePresence>
              </m.div>
            ) : null}
          </AnimatePresence>
        </div>
      </MotionConfig>
    </LazyMotion>
  );
}
