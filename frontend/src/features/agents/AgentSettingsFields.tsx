import type { AgentIntelligenceConfig } from "../../api/modules/agentCore";
import { FormField } from "../../components/ui/FormField";
import { Switch } from "../../components/ui/Switch";
import {
  ALL_MEMORY_TYPES,
  NUMBER_SETTINGS,
  numberSettingError,
  readNumber,
  type NumberSetting,
  type SettingsGroup,
} from "./agentSettings";

interface AgentSettingsFieldsProps {
  group: SettingsGroup;
  config: AgentIntelligenceConfig;
  advanced: boolean;
  onChange: (next: AgentIntelligenceConfig) => void;
}

/** Every setting of one group. Used by the wizard and by the agent page. */
export function AgentSettingsFields({ group, config, advanced, onChange }: AgentSettingsFieldsProps) {
  const patch = <P extends keyof AgentIntelligenceConfig>(
    part: P,
    change: Partial<AgentIntelligenceConfig[P]>,
  ) => onChange({ ...config, [part]: { ...config[part], ...change } });

  const numbers = NUMBER_SETTINGS.filter((s) => s.group === group && (advanced || s.basic));

  const numberField = (setting: NumberSetting) => {
    const value = readNumber(config, setting);
    const error = numberSettingError(setting, value);
    const id = `intel-${setting.key.replaceAll("_", "-")}`;
    return (
      <FormField key={setting.key} id={id} label={setting.label} hint={setting.hint} error={error}>
        <input
          id={id}
          type="number"
          inputMode={setting.step ? "decimal" : "numeric"}
          className="input mono"
          min={setting.min}
          max={setting.max}
          step={setting.step ?? 1}
          aria-invalid={Boolean(error)}
          value={Number.isNaN(value) ? "" : value}
          onChange={(e) =>
            patch(setting.part, {
              [setting.key]: e.target.value === "" ? NaN : Number(e.target.value),
            })
          }
        />
      </FormField>
    );
  };

  return (
    <div className="form-stack">
      {group === "behavior" ? (
        <>
          <FormField
            id="intel-ask-before"
            label="Ask Me Before Tools Run"
            hint="The run waits up to 10 minutes for your answer. Without an answer the tool does not run."
          >
            <select
              id="intel-ask-before"
              className="input"
              value={config.loop.ask_before}
              onChange={(e) =>
                patch("loop", {
                  ask_before: e.target.value as AgentIntelligenceConfig["loop"]["ask_before"],
                })
              }
            >
              <option value="never">Never ask</option>
              <option value="high">High-risk tools</option>
              <option value="medium">Medium- and high-risk tools</option>
              <option value="all">Every tool</option>
            </select>
          </FormField>
          <Switch
            checked={config.planning.enabled}
            label="Enable task planning"
            description="The agent writes a short plan for tasks with several steps."
            onChange={(enabled) => patch("planning", { enabled })}
          />
        </>
      ) : null}

      {group === "memory" ? (
        <Switch
          checked={config.memory.enabled}
          label="Enable persistent memory"
          description="The agent reads related memories before each run."
          onChange={(enabled) => patch("memory", { enabled })}
        />
      ) : null}

      {group === "context" ? (
        <Switch
          checked={config.context.auto_compact}
          label="Auto-compact older context"
          description="Summarizes older messages and shortens long tool results before the window is full."
          onChange={(auto_compact) => patch("context", { auto_compact })}
        />
      ) : null}

      <div className="form-grid-2">
        {numbers.map(numberField)}

        {group === "memory" && advanced ? (
          <>
            <FormField
              id="intel-embed-model"
              label="Memory Embedding Model"
              hint="Finds memories by meaning, e.g. text-embedding-3-small. Sends this agent's memories and your messages to its provider. Blank matches words only."
            >
              <input
                id="intel-embed-model"
                className="input mono"
                maxLength={160}
                value={config.memory.embedding_model}
                onChange={(e) => patch("memory", { embedding_model: e.target.value.trim() })}
              />
            </FormField>
            <FormField
              id="intel-embed-min"
              label="Minimum Similarity"
              hint="0 to 1. Raise it if unrelated memories appear, lower it if related ones are missed."
            >
              <input
                id="intel-embed-min"
                type="number"
                inputMode="decimal"
                className="input mono"
                min={0}
                max={1}
                step={0.05}
                disabled={!config.memory.embedding_model}
                value={config.memory.embedding_min_similarity}
                onChange={(e) =>
                  patch("memory", {
                    embedding_min_similarity: Math.min(1, Math.max(0, Number(e.target.value) || 0)),
                  })
                }
              />
            </FormField>
          </>
        ) : null}

        {group === "context" && advanced ? (
          <FormField
            id="intel-summary-model"
            label="Chat Summary Model"
            hint="A cheaper model from the same provider for summarizing long chats. Blank uses the agent's model."
          >
            <input
              id="intel-summary-model"
              className="input mono"
              maxLength={160}
              value={config.context.summary_model}
              onChange={(e) => patch("context", { summary_model: e.target.value.trim() })}
            />
          </FormField>
        ) : null}
      </div>

      {group === "memory" && advanced ? (
        <>
          <div className="form-stack" role="group" aria-label="Enabled Memory Types">
            <span className="field-label">Enabled Memory Types</span>
            <div className="action-group">
              {ALL_MEMORY_TYPES.map((type) => {
                const on = config.memory.types.includes(type);
                return (
                  <button
                    key={type}
                    type="button"
                    aria-pressed={on}
                    className={`provider-tab ${on ? "provider-tab-active" : ""}`}
                    onClick={() =>
                      patch("memory", {
                        types: on
                          ? config.memory.types.filter((t) => t !== type)
                          : [...config.memory.types, type],
                      })
                    }
                  >
                    {type.replace("_", " ")}
                  </button>
                );
              })}
            </div>
          </div>
          <Switch
            checked={config.memory.auto_extract}
            label="Auto-save episodic run summaries"
            description="Stores the outcome of each finished run. Secrets are left out."
            onChange={(auto_extract) => patch("memory", { auto_extract })}
          />
        </>
      ) : null}

      {group === "behavior" && advanced ? (
        <Switch
          checked={config.loop.parallel_tools}
          label="Run read-only tools at the same time"
          description="Faster when the agent asks for several at once."
          onChange={(parallel_tools) => patch("loop", { parallel_tools })}
        />
      ) : null}
    </div>
  );
}
