import { useCallback, useEffect, useState } from "react";
import type { WsEnvelope } from "../../api/ws";
import { agentSetupApi, type Approval } from "../../api/modules/agentSetup";
import { useWebSocketEvents, useWebSocketReconnect } from "../../hooks/useWebSocket";
import { ShieldIcon } from "../ui/Icons";
import { StatusBadge } from "../ui/StatusBadge";
import { useToast } from "../ui/ToastProvider";

const CHANNELS = ["agents"];
const POLL_MS = 30_000;

/** Tools that wait for a yes or no. Shown on every page, because the run stands still until then. */
export function ApprovalsBanner() {
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const { notify } = useToast();

  const load = useCallback(() => {
    // A failed check keeps the last list; the next event or poll tries again.
    agentSetupApi.listApprovals().then(setApprovals, () => undefined);
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const handleEvent = useCallback(
    (event: WsEnvelope) => {
      if (event.type === "approvals.changed") load();
    },
    [load],
  );
  useWebSocketEvents(CHANNELS, handleEvent);
  useWebSocketReconnect(load);

  const answer = async (approval: Approval, approve: boolean) => {
    setBusyId(approval.id);
    try {
      await agentSetupApi.answerApproval(approval.id, approve);
      setApprovals((prev) => prev.filter((a) => a.id !== approval.id));
      notify(`${approve ? "Approved" : "Denied"} ${approval.tool_name}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not send your answer.", "error");
      load();
    } finally {
      setBusyId(null);
    }
  };

  if (approvals.length === 0) return null;

  return (
    <section className="approval-banner" aria-label="Waiting for your approval" aria-live="polite">
      {approvals.map((approval) => (
        <div key={approval.id} className="approval-card">
          <div className="action-group">
            <ShieldIcon />
            <strong>{approval.agent_name}</strong>
            <span>wants to run</span>
            <strong className="mono">{approval.tool_name}</strong>
            <StatusBadge
              label={`${approval.risk_level} risk`}
              tone={approval.risk_level === "high" ? "error" : "warning"}
            />
          </div>
          <pre className="mono">{JSON.stringify(approval.arguments, null, 2)}</pre>
          <div className="toolbar-row">
            <span className="field-hint">
              Not run without an answer by {new Date(approval.expires_at).toLocaleTimeString()}.
            </span>
            <div className="action-group">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busyId === approval.id}
                aria-label={`Deny ${approval.tool_name} for ${approval.agent_name}`}
                onClick={() => void answer(approval, false)}
              >
                Deny
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busyId === approval.id}
                aria-label={`Approve ${approval.tool_name} for ${approval.agent_name}`}
                onClick={() => void answer(approval, true)}
              >
                Approve
              </button>
            </div>
          </div>
        </div>
      ))}
    </section>
  );
}
