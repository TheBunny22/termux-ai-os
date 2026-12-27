import { useCallback, useEffect, useState } from "react";
import { agentSetupApi, type Approval } from "../../../api/modules/agentSetup";
import {
  extensionsApi,
  providersApi,
  systemApi,
  type BackendTool,
} from "../../../api/modules/controlPlane";
import type { WsEnvelope } from "../../../api/ws";
import { useWebSocketEvents, useWebSocketReconnect } from "../../../hooks/useWebSocket";
import type { ProviderConfig } from "../../../types/domain";
import { applyOfficeEvent, EMPTY_LIVE, seedFromLogs, type OfficeLiveState } from "./officeModel";

const CHANNELS = ["*"];
const LOG_COUNT = 200;

export interface OfficeData {
  live: OfficeLiveState;
  approvals: Approval[];
  /** `null` while unknown: the office says so instead of showing an empty list. */
  tools: BackendTool[] | null;
  providers: ProviderConfig[] | null;
}

/** Everything the office shows besides the agent list. It only reads; it never changes a run. */
export function useOfficeLive(): OfficeData {
  const [live, setLive] = useState<OfficeLiveState>(EMPTY_LIVE);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [tools, setTools] = useState<BackendTool[] | null>(null);
  const [providers, setProviders] = useState<ProviderConfig[] | null>(null);

  const loadApprovals = useCallback(() => {
    agentSetupApi
      .listApprovals()
      .then((rows) => setApprovals(Array.isArray(rows) ? rows : []))
      .catch(() => undefined);
  }, []);

  const load = useCallback(() => {
    loadApprovals();
    extensionsApi
      .listTools()
      .then((rows) => setTools(Array.isArray(rows) ? rows : null))
      .catch(() => undefined);
    providersApi
      .list()
      .then(setProviders)
      .catch(() => undefined);
    systemApi
      .queryLogs({ limit: LOG_COUNT })
      .then((logs) => {
        const seed = seedFromLogs(logs);
        // Keep what arrived live while the stored events were loading.
        setLive((prev) => (prev.feed.length > 0 ? prev : { ...prev, ...seed }));
      })
      .catch(() => undefined);
  }, [loadApprovals]);

  useEffect(load, [load]);

  const handleEvent = useCallback(
    (evt: WsEnvelope) => {
      if (evt.type === "approvals.changed") loadApprovals();
      else setLive((prev) => applyOfficeEvent(prev, evt));
    },
    [loadApprovals],
  );
  useWebSocketEvents(CHANNELS, handleEvent);

  // Events sent while offline are lost, so start again from what the server has stored.
  const handleReconnect = useCallback(() => {
    setLive(EMPTY_LIVE);
    load();
  }, [load]);
  useWebSocketReconnect(handleReconnect);

  return { live, approvals, tools, providers };
}
