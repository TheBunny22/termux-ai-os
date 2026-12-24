import { useCallback, useState } from "react";
import { skillsApi, type Skill } from "../../api/modules/skills";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

interface AgentSkillsSectionProps {
  agentId: string;
  /** Assigning skills also changes the agent's skill_load grant. */
  onAssigned: () => void;
}

export function AgentSkillsSection({ agentId, onAssigned }: AgentSkillsSectionProps) {
  const loader = useCallback(async () => {
    const [all, assigned] = await Promise.all([
      skillsApi.list(),
      skillsApi.listForAgent(agentId),
    ]);
    const assignedIds = assigned.map((s) => s.id);
    return { skills: all.filter((s) => s.enabled || assignedIds.includes(s.id)), assignedIds };
  }, [agentId]);
  const isEmpty = useCallback((v: { skills: Skill[] }) => v.skills.length === 0, []);
  const { state, reload, setData } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();
  const [saving, setSaving] = useState(false);

  const toggle = async (skillId: string, assignedIds: string[]) => {
    const next = assignedIds.includes(skillId)
      ? assignedIds.filter((id) => id !== skillId)
      : [...assignedIds, skillId];
    setSaving(true);
    try {
      const saved = await skillsApi.setForAgent(agentId, next);
      setData((prev) => ({ ...prev, assignedIds: saved.map((s) => s.id) }));
      onAssigned();
      notify("Agent skills saved.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Failed to save skills.", "error");
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="section-block">
      <div className="section-header">
        <h2>Skills</h2>
      </div>
      <div className="grouped-card">
        {state.status === "loading" ? <LoadingState label="Loading skills…" /> : null}
        {state.status === "error" ? (
          <ErrorState message={state.message} onRetry={reload} />
        ) : null}
        {state.status === "empty" ? (
          <div className="state-card">
            <h3>No approved skills</h3>
            <p>Review and approve skills on the Skills page to assign them here.</p>
          </div>
        ) : null}
        {state.status === "success" ? (
          <div className="grouped-list">
            {state.data.skills.map((skill) => (
              <div key={skill.id} className="grouped-row grouped-row-inline">
                <Switch
                  checked={state.data.assignedIds.includes(skill.id)}
                  label={skill.id}
                  description={
                    skill.enabled ? skill.description : "Not approved, so this agent can't use it"
                  }
                  disabled={saving}
                  onChange={() => toggle(skill.id, state.data.assignedIds)}
                />
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  );
}
