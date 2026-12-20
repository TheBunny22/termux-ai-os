import { AppShell } from "./components/layout/AppShell";
import { ToastProvider } from "./components/ui/ToastProvider";
import { AgentDetailsPage } from "./features/agents/AgentDetailsPage";
import { AgentFormPage } from "./features/agents/AgentFormPage";
import { AgentsPage } from "./features/agents/AgentsPage";
import { ConsolePage } from "./features/console/ConsolePage";
import { LogsPage } from "./features/logs/LogsPage";
import { McpPage } from "./features/mcp/McpPage";
import { OverviewPage } from "./features/overview/OverviewPage";
import { PluginsPage } from "./features/plugins/PluginsPage";
import { ProvidersPage } from "./features/providers/ProvidersPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import { SystemPage } from "./features/system/SystemPage";
import { useRouter, type RouteMatch } from "./hooks/useRouter";

function getHeaderMeta(route: RouteMatch): {
  title: string;
  subtitle: string;
  activeNavId: string;
} {
  switch (route.page) {
    case "overview":
      return {
        title: "System Overview",
        subtitle: "Live control plane health & preview fleet summary",
        activeNavId: "overview",
      };
    case "agents":
      return {
        title: "Agent Manager",
        subtitle: "Create, control, and monitor independent AI agents",
        activeNavId: "agents",
      };
    case "agent-new":
      return {
        title: "Create Agent",
        subtitle: "Configure model adapter, instructions, and supervision policy",
        activeNavId: "agents",
      };
    case "agent-details":
      return {
        title: "Agent Details",
        subtitle: "Lifecycle status, runtime process, and tool permissions",
        activeNavId: "agents",
      };
    case "agent-edit":
      return {
        title: "Edit Agent",
        subtitle: "Update agent configuration and runtime guardrails",
        activeNavId: "agents",
      };
    case "providers":
      return {
        title: "Provider Manager",
        subtitle: "Manage interchangeable model adapters & backend-only keys",
        activeNavId: "providers",
      };
    case "plugins":
      return {
        title: "Plugin Manager",
        subtitle: "Review integrity hashes, permissions, and loaded Python plugins",
        activeNavId: "plugins",
      };
    case "mcp":
      return {
        title: "MCP Manager",
        subtitle: "Connect allowlisted Model Context Protocol servers & tools",
        activeNavId: "mcp",
      };
    case "console":
      return {
        title: "Interactive Console",
        subtitle: "Communicate with agents and preview streaming responses",
        activeNavId: "console",
      };
    case "logs":
      return {
        title: "Logs & Events",
        subtitle: "Structured operational logs and administrative audit trail",
        activeNavId: "logs",
      };
    case "system":
      return {
        title: "System Monitoring",
        subtitle: "Host metrics, SQLite footprint, and supervised worker processes",
        activeNavId: "system",
      };
    case "settings":
      return {
        title: "Settings & Security",
        subtitle: "Appearance, runtime limits, scoped tokens, and backups",
        activeNavId: "settings",
      };
  }
}

export function App() {
  const { route, navigate } = useRouter();
  const meta = getHeaderMeta(route);

  return (
    <ToastProvider>
      <AppShell
        title={meta.title}
        subtitle={meta.subtitle}
        activeNavId={meta.activeNavId}
        onNavigate={navigate}
      >
        {route.page === "overview" ? <OverviewPage onNavigate={navigate} /> : null}
        {route.page === "agents" ? <AgentsPage onNavigate={navigate} /> : null}
        {route.page === "agent-new" ? <AgentFormPage onNavigate={navigate} /> : null}
        {route.page === "agent-details" ? (
          <AgentDetailsPage agentId={route.agentId} onNavigate={navigate} />
        ) : null}
        {route.page === "agent-edit" ? (
          <AgentFormPage agentId={route.agentId} onNavigate={navigate} />
        ) : null}
        {route.page === "providers" ? <ProvidersPage /> : null}
        {route.page === "plugins" ? <PluginsPage /> : null}
        {route.page === "mcp" ? <McpPage /> : null}
        {route.page === "console" ? (
          <ConsolePage
            initialAgentId={route.agentId}
            onSelectAgent={(id) => navigate(`/agents/${id}/console`)}
          />
        ) : null}
        {route.page === "logs" ? <LogsPage /> : null}
        {route.page === "system" ? <SystemPage /> : null}
        {route.page === "settings" ? <SettingsPage /> : null}
      </AppShell>
    </ToastProvider>
  );
}

export default App;
