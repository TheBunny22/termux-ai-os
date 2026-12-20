import { useCallback, useEffect, useState } from "react";
import type { AsyncState } from "../types/async";

export interface UseMockResourceResult<T> {
  state: AsyncState<T>;
  reload: () => void;
  setData: (updater: T | ((prev: T) => T)) => void;
}

export function useAsyncResource<T>(
  loader: () => Promise<T>,
  isEmpty?: (value: T) => boolean,
): UseMockResourceResult<T> {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading" });
  const [version, setVersion] = useState(0);

  const reload = useCallback(() => {
    setVersion((v) => v + 1);
  }, []);

  const setData = useCallback((updater: T | ((prev: T) => T)) => {
    setState((current) => {
      if (typeof updater === "function") {
        if (current.status !== "success") return current;
        const next = (updater as (prev: T) => T)(current.data);
        if (isEmpty?.(next)) return { status: "empty" };
        return { status: "success", data: next };
      }
      if (isEmpty?.(updater)) return { status: "empty" };
      return { status: "success", data: updater };
    });
  }, [isEmpty]);

  useEffect(() => {
    let active = true;
    setState({ status: "loading" });
    loader()
      .then((result) => {
        if (!active) return;
        if (isEmpty?.(result)) {
          setState({ status: "empty" });
          return;
        }
        setState({ status: "success", data: result });
      })
      .catch((error: unknown) => {
        if (!active) return;
        const message =
          error instanceof Error ? error.message : "An unexpected error occurred.";
        setState({ status: "error", message });
      });

    return () => {
      active = false;
    };
  }, [loader, isEmpty, version]);

  return { state, reload, setData };
}
