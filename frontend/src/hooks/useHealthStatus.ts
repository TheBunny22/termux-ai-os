import { useCallback, useEffect, useState } from "react";
import { fetchHealth } from "../api/modules/health";
import type { HealthStatus } from "../types/api";
import type { AsyncState } from "../types/async";

export interface UseHealthStatusResult {
  state: AsyncState<HealthStatus>;
  retry: () => void;
}

export function useHealthStatus(): UseHealthStatusResult {
  const [state, setState] = useState<AsyncState<HealthStatus>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => {
    setAttempt((current) => current + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setState({ status: "loading" });

    fetchHealth(controller.signal)
      .then((data) => {
        if (controller.signal.aborted) {
          return;
        }
        if (!data || !data.status) {
          setState({ status: "empty" });
          return;
        }
        setState({ status: "success", data });
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) {
          return;
        }
        const message =
          error instanceof Error ? error.message : "Unable to reach the control plane backend.";
        setState({ status: "error", message });
      });

    return () => {
      controller.abort();
    };
  }, [attempt]);

  return { state, retry };
}
