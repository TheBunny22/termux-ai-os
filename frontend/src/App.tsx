import { AppShell } from "./components/layout/AppShell";
import { ToastProvider } from "./components/ui/ToastProvider";
import { AgentDetailsPage } from "./features/agents/AgentDetailsPage";
import { AgentFormPage } from "./features/agents/AgentFormPage";
import { AgentWizardPage } from "./features/agents/AgentWizardPage";
import { AgentsPage } from "./features/agents/AgentsPage";
import { BrowserPage } from "./features/browser/BrowserPage";
import { AuthProvider, useAuth } from "./features/auth/AuthContext";
import { AuthGatePage } from "./features/auth/AuthGatePage";
import { ConsolePage } from "./features/console/ConsolePage";
import { ControlPage } from "./features/control/ControlPage";
import { LogsPage } from "./features/logs/LogsPage";
import { McpPage } from "./features/mcp/McpPage";
import { MemoryContextPage } from "./features/memory/MemoryContextPage";
import { OverviewPage } from "./features/overview/OverviewPage";
import { PluginsPage } from "./features/plugins/PluginsPage";
import { ProvidersPage } from "./features/providers/ProvidersPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import { SkillsPage } from "./features/skills/SkillsPage";
import { SystemPage } from "./features/system/SystemPage";
import { WorkflowsPage } from "./features/workflows/WorkflowsPage";
import { useRouter, type RouteMatch } from "./hooks/useRouter";
import { WebSocketProvider } from "./hooks/useWebSocket";

function getHeaderMeta(route: RouteMatch): {
  title: string;
  subtitle: string;
  activeNavId: string;
} {
  switch (route.page) {
    case "overview":
      return {
        title: "System Overview",
        subtitle: "Live FastAPI control plane & SQLite registry summary",
        activeNavId: "overview",
      };
    case "agents":
      return {
        title: "Agent Manager",
        subtitle: "Agent registry, supervision lifecycle & workspace configuration",
        activeNavId: "agents",
      };
    case "agent-new":
      return {
        title: "Create Agent",
        subtitle: "Start from a template, a copy, or a file, and review every setting",
        activeNavId: "agents",
      };
    case "agent-details":
      return {
        title: "Agent Details",
        subtitle: "Persisted configuration and default-deny tool permissions",
        activeNavId: "agents",
      };
    case "agent-edit":
      return {
        title: "Edit Agent",
        subtitle: "Update agent configuration in SQLite",
        activeNavId: "agents",
      };
    case "providers":
      return {
        title: "Provider Manager",
        subtitle: "Interchangeable adapters with AES-256-GCM encrypted keys",
        activeNavId: "providers",
      };
    case "skills":
      return {
        title: "Skills",
        subtitle: "Reviewed instructions your agents load when a task needs them",
        activeNavId: "skills",
      };
    case "plugins":
      return {
        title: "Plugin Manager",
        subtitle: "SHA-256 manifest discovery & admin approval registry",
        activeNavId: "plugins",
      };
    case "mcp":
      return {
        title: "MCP Manager",
        subtitle: "Allowlisted Model Context Protocol server registry",
        activeNavId: "mcp",
      };
    case "console":
      return {
        title: "Interactive Console",
        subtitle: "Live WebSocket streaming, execution status, and run history",
        activeNavId: "console",
      };
    case "browser":
      return {
        title: "Browser",
        subtitle: "SSRF-guarded search and plain-text page inspection",
        activeNavId: "browser",
      };
    case "control":
      return {
        title: "Control Center",
        subtitle: "Ask about the app, its agents, and its problems",
        activeNavId: "control",
      };
    case "workflows":
      return {
        title: "Live Workflows",
        subtitle: "Interactive agent pipeline, tool connections, and execution flow",
        activeNavId: "workflows",
      };
    case "memory":
      return {
        title: "Memory & Context",
        subtitle: "Segmented token budgets, compaction, and persistent agent knowledge",
        activeNavId: "memory",
      };
    case "logs":
      return {
        title: "Activity & Events",
        subtitle: "Live SQLite operational logs and administrative audit trail",
        activeNavId: "logs",
      };
    case "system":
      return {
        title: "System Monitoring",
        subtitle: "Live host info, SQLite footprint, and disk telemetry",
        activeNavId: "system",
      };
    case "settings":
      return {
        title: "Settings & Security",
        subtitle: "Account, appearance, runtime limits, API tokens, and backups",
        activeNavId: "settings",
      };
  }
}

function AuthenticatedApp() {
  const { status } = useAuth();
  const { route, navigate } = useRouter();

  if (status !== "authenticated") {
    return <AuthGatePage />;
  }

  const meta = getHeaderMeta(route);

  return (
    <WebSocketProvider enabled={status === "authenticated"}>
      <AppShell
        title={meta.title}
        subtitle={meta.subtitle}
        activeNavId={meta.activeNavId}
        onNavigate={navigate}
      >
        {route.page === "overview" ? <OverviewPage onNavigate={navigate} /> : null}
        {route.page === "agents" ? <AgentsPage onNavigate={navigate} /> : null}
        {route.page === "agent-new" ? (
          <AgentWizardPage
            key={route.copyFrom ?? "new"}
            copyFrom={route.copyFrom}
            onNavigate={navigate}
          />
        ) : null}
        {route.page === "agent-details" ? (
          <AgentDetailsPage agentId={route.agentId} onNavigate={navigate} />
        ) : null}
        {route.page === "agent-edit" ? (
          <AgentFormPage agentId={route.agentId} onNavigate={navigate} />
        ) : null}
        {route.page === "providers" ? <ProvidersPage /> : null}
        {route.page === "skills" ? <SkillsPage /> : null}
        {route.page === "plugins" ? <PluginsPage /> : null}
        {route.page === "mcp" ? <McpPage /> : null}
        {route.page === "console" ? (
          <ConsolePage
            initialAgentId={route.agentId}
            onSelectAgent={(id) => navigate(`/agents/${id}/console`)}
          />
        ) : null}
        {route.page === "browser" ? <BrowserPage /> : null}
        {route.page === "control" ? <ControlPage onNavigate={navigate} /> : null}
        {route.page === "workflows" ? <WorkflowsPage onNavigate={navigate} /> : null}
        {route.page === "memory" ? <MemoryContextPage /> : null}
        {route.page === "logs" ? <LogsPage /> : null}
        {route.page === "system" ? <SystemPage /> : null}
        {route.page === "settings" ? <SettingsPage /> : null}
      </AppShell>
    </WebSocketProvider>
  );
}

export function App() {
  return (
    <ToastProvider>
      <AuthProvider>
        <AuthenticatedApp />
      </AuthProvider>
    </ToastProvider>
  );
}

export default App;
