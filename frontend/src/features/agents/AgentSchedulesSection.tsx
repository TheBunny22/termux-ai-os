import { useCallback, useState, type FormEvent } from "react";
import { agentSetupApi, type Schedule, type ScheduleInput } from "../../api/modules/agentSetup";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { FormField } from "../../components/ui/FormField";
import { PlusIcon, TrashIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";
import { Switch } from "../../components/ui/Switch";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

const NEW_SCHEDULE: ScheduleInput = {
  name: "",
  prompt: "",
  every_minutes: null,
  daily_at: "08:00",
  enabled: true,
};

const toInput = (s: ScheduleInput): ScheduleInput => ({
  name: s.name,
  prompt: s.prompt,
  every_minutes: s.every_minutes,
  daily_at: s.daily_at,
  enabled: s.enabled,
});

function describe(schedule: Schedule): string {
  const when = schedule.daily_at
    ? `Every day at ${schedule.daily_at}`
    : `Every ${schedule.every_minutes} minutes`;
  if (!schedule.enabled || !schedule.next_run_at) return `${when} · off`;
  return `${when} · next ${new Date(schedule.next_run_at).toLocaleString()}`;
}

export function AgentSchedulesSection({ agentId }: { agentId: string }) {
  const loader = useCallback(() => agentSetupApi.listSchedules(agentId), [agentId]);
  const isEmpty = useCallback((list: Schedule[]) => list.length === 0, []);
  const { state, reload } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();
  const [draft, setDraft] = useState<ScheduleInput | null>(null);
  const [editId, setEditId] = useState<string | null>(null);
  const [formError, setFormError] = useState("");
  const [deleting, setDeleting] = useState<Schedule | null>(null);
  const [busy, setBusy] = useState(false);

  const open = (schedule: Schedule | null) => {
    setEditId(schedule?.id ?? null);
    setDraft(schedule ? toInput(schedule) : NEW_SCHEDULE);
    setFormError("");
  };

  const run = async (action: () => Promise<unknown>, done: string): Promise<string | null> => {
    setBusy(true);
    try {
      await action();
      notify(done);
      reload();
      return null;
    } catch (error) {
      return error instanceof Error ? error.message : "Could not save the schedule.";
    } finally {
      setBusy(false);
    }
  };

  const handleSave = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft) return;
    const input = { ...draft, name: draft.name.trim(), prompt: draft.prompt.trim() };
    const minutes = input.every_minutes;
    if (input.name.length < 2 || !input.prompt) {
      setFormError("Enter a name of at least 2 characters and a task.");
      return;
    }
    if (minutes !== null && !(Number.isInteger(minutes) && minutes >= 5 && minutes <= 10080)) {
      setFormError("Minutes must be a whole number from 5 to 10,080 (one week).");
      return;
    }
    if (minutes === null && !input.daily_at) {
      setFormError("Choose a time.");
      return;
    }
    const error = await run(
      () =>
        editId
          ? agentSetupApi.updateSchedule(agentId, editId, input)
          : agentSetupApi.createSchedule(agentId, input),
      "Schedule saved.",
    );
    if (error) setFormError(error);
    else setDraft(null);
  };

  const toggle = async (schedule: Schedule, enabled: boolean) => {
    const error = await run(
      () => agentSetupApi.updateSchedule(agentId, schedule.id, { ...toInput(schedule), enabled }),
      enabled ? "Schedule on." : "Schedule off.",
    );
    if (error) notify(error, "error");
  };

  const handleDelete = async () => {
    if (!deleting) return;
    const error = await run(
      () => agentSetupApi.deleteSchedule(agentId, deleting.id),
      "Schedule deleted.",
    );
    if (error) notify(error, "error");
    setDeleting(null);
  };

  return (
    <section className="section-block" aria-label="Schedules">
      <div className="section-header">
        <h2>Schedules</h2>
        <button type="button" className="btn btn-secondary btn-compact" onClick={() => open(null)}>
          <PlusIcon />
          <span>Add Schedule</span>
        </button>
      </div>
      <div className="grouped-card">
        {state.status === "loading" ? <LoadingState label="Loading schedules…" /> : null}
        {state.status === "error" ? <ErrorState message={state.message} onRetry={reload} /> : null}
        {state.status === "empty" ? (
          <div className="state-card">
            <h3>No schedules yet</h3>
            <p>Give the agent a task to do every day or every few minutes, while it is started.</p>
          </div>
        ) : null}
        {state.status === "success" ? (
          <ul className="grouped-list">
            {state.data.map((schedule) => (
              <li key={schedule.id} className="grouped-row">
                <Switch
                  checked={schedule.enabled}
                  label={schedule.name}
                  description={describe(schedule)}
                  disabled={busy}
                  onChange={(enabled) => void toggle(schedule, enabled)}
                />
                {schedule.last_error ? (
                  <p className="field-error" role="alert">
                    Last time: {schedule.last_error}
                  </p>
                ) : null}
                <div className="action-group">
                  <button
                    type="button"
                    className="btn btn-secondary btn-compact"
                    aria-label={`Edit ${schedule.name}`}
                    onClick={() => open(schedule)}
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label={`Delete ${schedule.name}`}
                    onClick={() => setDeleting(schedule)}
                  >
                    <TrashIcon />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <Modal
        open={Boolean(draft)}
        title={editId ? "Edit Schedule" : "Add Schedule"}
        description="Runs only while this app and the agent are started. Each schedule has its own chat."
        onClose={() => setDraft(null)}
        footer={
          <>
            <button type="button" className="btn btn-secondary" onClick={() => setDraft(null)}>
              Cancel
            </button>
            <button type="submit" form="schedule-form" className="btn btn-primary" disabled={busy}>
              {busy ? "Saving…" : "Save Schedule"}
            </button>
          </>
        }
      >
        {draft ? (
          <form id="schedule-form" className="form-stack" onSubmit={handleSave} noValidate>
            {formError ? (
              <p className="field-error" role="alert">
                {formError}
              </p>
            ) : null}
            <FormField id="sched-name" label="Name">
              <input
                id="sched-name"
                className="input"
                maxLength={80}
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
              />
            </FormField>
            <FormField id="sched-prompt" label="Task">
              <textarea
                id="sched-prompt"
                className="input textarea"
                rows={4}
                maxLength={16000}
                value={draft.prompt}
                onChange={(e) => setDraft({ ...draft, prompt: e.target.value })}
              />
            </FormField>
            <FormField id="sched-kind" label="Repeat">
              <select
                id="sched-kind"
                className="input"
                value={draft.every_minutes === null ? "daily" : "minutes"}
                onChange={(e) =>
                  setDraft(
                    e.target.value === "daily"
                      ? { ...draft, every_minutes: null, daily_at: "08:00" }
                      : { ...draft, every_minutes: 60, daily_at: null },
                  )
                }
              >
                <option value="daily">Every day</option>
                <option value="minutes">Every few minutes</option>
              </select>
            </FormField>
            {draft.every_minutes === null ? (
              <FormField id="sched-time" label="Time" hint="In the time zone of the device that runs this app.">
                <input
                  id="sched-time"
                  type="time"
                  className="input"
                  value={draft.daily_at ?? ""}
                  onChange={(e) => setDraft({ ...draft, daily_at: e.target.value })}
                />
              </FormField>
            ) : (
              <FormField id="sched-minutes" label="Minutes" hint="From 5 to 10,080 (one week).">
                <input
                  id="sched-minutes"
                  type="number"
                  inputMode="numeric"
                  className="input"
                  min={5}
                  max={10080}
                  value={draft.every_minutes || ""}
                  onChange={(e) => setDraft({ ...draft, every_minutes: Number(e.target.value) })}
                />
              </FormField>
            )}
          </form>
        ) : null}
      </Modal>
      <ConfirmDialog
        open={Boolean(deleting)}
        title={`Delete ${deleting?.name ?? "schedule"}?`}
        description="The agent stops doing this task. Its chat stays."
        confirmLabel="Delete Schedule"
        destructive
        busy={busy}
        onCancel={() => setDeleting(null)}
        onConfirm={() => void handleDelete()}
      />
    </section>
  );
}
