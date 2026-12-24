import { useState, type FormEvent } from "react";
import { extensionsApi, type BackendTool } from "../../api/modules/controlPlane";
import { StatusBadge } from "../ui/StatusBadge";
import { Switch } from "../ui/Switch";
import { useToast } from "../ui/ToastProvider";

interface ToolSettingsListProps {
  tools: BackendTool[];
  onChanged: (tool: BackendTool) => void;
}

/** Turn a tool on or off for all agents and set how long it may take. */
export function ToolSettingsList({ tools, onChanged }: ToolSettingsListProps) {
  const { notify } = useToast();
  const [busyId, setBusyId] = useState<string | null>(null);

  const save = async (
    tool: BackendTool,
    change: Partial<Pick<BackendTool, "enabled" | "timeout_sec">>,
  ) => {
    setBusyId(tool.id);
    try {
      onChanged(await extensionsApi.updateTool(tool.id, change));
      notify(`Saved ${tool.name}.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not save the tool.", "error");
    } finally {
      setBusyId(null);
    }
  };

  const saveTimeout = (event: FormEvent<HTMLFormElement>, tool: BackendTool) => {
    event.preventDefault();
    const seconds = Number(new FormData(event.currentTarget).get("timeout"));
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > 300) {
      notify("Enter a whole number of seconds from 1 to 300.", "error");
      return;
    }
    void save(tool, { timeout_sec: seconds });
  };

  return (
    <ul className="grouped-list">
      {tools.map((tool) => (
        <li key={tool.id} className="grouped-row">
          <Switch
            checked={tool.enabled}
            label={tool.name}
            description={tool.description}
            disabled={busyId === tool.id}
            onChange={(enabled) => void save(tool, { enabled })}
          />
          <form
            className="action-group"
            noValidate
            onSubmit={(event) => saveTimeout(event, tool)}
          >
            <StatusBadge label={`${tool.risk_level} risk`} tone={tool.risk_level === "low" ? "muted" : "warning"} />
            {tool.available === false ? <StatusBadge label="Not loaded" tone="error" /> : null}
            <label className="field-label" htmlFor={`timeout-${tool.id}`}>
              Time limit (seconds)
            </label>
            <input
              key={tool.timeout_sec}
              id={`timeout-${tool.id}`}
              name="timeout"
              type="number"
              inputMode="numeric"
              min={1}
              max={300}
              className="input mono"
              style={{ width: "6rem" }}
              defaultValue={tool.timeout_sec}
            />
            <button
              type="submit"
              className="btn btn-secondary btn-compact"
              disabled={busyId === tool.id}
              aria-label={`Save time limit of ${tool.name}`}
            >
              Save
            </button>
          </form>
        </li>
      ))}
    </ul>
  );
}
