import type { ReactNode } from "react";
import type { BackendAgent, BackendRun } from "../../api/modules/controlPlane";
import {
  HistoryIcon,
  InfoIcon,
  RefreshIcon,
  SearchIcon,
  VolumeIcon,
  VolumeOffIcon,
} from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { getRunBadgeTone } from "../../utils/runStatusBadge";
import { AgentSelector } from "./AgentSelector";

interface ConsoleToolbarProps {
  /** Shown in place of the agent list. */
  title?: ReactNode;
  agents: BackendAgent[];
  selectedAgentId: string;
  onSelectAgent: (agentId: string) => void;
  activeRun: BackendRun | null;
  currentStage: string | null;
  showSearch: boolean;
  onToggleSearch: () => void;
  showRunsPanel: boolean;
  onToggleRunsPanel: () => void;
  showDetails: boolean;
  onToggleDetails: () => void;
  ttsSupported: boolean;
  autoRead: boolean;
  onToggleAutoRead: () => void;
  onRefresh: () => void;
  loadingHistory: boolean;
}

const STAGE_CHIP_LABELS: Record<string, string> = {
  queued: "Queued",
  initializing: "Starting",
  connecting_provider: "Connecting",
  tool_running: "Using tools",
  waiting_approval: "Needs approval",
  tool_call: "Using tools",
  processing_results: "Processing",
  generating_response: "Generating",
  saving: "Saving",
  cancel_requested: "Cancelling",
  failed: "Failed",
  cancelled: "Cancelled",
  timed_out: "Timed out",
};

export function ConsoleToolbar({
  title,
  agents,
  selectedAgentId,
  onSelectAgent,
  activeRun,
  currentStage,
  showSearch,
  onToggleSearch,
  showRunsPanel,
  onToggleRunsPanel,
  showDetails,
  onToggleDetails,
  ttsSupported,
  autoRead,
  onToggleAutoRead,
  onRefresh,
  loadingHistory,
}: ConsoleToolbarProps) {
  // Show a single primary run status ONLY when active or abnormal — keep completed chats serene.
  const effectiveStage = currentStage ?? activeRun?.status ?? null;
  const showStatusChip =
    effectiveStage !== null &&
    effectiveStage !== "completed" &&
    Object.prototype.hasOwnProperty.call(STAGE_CHIP_LABELS, effectiveStage);
  const selectedAgent = agents.find((a) => a.id === selectedAgentId) ?? agents[0] ?? null;
  const modelSuffix = selectedAgent?.model ? ` · ${selectedAgent.model}` : "";

  return (
    <div className="chat-toolbar">
      {title ?? (
        <AgentSelector
          agents={agents}
          selectedAgentId={selectedAgentId}
          onSelect={onSelectAgent}
        />
      )}

      <div className="chat-toolbar-actions">
        {showStatusChip && effectiveStage ? (
          <StatusBadge
            label={STAGE_CHIP_LABELS[effectiveStage] ?? effectiveStage}
            tone={
              effectiveStage === "failed" || effectiveStage === "timed_out"
                ? "error"
                : effectiveStage === "cancelled"
                  ? "muted"
                  : getRunBadgeTone(activeRun?.status ?? "running")
            }
          />
        ) : null}

        {ttsSupported ? (
          <button
            type="button"
            className={`chat-tool-btn ${autoRead ? "chat-tool-btn-active" : ""}`}
            aria-label={autoRead ? "Disable auto-read responses" : "Enable auto-read responses"}
            aria-pressed={autoRead}
            title={autoRead ? "Auto-read responses: On" : "Auto-read responses: Off"}
            onClick={onToggleAutoRead}
          >
            {autoRead ? <VolumeIcon width="16" height="16" /> : <VolumeOffIcon width="16" height="16" />}
          </button>
        ) : null}
        <button
          type="button"
          className={`chat-tool-btn ${showDetails ? "chat-tool-btn-active" : ""}`}
          aria-label="Toggle run details"
          aria-pressed={showDetails}
          title={showDetails ? `Hide run details${modelSuffix}` : `Show run details${modelSuffix}`}
          onClick={onToggleDetails}
        >
          <InfoIcon width="16" height="16" />
        </button>
        <button
          type="button"
          className={`chat-tool-btn ${showSearch ? "chat-tool-btn-active" : ""}`}
          aria-label="Toggle search"
          aria-pressed={showSearch}
          title={showSearch ? "Hide message search" : "Search messages"}
          onClick={onToggleSearch}
        >
          <SearchIcon width="16" height="16" />
        </button>
        <button
          type="button"
          className={`chat-tool-btn ${showRunsPanel ? "chat-tool-btn-active" : ""}`}
          aria-label="Toggle run history"
          aria-pressed={showRunsPanel}
          title={showRunsPanel ? "Hide run history" : "Show run history"}
          onClick={onToggleRunsPanel}
        >
          <HistoryIcon width="16" height="16" />
        </button>
        <button
          type="button"
          className="chat-tool-btn"
          aria-label="Refresh conversation"
          aria-busy={loadingHistory}
          title={loadingHistory ? "Refreshing conversation…" : "Refresh conversation"}
          onClick={onRefresh}
          disabled={loadingHistory}
        >
          <RefreshIcon width="16" height="16" />
        </button>
      </div>
    </div>
  );
}
