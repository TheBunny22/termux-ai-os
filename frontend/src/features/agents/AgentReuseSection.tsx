import { useState, type FormEvent } from "react";
import { agentSetupApi } from "../../api/modules/agentSetup";
import type { BackendAgent } from "../../api/modules/controlPlane";
import { FormField } from "../../components/ui/FormField";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/ToastProvider";
import { downloadAgentFile } from "./agentFile";

interface AgentReuseSectionProps {
  agent: BackendAgent;
  onNavigate: (path: string) => void;
}

export function AgentReuseSection({ agent, onNavigate }: AgentReuseSectionProps) {
  const { notify } = useToast();
  const [busy, setBusy] = useState(false);
  const [templateName, setTemplateName] = useState<string | null>(null);
  const [error, setError] = useState("");

  const handleExport = async () => {
    setBusy(true);
    try {
      downloadAgentFile(await agentSetupApi.exportAgent(agent.id));
    } catch (err) {
      notify(err instanceof Error ? err.message : "Export failed.", "error");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveTemplate = async (event: FormEvent) => {
    event.preventDefault();
    const name = (templateName ?? "").trim();
    if (name.length < 2) {
      setError("Enter at least 2 characters.");
      return;
    }
    setBusy(true);
    try {
      await agentSetupApi.saveTemplate(name, await agentSetupApi.exportAgent(agent.id));
      notify(`Saved template "${name}". Choose it in Create Agent.`);
      setTemplateName(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the template.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="section-block" aria-label="Reuse this agent">
      <div className="section-header">
        <h2>Reuse This Agent</h2>
      </div>
      <div className="grouped-card">
        <div className="grouped-row grouped-row-inline">
          <div className="row-main">
            <span className="row-title">Copy, template, or file</span>
            <span className="row-sub">
              Takes over all settings, tools, and skills. Chats, memories, files, schedules, and API
              keys are left out.
            </span>
          </div>
          <div className="action-group">
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              onClick={() => onNavigate(`/agents/${agent.id}/copy`)}
            >
              Copy Agent
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              disabled={busy}
              onClick={() => {
                setTemplateName(agent.name);
                setError("");
              }}
            >
              Save as Template
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              disabled={busy}
              onClick={() => void handleExport()}
            >
              Export
            </button>
          </div>
        </div>
      </div>
      <Modal
        open={templateName !== null}
        title="Save as Template"
        description="The template appears in Create Agent."
        onClose={() => setTemplateName(null)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setTemplateName(null)}>
              Cancel
            </button>
            <button type="submit" form="template-form" className="btn btn-primary" disabled={busy}>
              {busy ? "Saving…" : "Save Template"}
            </button>
          </>
        }
      >
        <form id="template-form" onSubmit={handleSaveTemplate} noValidate>
          <FormField id="template-name" label="Template Name" error={error}>
            <input
              id="template-name"
              className="input"
              maxLength={80}
              value={templateName ?? ""}
              onChange={(e) => setTemplateName(e.target.value)}
            />
          </FormField>
        </form>
      </Modal>
    </section>
  );
}
