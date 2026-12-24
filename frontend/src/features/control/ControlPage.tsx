import { useCallback, useState } from "react";
import { controlApi } from "../../api/modules/control";
import { providersApi } from "../../api/modules/controlPlane";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { AlertCircleIcon, ChevronDownIcon } from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { useAuth } from "../auth/AuthContext";
import { ConsolePage } from "../console/ConsolePage";
import { ControlSetup } from "./ControlSetup";

const STARTERS = [
  "Is everything working? Check the app and tell me what needs attention.",
  "Which tasks failed recently, and why?",
  "How does an agent decide what to remember?",
];

interface ControlPageProps {
  onNavigate: (path: string) => void;
}

export function ControlPage({ onNavigate }: ControlPageProps) {
  const { user } = useAuth();
  if (user?.role !== "admin") {
    return (
      <div className="control-page">
        <div className="grouped-card">
          <EmptyState
            title="Only for administrators"
            description="The Control Center can read every agent, chat, and log. Ask an administrator for help."
          />
        </div>
      </div>
    );
  }
  return <ControlCenter onNavigate={onNavigate} />;
}

function ControlCenter({ onNavigate }: ControlPageProps) {
  const loader = useCallback(async () => {
    const [status, providers] = await Promise.all([controlApi.get(), providersApi.list()]);
    return { status, providers };
  }, []);
  const { state, reload, setData } = useAsyncResource(loader);
  const [editing, setEditing] = useState(false);

  if (state.status !== "success") {
    return (
      <div className="control-page">
        <div className="grouped-card">
          {state.status === "error" ? (
            <ErrorState
              title="Could not open the Control Center"
              message={state.message}
              onRetry={reload}
            />
          ) : (
            <LoadingState label="Opening the Control Center…" />
          )}
        </div>
      </div>
    );
  }

  const { status, providers } = state.data;
  const agent = status.agent;
  const ready = status.enabled && agent !== null && agent.provider_id !== null;

  if (!ready || editing) {
    return (
      <div className="control-page">
        <ControlSetup
          status={status}
          providers={providers}
          onSaved={(next) => {
            setData((prev) => ({ ...prev, status: next }));
            setEditing(false);
          }}
          onCancel={ready ? () => setEditing(false) : undefined}
          onNavigate={onNavigate}
        />
      </div>
    );
  }

  return (
    <ConsolePage
      fixedAgent={agent}
      starters={STARTERS}
      welcome="Ask about your agents, tasks, providers, logs, or how the app works. It looks things up and changes nothing."
      toolbarTitle={
        <div className="control-title">
          <button
            type="button"
            className="chat-agent-trigger"
            aria-label={`Change model, currently ${agent.model} from ${status.provider_name ?? "unknown provider"}`}
            onClick={() => setEditing(true)}
          >
            <span className="chat-agent-name">{agent.model}</span>
            <ChevronDownIcon width="15" height="15" />
          </button>
          <StatusBadge label="Reading only" tone="muted" />
        </div>
      }
      notice={
        status.skill_approved ? null : (
          <div className="chat-banner chat-banner-warn" role="status">
            <AlertCircleIcon />
            <span>It knows the app better after you approve its guide.</span>
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={() => onNavigate("/skills")}
            >
              Review
            </button>
          </div>
        )
      }
    />
  );
}
