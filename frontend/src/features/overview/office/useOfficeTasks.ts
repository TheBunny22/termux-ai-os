import { useCallback, useEffect, useRef, useState } from "react";
import { runsApi, type BackendRun } from "../../../api/modules/controlPlane";
import type { WsEnvelope } from "../../../api/ws";
import { useWebSocketEvents } from "../../../hooks/useWebSocket";

const CHANNELS = ["*"];
const CHECK_EVERY_MS = 5000;
const OPEN = new Set<BackendRun["status"]>(["queued", "running"]);

/** A task that was given to an agent from inside the office. It is an ordinary run of that agent. */
export interface OfficeTask {
  agentId: string;
  prompt: string;
  run: BackendRun;
}

export const isOpenTask = (task: OfficeTask): boolean => OPEN.has(task.run.status);

/** What came of a task, in the words of the run itself. */
export function outcomeOf({ run }: OfficeTask): string | null {
  if (run.status === "completed") return run.output_text?.trim() || "Finished without an answer.";
  if (run.status === "cancelled") return "The task was stopped.";
  if (run.status === "failed" || run.status === "timed_out") return run.error_message || run.error_code || "The task failed.";
  return null;
}

export interface OfficeTasks {
  /** The latest task of each agent. */
  tasks: Record<string, OfficeTask>;
  /** Which run handed work to which: child run id to parent run id. */
  parents: Record<string, string>;
  send: (agentId: string, prompt: string) => Promise<OfficeTask>;
  stop: (agentId: string) => Promise<void>;
}

/** True when `runId` is the task's own run or a run that it handed on, however deep. */
export function belongsTo(task: OfficeTask, runId: string | undefined, parents: Record<string, string>): boolean {
  let at = runId;
  for (let depth = 0; at && depth < 10; depth++) {
    if (at === task.run.id) return true;
    at = parents[at];
  }
  return false;
}

export function useOfficeTasks(): OfficeTasks {
  const [tasks, setTasks] = useState<Record<string, OfficeTask>>({});
  const [parents, setParents] = useState<Record<string, string>>({});
  // One new chat per agent and visit, so old requests in other chats do not mix with this one.
  const chats = useRef(new Map<string, string>());
  const latest = useRef(tasks);
  useEffect(() => {
    latest.current = tasks;
  }, [tasks]);

  const refresh = useCallback((task: OfficeTask) => {
    runsApi
      .get(task.agentId, task.run.id)
      .then((run) => {
        setTasks((all) => (all[task.agentId]?.run.id === run.id ? { ...all, [task.agentId]: { ...task, run } } : all));
      })
      // The next check tries again.
      .catch(() => undefined);
  }, []);

  const onEvent = useCallback(
    (evt: WsEnvelope) => {
      const { run_id: runId, subagent_run_id: child } = evt.payload;
      if (evt.type === "subagent.started" && typeof runId === "string" && typeof child === "string") {
        setParents((all) => (all[child] === runId ? all : { ...all, [child]: runId }));
      }
      if (!["run.completed", "run.failed", "run.cancelled"].includes(evt.type)) return;
      const task = Object.values(latest.current).find((t) => t.run.id === runId);
      if (task) refresh(task);
    },
    [refresh],
  );
  useWebSocketEvents(CHANNELS, onEvent);

  // The last event can be lost or arrive before the answer to the request, so check as well.
  const waiting = Object.values(tasks).some(isOpenTask);
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => {
      if (!document.hidden) Object.values(latest.current).filter(isOpenTask).forEach(refresh);
    }, CHECK_EVERY_MS);
    return () => window.clearInterval(timer);
  }, [waiting, refresh]);

  const send = useCallback(async (agentId: string, prompt: string) => {
    let chat = chats.current.get(agentId);
    if (!chat) {
      chat = (await runsApi.createChat(agentId)).id;
      chats.current.set(agentId, chat);
    }
    const task = { agentId, prompt, run: await runsApi.create(agentId, prompt, chat) };
    setTasks((all) => ({ ...all, [agentId]: task }));
    return task;
  }, []);

  const stop = useCallback(async (agentId: string) => {
    const task = latest.current[agentId];
    if (task) await runsApi.cancel(agentId, task.run.id);
  }, []);

  return { tasks, parents, send, stop };
}
