import { useMemo, useState } from "react";
import {
  AlertCircleIcon,
  CheckCircleIcon,
  ChevronDownIcon,
  ClockIcon,
  MinusCircleIcon,
} from "../../components/ui/Icons";
import { formatRelativeTime } from "../../utils/format";

export interface ActivityEntry {
  id: string;
  stage: string;
  message: string;
  level: "info" | "warning" | "error";
  timestamp: string;
  toolName?: string | null;
  durationMs?: number | null;
  errorCode?: string | null;
}

interface ActivityGroup {
  key: string;
  label: string;
  status: "running" | "ok" | "warning" | "error" | "skipped";
  count: number;
  failedCount: number;
  skippedCount: number;
  totalDurationMs: number;
  latestTimestamp: string;
  entries: ActivityEntry[];
}

interface ActivityTimelineProps {
  currentStage: string | null;
  currentMessage: string | null;
  isActive: boolean;
  entries: ActivityEntry[];
  replayGap?: boolean;
}

const STAGE_LABELS: Record<string, string> = {
  queued: "Queued",
  initializing: "Starting",
  connecting_provider: "Connecting",
  tool_running: "Using tools",
  waiting_approval: "Waiting for your approval",
  tool_skipped: "Tool skipped",
  processing_results: "Processing results",
  generating_response: "Generating response",
  saving: "Saving",
  cancel_requested: "Cancelling",
  tool_call: "Using tools",
  tool_result: "Tool finished",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
  timed_out: "Timed out",
};

function groupActivities(entries: ActivityEntry[], isActive: boolean): ActivityGroup[] {
  const byKey = new Map<string, ActivityGroup>();
  const order: string[] = [];

  for (const entry of entries) {
    const isTool =
      Boolean(entry.toolName) &&
      (entry.stage === "tool_running" ||
        entry.stage === "tool_call" ||
        entry.stage === "tool_result" ||
        entry.stage === "tool_skipped");

    let key: string;
    let label: string;
    if (isTool && entry.toolName) {
      key = `tool:${entry.toolName}`;
      label = entry.toolName;
    } else if (entry.stage === "processing_results") {
      key = "phase:processing_results";
      label = "Processing results";
    } else if (entry.stage === "generating_response") {
      key = "phase:generating_response";
      label = "Generating response";
    } else if (entry.stage === "connecting_provider" || entry.stage === "initializing" || entry.stage === "queued") {
      key = "phase:setup";
      label = "Initialization";
    } else {
      key = `event:${entry.id}`;
      label = STAGE_LABELS[entry.stage] ?? entry.message;
    }

    let group = byKey.get(key);
    if (!group) {
      group = {
        key,
        label,
        status: "ok",
        count: 0,
        failedCount: 0,
        skippedCount: 0,
        totalDurationMs: 0,
        latestTimestamp: entry.timestamp,
        entries: [],
      };
      byKey.set(key, group);
      order.push(key);
    }

    group.entries.push(entry);
    group.latestTimestamp = entry.timestamp;

    if (isTool) {
      if (entry.stage === "tool_running" || entry.stage === "tool_call") {
        group.count += 1;
      } else if (entry.stage === "tool_skipped") {
        group.skippedCount += 1;
      }
    } else {
      group.count += 1;
    }

    if (entry.durationMs != null) {
      group.totalDurationMs += entry.durationMs;
    }
    if (entry.level === "error" || entry.errorCode) {
      group.failedCount += 1;
      group.status = "error";
    } else if (entry.stage === "tool_skipped" && group.status !== "error") {
      group.status = "skipped";
    } else if (entry.level === "warning" && group.status !== "error") {
      group.status = "warning";
    }
  }

  // Ensure every tool group shows at least 1 call if only result/skip logs arrived.
  const groups = order.map((key) => {
    const g = byKey.get(key)!;
    if (g.count === 0) g.count = Math.max(1, g.skippedCount || g.entries.length);
    return g;
  });

  if (isActive && groups.length > 0) {
    const last = groups[groups.length - 1]!;
    if (last.status === "ok" && last.key.startsWith("tool:")) {
      last.status = "running";
    }
  }

  return groups;
}

export function ActivityTimeline({
  currentStage,
  currentMessage,
  isActive,
  entries,
  replayGap = false,
}: ActivityTimelineProps) {
  const [expanded, setExpanded] = useState(false);
  const [openGroups, setOpenGroups] = useState<Set<string>>(() => new Set());

  const groups = useMemo(() => groupActivities(entries, isActive), [entries, isActive]);
  const errorGroupCount = useMemo(
    () => groups.filter((g) => g.status === "error").length,
    [groups],
  );
  const toolGroupCount = useMemo(
    () => groups.filter((g) => g.key.startsWith("tool:")).length,
    [groups],
  );

  if (!currentStage && entries.length === 0) return null;

  const label = currentStage ? (STAGE_LABELS[currentStage] ?? currentStage) : "Activity";
  const isError = currentStage === "failed" || currentStage === "timed_out";
  const isCompleted = currentStage === "completed";
  const isCancelled = currentStage === "cancelled" || currentStage === "cancel_requested";

  const summaryBits: string[] = [];
  if (isActive && currentMessage && currentMessage !== label) {
    summaryBits.push(currentMessage);
  } else if (toolGroupCount > 0) {
    summaryBits.push(`${toolGroupCount} tool${toolGroupCount === 1 ? "" : "s"}`);
  }
  if (errorGroupCount > 0 && !isError) {
    summaryBits.push(`${errorGroupCount} issue${errorGroupCount === 1 ? "" : "s"}`);
  }

  const toggleGroup = (key: string) => {
    setOpenGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <div
      className={`chat-activity-bar ${isActive ? "chat-activity-bar-active" : ""} ${
        errorGroupCount > 0 || isError ? "chat-activity-bar-warn" : ""
      }`}
    >
      <button
        type="button"
        className="chat-activity-btn"
        aria-expanded={expanded}
        onClick={() => setExpanded((prev) => !prev)}
      >
        <span className="chat-activity-left">
          {isActive ? (
            <span className="spinner chat-activity-spinner" aria-hidden="true" />
          ) : isError ? (
            <AlertCircleIcon className="chat-activity-icon-error" />
          ) : isCompleted ? (
            <CheckCircleIcon className="chat-activity-icon-ok" />
          ) : isCancelled ? (
            <MinusCircleIcon className="chat-activity-icon-muted" />
          ) : (
            <ClockIcon className="chat-activity-icon-muted" />
          )}
          <span className="chat-activity-title">{label}</span>
          {summaryBits.length > 0 ? (
            <span className="chat-activity-sub">{summaryBits.join(" · ")}</span>
          ) : null}
          {groups.length > 0 ? (
            <span className="chat-activity-steps mono">{groups.length}</span>
          ) : null}
        </span>
        <ChevronDownIcon
          className={`chat-tool-chevron ${expanded ? "chat-tool-chevron-open" : ""}`}
          width="14"
          height="14"
        />
      </button>

      {expanded ? (
        <div className="chat-activity-drawer">
          {replayGap ? (
            <p className="chat-activity-note">
              Reconnected: some intermediate streaming activity may not be recoverable. Authoritative state synced from server.
            </p>
          ) : null}
          {groups.length === 0 ? (
            <p className="chat-activity-note">No detailed lifecycle events recorded for this run.</p>
          ) : (
            <ul className="chat-activity-groups">
              {groups.map((group) => {
                const isOpen = openGroups.has(group.key) || group.status === "error";
                const callWord = group.count === 1 ? "execution" : "executions";
                return (
                  <li
                    key={group.key}
                    className={`chat-act-group chat-act-group-${group.status}`}
                  >
                    <button
                      type="button"
                      className="chat-act-group-btn"
                      aria-expanded={isOpen}
                      onClick={() => toggleGroup(group.key)}
                    >
                      <span className="chat-act-group-main">
                        <span className="chat-act-group-name mono">{group.label}</span>
                        <span className="chat-act-group-meta">
                          {group.count} {callWord}
                          {group.failedCount > 0 ? ` · ${group.failedCount} failed` : ""}
                          {group.skippedCount > 0 ? ` · ${group.skippedCount} skipped` : ""}
                          {group.totalDurationMs > 0 ? ` · ${group.totalDurationMs} ms` : ""}
                        </span>
                      </span>
                      <ChevronDownIcon
                        className={`chat-tool-chevron ${isOpen ? "chat-tool-chevron-open" : ""}`}
                        width="13"
                        height="13"
                      />
                    </button>

                    {isOpen ? (
                      <ol className="chat-timeline chat-timeline-nested">
                        {group.entries.map((entry) => (
                          <li
                            key={entry.id}
                            className={`chat-timeline-item chat-timeline-${entry.level}`}
                          >
                            <div className="chat-timeline-row">
                              <span className="chat-timeline-text">{entry.message}</span>
                              <span className="chat-timeline-meta mono">
                                {entry.durationMs != null ? `${entry.durationMs} ms · ` : ""}
                                {entry.errorCode ? `${entry.errorCode} · ` : ""}
                                {formatRelativeTime(entry.timestamp)}
                              </span>
                            </div>
                          </li>
                        ))}
                      </ol>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      ) : null}
    </div>
  );
}
