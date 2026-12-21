import type { ExecutionState } from "../../api/modules/agentCore";
import type { BackendAgent, BackendRun } from "../../api/modules/controlPlane";
import { formatRelativeTime } from "../../utils/format";

interface RunDetailsProps {
  agent: BackendAgent | undefined;
  run: BackendRun | null;
  executionState?: ExecutionState | null;
  durationMs: number | null;
  totalTokens: number | null;
  toolCount: number;
  errorCode: string | null;
  errorMessage: string | null;
}

export function RunDetails({
  agent,
  run,
  executionState = null,
  durationMs,
  totalTokens,
  toolCount,
  errorCode,
  errorMessage,
}: RunDetailsProps) {
  if (!agent && !run) return null;
  const ctx = executionState?.context_metrics;

  return (
    <section className="chat-run-details" aria-label="Run details">
      <dl className="chat-details-grid">
        {agent ? (
          <div>
            <dt>Model</dt>
            <dd className="mono">{run?.model ?? agent.model}</dd>
          </div>
        ) : null}
        {run?.provider_type ? (
          <div>
            <dt>Provider</dt>
            <dd className="mono">{run.provider_type}</dd>
          </div>
        ) : null}
        {durationMs !== null ? (
          <div>
            <dt>Latency</dt>
            <dd className="mono">{durationMs >= 1000 ? `${(durationMs / 1000).toFixed(2)} s` : `${durationMs} ms`}</dd>
          </div>
        ) : null}
        {totalTokens !== null ? (
          <div>
            <dt>Tokens</dt>
            <dd className="mono">{totalTokens.toLocaleString()}</dd>
          </div>
        ) : null}
        {run?.prompt_tokens !== null && run?.prompt_tokens !== undefined ? (
          <div>
            <dt>Input / Output</dt>
            <dd className="mono">
              {run.prompt_tokens.toLocaleString()} / {(run.completion_tokens ?? 0).toLocaleString()}
            </dd>
          </div>
        ) : null}
        {toolCount > 0 ? (
          <div>
            <dt>Tools</dt>
            <dd className="mono">{toolCount} call{toolCount === 1 ? "" : "s"}</dd>
          </div>
        ) : null}
        {run ? (
          <div>
            <dt>Run ID</dt>
            <dd className="mono">{run.id.slice(0, 12)}</dd>
          </div>
        ) : null}
        {run?.started_at ? (
          <div>
            <dt>Started</dt>
            <dd>{formatRelativeTime(run.started_at)}</dd>
          </div>
        ) : null}
        {run?.completed_at ? (
          <div>
            <dt>Finished</dt>
            <dd>{formatRelativeTime(run.completed_at)}</dd>
          </div>
        ) : null}
        {ctx?.context_window ? (
          <div>
            <dt>Context (est.)</dt>
            <dd className="mono">
              {(ctx.estimated_input_tokens ?? 0).toLocaleString()} / {ctx.context_window.toLocaleString()}
              {ctx.compactions ? ` · ${ctx.compactions} compact` : ""}
            </dd>
          </div>
        ) : null}
        {ctx?.memory_tokens ? (
          <div>
            <dt>Memory (est.)</dt>
            <dd className="mono">{ctx.memory_tokens.toLocaleString()} tok</dd>
          </div>
        ) : null}
        {executionState ? (
          <>
            <div>
              <dt>Iterations</dt>
              <dd className="mono">{executionState.iteration_count}</dd>
            </div>
            <div>
              <dt>Memories</dt>
              <dd className="mono">
                {executionState.memory_refs.length} read · {executionState.saved_memory_refs.length} saved
              </dd>
            </div>
            {executionState.completion_reason ? (
              <div>
                <dt>Reason</dt>
                <dd className="mono">{executionState.completion_reason}</dd>
              </div>
            ) : null}
          </>
        ) : null}
      </dl>
      {executionState && executionState.plan.length > 0 ? (
        <div style={{ marginTop: "0.5rem" }}>
          <span className="field-label">Task Plan</span>
          <ul className="provider-manual-list">
            {executionState.plan.map((step) => (
              <li key={step.id} className="provider-manual-row">
                <span>{step.title}</span>
                <span className="mono muted-copy">{step.status}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {errorMessage ? (
        <p className="chat-details-error">
          <strong>{errorCode ?? "Error"}:</strong> {errorMessage}
        </p>
      ) : null}
    </section>
  );
}
