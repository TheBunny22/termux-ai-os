import { useCallback, useEffect, useState } from "react";

export type RouteMatch =
  | { page: "overview" }
  | { page: "agents" }
  | { page: "agent-new"; copyFrom?: string }
  | { page: "agent-details"; agentId: string }
  | { page: "agent-edit"; agentId: string }
  | { page: "providers" }
  | { page: "skills" }
  | { page: "plugins" }
  | { page: "mcp" }
  | { page: "console"; agentId?: string }
  | { page: "browser" }
  | { page: "control" }
  | { page: "workflows"; agentId?: string }
  | { page: "memory"; agentId?: string }
  | { page: "logs" }
  | { page: "system" }
  | { page: "settings" };

export function parseRoute(pathname: string): RouteMatch {
  const clean = pathname.replace(/\/+$/, "") || "/";

  if (clean === "/") return { page: "overview" };
  if (clean === "/agents") return { page: "agents" };
  if (clean === "/agents/new") return { page: "agent-new" };

  const editMatch = clean.match(/^\/agents\/([^/]+)\/edit$/);
  if (editMatch?.[1]) return { page: "agent-edit", agentId: decodeURIComponent(editMatch[1]) };

  const copyMatch = clean.match(/^\/agents\/([^/]+)\/copy$/);
  if (copyMatch?.[1]) return { page: "agent-new", copyFrom: decodeURIComponent(copyMatch[1]) };

  const agentConsoleMatch = clean.match(/^\/agents\/([^/]+)\/console$/);
  if (agentConsoleMatch?.[1]) {
    return { page: "console", agentId: decodeURIComponent(agentConsoleMatch[1]) };
  }

  const detailMatch = clean.match(/^\/agents\/([^/]+)$/);
  if (detailMatch?.[1]) {
    return { page: "agent-details", agentId: decodeURIComponent(detailMatch[1]) };
  }

  if (clean === "/providers") return { page: "providers" };
  if (clean === "/skills") return { page: "skills" };
  if (clean === "/plugins") return { page: "plugins" };
  if (clean === "/mcp") return { page: "mcp" };
  if (clean === "/console") return { page: "console" };
  if (clean === "/browser") return { page: "browser" };
  if (clean === "/control") return { page: "control" };
  if (clean === "/workflows") return { page: "workflows" };
  if (clean === "/memory") return { page: "memory" };
  if (clean === "/logs") return { page: "logs" };
  if (clean === "/system") return { page: "system" };
  if (clean === "/settings") return { page: "settings" };

  return { page: "overview" };
}

export function useRouter() {
  const [pathname, setPathname] = useState<string>(() =>
    typeof window !== "undefined" ? window.location.pathname : "/",
  );

  useEffect(() => {
    const handlePopState = () => {
      setPathname(window.location.pathname);
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const navigate = useCallback((to: string) => {
    if (window.location.pathname === to) {
      return;
    }
    window.history.pushState(null, "", to);
    setPathname(to);
    window.scrollTo?.({ top: 0, behavior: "auto" });
  }, []);

  return {
    pathname,
    route: parseRoute(pathname),
    navigate,
  };
}
