import { useMemo, useState } from "react";
import type { WorkforceAgentSnapshot } from "../../api/modules/agentCore";
import { useWebSocketStatus } from "../../hooks/useWebSocket";
import { Office3D } from "./office/Office3D";
import { OfficeFlat } from "./office/OfficeFlat";
import { viewAgent } from "./office/officeModel";
import { can3D, readDetail, saveDetail, type Detail } from "./office/officeSettings";
import { useOfficeLive } from "./office/useOfficeLive";

interface WorkforceOfficeProps {
  agents: WorkforceAgentSnapshot[];
  memoriesTotal: number;
  toolsEnabled: number;
  onNavigate?: (path: string) => void;
}

export function WorkforceOffice({ agents, memoriesTotal, toolsEnabled, onNavigate }: WorkforceOfficeProps) {
  const data = useOfficeLive();
  const connection = useWebSocketStatus();
  const [supported] = useState(can3D);
  const [broken, setBroken] = useState(false);
  const [detail, setDetail] = useState<Detail>(readDetail);
  const { live, approvals } = data;

  const views = useMemo(() => {
    const waitingFor = new Map(approvals.map((a) => [a.agent_id, a.tool_name]));
    return agents
      .map((agent) => viewAgent(agent, live, waitingFor.get(agent.agent_id) ?? null))
      .sort(
        (a, b) =>
          Number(b.department === "orchestration") - Number(a.department === "orchestration") ||
          a.agent.name.localeCompare(b.agent.name),
      );
  }, [agents, live, approvals]);

  const change = (next: Detail) => {
    saveDetail(next);
    setDetail(next);
  };
  const shared = { data, views, connection, onNavigate };

  return (
    <section className="section-block" aria-labelledby="workforce-office-heading">
      <div className="section-header">
        <h2 id="workforce-office-heading">AI Office HQ (Live)</h2>
        <span className="muted-copy mono">
          {toolsEnabled} tools · {memoriesTotal} memories
        </span>
      </div>
      {agents.length === 0 ? (
        <div className="grouped-card section-card">
          <p className="muted-copy">No registered agents yet. Create one to populate the office.</p>
        </div>
      ) : supported && !broken && detail !== "flat" ? (
        <Office3D {...shared} detail={detail} onDetail={change} onBroken={() => setBroken(true)} />
      ) : (
        <OfficeFlat {...shared} onLeave={supported && !broken ? () => change("balanced") : undefined} />
      )}
      {broken ? (
        <p className="muted-copy" role="status">
          The 3D office could not start on this device, so you see the simple one.
        </p>
      ) : null}
    </section>
  );
}
