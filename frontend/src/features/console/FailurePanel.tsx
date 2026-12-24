import { useState } from "react";
import { AlertCircleIcon, ChevronDownIcon, RefreshIcon } from "../../components/ui/Icons";

interface FailurePanelProps {
  errorCode: string | null;
  errorMessage: string;
  runId: string | null;
  canRetry: boolean;
  retrying?: boolean;
  onRetry: () => void;
}

interface FailureMeta {
  title: string;
  guidance: string;
  showRetry: boolean;
  retryLabel: string;
}

function classifyFailure(code: string | null): FailureMeta {
  switch (code) {
    case "TOOL_STEP_LIMIT":
      return {
        title: "Tool step limit reached",
        guidance:
          "The agent reached Max Iterations or Max Tool Calls before finishing. Try a smaller task, or raise the limit in Agent Details under Agent Intelligence.",
        showRetry: true,
        retryLabel: "Retry run",
      };
    case "TOKEN_LIMIT":
      return {
        title: "Token limit reached",
        guidance:
          "The run stopped at a token limit. The agent's limits are in Agent Details; the limit for all agents is in Settings.",
        showRetry: true,
        retryLabel: "Retry run",
      };
    case "TOOL_LOOP_DETECTED":
      return {
        title: "Repeated tool loop stopped",
        guidance: "The agent attempted the same tool call repeatedly without making progress.",
        showRetry: true,
        retryLabel: "Retry run",
      };
    case "PROVIDER_RATE_LIMITED":
      return {
        title: "Provider rate limit reached",
        guidance: "Too many requests were sent upstream. Wait briefly before retrying.",
        showRetry: true,
        retryLabel: "Retry later",
      };
    case "PROVIDER_AUTH_ERROR":
    case "PROVIDER_SECRET_MISSING":
      return {
        title: "Provider authentication failed",
        guidance: "Verify or rotate the configured API key in Providers before running again.",
        showRetry: false,
        retryLabel: "Retry",
      };
    case "PROVIDER_NOT_ASSIGNED":
      return {
        title: "No provider assigned",
        guidance: "Assign an enabled model provider to this agent in Agent Details.",
        showRetry: false,
        retryLabel: "Retry",
      };
    case "TOOL_TIMEOUT":
      return {
        title: "Tool execution timed out",
        guidance: "An external tool did not respond within its configured timeout.",
        showRetry: true,
        retryLabel: "Retry run",
      };
    case "RUN_TIMEOUT":
      return {
        title: "Agent run timed out",
        guidance: 
          "The run took longer than its Run Time Limit. Raise it in Agent Details under Agent Intelligence.",
        showRetry: true,
        retryLabel: "Retry run",
      };
    case "TOOL_ERROR":
      return {
        title: "Tool execution failed",
        guidance: "A registered tool returned an error. Inspect the activity timeline for details.",
        showRetry: true,
        retryLabel: "Retry run",
      };
    case "POLICY_DENIED":
    case "APPROVAL_REQUIRED":
      return {
        title: "Permission required",
        guidance: "This action was blocked by agent permission policy. Review grants in Agent Details.",
        showRetry: false,
        retryLabel: "Retry",
      };
    case "CONTROL_PLANE_RESTART":
      return {
        title: "Server restarted during run",
        guidance: "The backend restarted while this run was active.",
        showRetry: true,
        retryLabel: "Retry run",
      };
    default:
      return {
        title: "Execution failed",
        guidance: "Review the error details below and retry if transient.",
        showRetry: true,
        retryLabel: "Retry run",
      };
  }
}

export function FailurePanel({
  errorCode,
  errorMessage,
  runId,
  canRetry,
  retrying = false,
  onRetry,
}: FailurePanelProps) {
  const [detailsOpen, setDetailsOpen] = useState(false);
  const meta = classifyFailure(errorCode);

  return (
    <div className="chat-failure-card" role="alert">
      <div className="chat-failure-top">
        <AlertCircleIcon className="chat-failure-icon" />
        <div className="chat-failure-copy">
          <div className="chat-failure-title-row">
            <span className="chat-failure-title">{meta.title}</span>
            {errorCode ? <span className="chat-failure-code mono">{errorCode}</span> : null}
          </div>
          <p className="chat-failure-desc">{meta.guidance}</p>
        </div>
      </div>

      <div className="chat-failure-actions">
        {meta.showRetry && canRetry ? (
          <button
            type="button"
            className="chat-error-retry"
            onClick={onRetry}
            disabled={retrying}
          >
            <RefreshIcon width="13" height="13" />
            <span>{retrying ? "Retrying…" : meta.retryLabel}</span>
          </button>
        ) : null}
        <button
          type="button"
          className="chat-failure-details-btn"
          aria-expanded={detailsOpen}
          onClick={() => setDetailsOpen((v) => !v)}
        >
          <span>{detailsOpen ? "Hide details" : "Details"}</span>
          <ChevronDownIcon
            className={`chat-tool-chevron ${detailsOpen ? "chat-tool-chevron-open" : ""}`}
            width="13"
            height="13"
          />
        </button>
      </div>

      {detailsOpen ? (
        <div className="chat-failure-details mono">
          {runId ? <div>run_id: {runId}</div> : null}
          {errorCode ? <div>code: {errorCode}</div> : null}
          <div className="chat-failure-raw">{errorMessage}</div>
        </div>
      ) : null}
    </div>
  );
}
