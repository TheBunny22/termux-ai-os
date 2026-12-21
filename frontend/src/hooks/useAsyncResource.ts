import { useCallback, useEffect, useRef, useState } from "react";
import type { AsyncState } from "../types/async";

export interface UseAsyncResourceResult<T> {
  state: AsyncState<T>;
  reload: () => void;
  setData: (updater: T | ((prev: T) => T)) => void;
}

export function useAsyncResource<T>(
  loader: () => Promise<T>,
  isEmpty?: (value: T) => boolean,
): UseAsyncResourceResult<T> {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading" });
  const [version, setVersion] = useState(0);
  const isEmptyRef = useRef(isEmpty);
  isEmptyRef.current = isEmpty;

  const reload = useCallback(() => {
    setVersion((v) => v + 1);
  }, []);

  const setData = useCallback((updater: T | ((prev: T) => T)) => {
    setState((current) => {
      const checkEmpty = isEmptyRef.current;
      if (typeof updater === "function") {
        if (current.status !== "success") return current;
        const next = (updater as (prev: T) => T)(current.data);
        if (checkEmpty?.(next)) return { status: "empty" };
        return { status: "success", data: next };
      }
      if (checkEmpty?.(updater)) return { status: "empty" };
      return { status: "success", data: updater };
    });
  }, []);

  useEffect(() => {
    let active = true;
    setState({ status: "loading" });
    loader()
      .then((result) => {
        if (!active) return;
        if (isEmptyRef.current?.(result)) {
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
  }, [loader, version]);

  return { state, reload, setData };
}
