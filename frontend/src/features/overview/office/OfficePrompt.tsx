import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { CloseIcon, SendIcon, StopIcon } from "../../../components/ui/Icons";
import { StatusBadge } from "../../../components/ui/StatusBadge";
import { useToast } from "../../../components/ui/ToastProvider";
import type { FeedEntry, OfficeAgentView, ToolCall } from "./officeModel";
import { displayName } from "./scene/behaviour";
import { isOpenTask, outcomeOf, type OfficeTask } from "./useOfficeTasks";

const message = (error: unknown, fallback: string) => (error instanceof Error ? error.message : fallback);

interface PromptBarProps {
  views: readonly OfficeAgentView[];
  to: string;
  onTo: (agentId: string) => void;
  /** The recipient still works on a task from this bar. */
  working: boolean;
  onSend: (prompt: string) => Promise<void>;
  onStop: () => Promise<void>;
  /** Start typing at once: the person has just begun to talk to this agent. */
  focus?: boolean;
  onClose?: () => void;
}

export function PromptBar({ views, to, onTo, working, onSend, onStop, focus, onClose }: PromptBarProps) {
  const { notify } = useToast();
  const [prompt, setPrompt] = useState("");
  const [pending, setPending] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (focus) field.current?.focus();
  }, [focus]);
  const name = displayName(views.find((v) => v.agent.agent_id === to)?.agent.name ?? "an agent");

  const act = async (work: () => Promise<void>, fallback: string) => {
    if (pending) return;
    setPending(true);
    try {
      await work();
    } catch (error) {
      notify(message(error, fallback), "error");
    } finally {
      setPending(false);
    }
  };
  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const task = prompt.trim();
    if (!task || working) return;
    void act(async () => {
      await onSend(task);
      setPrompt("");
    }, "Could not send the task.");
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
    e.preventDefault();
    submit();
  };

  return (
    <form className="hq-prompt" onSubmit={submit}>
      {onClose ? (
        <button type="button" className="hq-btn" aria-label="End conversation" onClick={onClose}>
          <CloseIcon />
        </button>
      ) : (
        <select aria-label="Give the task to" value={to} onChange={(e) => onTo(e.target.value)}>
          {views.map((v) => (
            <option key={v.agent.agent_id} value={v.agent.agent_id}>
              {displayName(v.agent.name)}
            </option>
          ))}
        </select>
      )}
      <textarea
        ref={field}
        rows={1}
        aria-label={`Task for ${name}`}
        placeholder={working ? "Working…" : onClose ? "Say something…" : "Give a task…"}
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        onKeyDown={onKeyDown}
      />
      {working ? (
        <button type="button" className="hq-btn hq-send" aria-label={`Stop ${name}`} disabled={pending} onClick={() => void act(onStop, "Could not stop the run.")}>
          <StopIcon />
        </button>
      ) : (
        <button type="submit" className="hq-btn hq-send" aria-label="Send task" disabled={pending || !prompt.trim()}>
          <SendIcon />
        </button>
      )}
    </form>
  );
}

const STATUS = {
  queued: ["Queued", "warning"],
  running: ["Working", "warning"],
  completed: ["Completed", "ok"],
  failed: ["Failed", "error"],
  timed_out: ["Timed Out", "error"],
  cancelled: ["Cancelled", "muted"],
} as const;

interface TaskPanelProps {
  task: OfficeTask;
  views: readonly OfficeAgentView[];
  steps: readonly FeedEntry[];
  calls: readonly ToolCall[];
  onNavigate?: (path: string) => void;
}

export function TaskPanel({ task, views, steps, calls, onNavigate }: TaskPanelProps) {
  const [label, tone] = STATUS[task.run.status];
  const names = new Map(views.map((v) => [v.agent.agent_id, displayName(v.agent.name)]));
  const outcome = outcomeOf(task);
  return (
    <div className="grouped-card section-card">
      <div className="toolbar-row">
        <div className="office-panel-title">
          <h3 className="card-heading">Task for {names.get(task.agentId) ?? "an agent"}</h3>
          <p className="muted-copy hq-asked">{task.prompt}</p>
        </div>
      </div>
      <div className="toolbar-row">
        <StatusBadge label={label} tone={tone} />
        <span className="muted-copy">
          {calls.length} tool {calls.length === 1 ? "call" : "calls"}
          {task.run.total_tokens !== null ? ` · ${task.run.total_tokens.toLocaleString()} tokens` : ""}
        </span>
      </div>
      {outcome ? <p className="hq-answer">{outcome}</p> : null}
      {steps.length > 0 ? (
        <ul className="office-feed" aria-label="Steps of this task">
          {steps.map((s) => (
            <li key={s.id} className={`office-feed-row office-feed-${s.tone}`}>
              <time dateTime={s.at} className="mono">
                {new Date(s.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
              </time>
              <span>
                {s.agentId && s.agentId !== task.agentId ? <strong>{names.get(s.agentId) ?? "Teammate"}: </strong> : null}
                {s.text}
              </span>
            </li>
          ))}
        </ul>
      ) : isOpenTask(task) ? (
        <p className="muted-copy">Waiting for the first step…</p>
      ) : null}
      {onNavigate ? (
        <div className="action-group">
          <button type="button" className="btn btn-secondary btn-compact" onClick={() => onNavigate(`/agents/${task.agentId}/console`)}>
            Open Console
          </button>
        </div>
      ) : null}
    </div>
  );
}
