import { useState, type ComponentType, type ReactNode } from "react";
import { useTheme } from "../../hooks/useTheme";
import { useWebSocketStatus } from "../../hooks/useWebSocket";
import {
  AgentsIcon,
  BrainIcon,
  CloseIcon,
  ConsoleIcon,
  LogsIcon,
  McpIcon,
  MoonIcon,
  MoreIcon,
  MenuIcon,
  OverviewIcon,
  PanelLeftIcon,
  PluginsIcon,
  ProvidersIcon,
  SearchIcon,
  SettingsIcon,
  ShieldIcon,
  SkillsIcon,
  SunIcon,
  SystemIcon,
  WorkflowIcon,
} from "../ui/Icons";
import { Modal } from "../ui/Modal";
import { StatusBadge } from "../ui/StatusBadge";
import { ApprovalsBanner } from "./ApprovalsBanner";

const SIDEBAR_KEY = "termux-ai-os-sidebar-collapsed";

interface NavItem {
  id: string;
  label: string;
  shortLabel: string;
  path: string;
  icon: ComponentType;
  mobilePrimary?: boolean;
}

const NAV_ITEMS: readonly NavItem[] = [
  { id: "overview", label: "Overview", shortLabel: "Overview", path: "/", icon: OverviewIcon, mobilePrimary: true },
  { id: "agents", label: "Agents", shortLabel: "Agents", path: "/agents", icon: AgentsIcon, mobilePrimary: true },
  { id: "control", label: "Control Center", shortLabel: "Control", path: "/control", icon: ShieldIcon, mobilePrimary: true },
  { id: "workflows", label: "Workflows", shortLabel: "Workflows", path: "/workflows", icon: WorkflowIcon },
  { id: "memory", label: "Memory & Context", shortLabel: "Memory", path: "/memory", icon: BrainIcon },
  { id: "console", label: "Console", shortLabel: "Console", path: "/console", icon: ConsoleIcon, mobilePrimary: true },
  { id: "browser", label: "Browser", shortLabel: "Browser", path: "/browser", icon: SearchIcon },
  { id: "logs", label: "Activity", shortLabel: "Activity", path: "/logs", icon: LogsIcon },
  { id: "providers", label: "Providers", shortLabel: "Providers", path: "/providers", icon: ProvidersIcon },
  { id: "skills", label: "Skills", shortLabel: "Skills", path: "/skills", icon: SkillsIcon },
  { id: "plugins", label: "Plugins", shortLabel: "Plugins", path: "/plugins", icon: PluginsIcon },
  { id: "mcp", label: "MCP Servers", shortLabel: "MCP", path: "/mcp", icon: McpIcon },
  { id: "system", label: "System", shortLabel: "System", path: "/system", icon: SystemIcon },
  { id: "settings", label: "Settings", shortLabel: "Settings", path: "/settings", icon: SettingsIcon },
];

interface AppShellProps {
  title: string;
  subtitle?: string;
  activeNavId: string;
  onNavigate?: (path: string) => void;
  children: ReactNode;
}

function getInitialCollapsed(): boolean {
  try {
    return window.localStorage.getItem(SIDEBAR_KEY) === "true";
  } catch {
    return false;
  }
}

export function AppShell({
  title,
  subtitle = "Termux AI OS Control Plane",
  activeNavId,
  onNavigate,
  children,
}: AppShellProps) {
  const { theme, toggleTheme } = useTheme();
  const wsStatus = useWebSocketStatus();
  const [collapsed, setCollapsed] = useState<boolean>(getInitialCollapsed);
  const [moreOpen, setMoreOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const toggleDrawer = () => setDrawerOpen((prev) => !prev);

  const nextTheme = theme === "dark" ? "light" : "dark";

  const toggleSidebar = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_KEY, String(next));
      } catch {
        // Ignore storage errors in restricted environments.
      }
      return next;
    });
  };

  const handleNavClick = (path: string, event?: React.MouseEvent<HTMLAnchorElement>) => {
    if (onNavigate) {
      event?.preventDefault();
      onNavigate(path);
    }
    setMoreOpen(false);
  };

  const primaryMobile = NAV_ITEMS.filter((i) => i.mobilePrimary);
  const secondaryMobile = NAV_ITEMS.filter((i) => !i.mobilePrimary);
  const isSecondaryActive = secondaryMobile.some((i) => i.id === activeNavId);
  const isConsole = activeNavId === "console" || activeNavId === "control";

  return (
    <div className={`app-shell ${collapsed ? "app-shell-collapsed" : ""} ${isConsole ? "app-shell-console" : ""}`}>
      <aside className={`sidebar ${collapsed ? "sidebar-collapsed" : ""}`} aria-label="Primary navigation">
        <div className="sidebar-top">
          <a
            href="/"
            className="brand"
            onClick={(e) => handleNavClick("/", e)}
            aria-label="Termux AI OS Home"
          >
            <div className="brand-mark" aria-hidden="true">
              T
            </div>
            {!collapsed ? (
              <div className="brand-text">
                <div className="brand-title">Termux AI OS</div>
                <div className="brand-subtitle">Control Plane</div>
              </div>
            ) : null}
          </a>
        </div>

        <nav className="sidebar-nav">
          <ul className="nav-list">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = item.id === activeNavId;
              return (
                <li key={item.id}>
                  <a
                    href={item.path}
                    className={`nav-item ${isActive ? "nav-item-active" : "nav-item-idle"}`}
                    aria-current={isActive ? "page" : undefined}
                    aria-label={collapsed ? item.label : undefined}
                    title={collapsed ? item.label : undefined}
                    onClick={(e) => handleNavClick(item.path, e)}
                  >
                    <span className="nav-item-label">
                      <Icon />
                      {!collapsed ? <span>{item.label}</span> : null}
                    </span>
                  </a>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="sidebar-footer">
          <button
            type="button"
            className="sidebar-collapse-btn"
            onClick={toggleSidebar}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            <PanelLeftIcon />
            {!collapsed ? <span>Collapse</span> : null}
          </button>
        </div>
      </aside>

      <div className={`main-area ${isConsole ? "main-area-console" : ""}`}>
        <header className={`topbar ${isConsole ? "topbar-compact" : ""}`}>
          <div className="topbar-inner">
            <div className="topbar-title-group">
              <div className="topbar-mobile-brand" aria-hidden="true">
                <div className="brand-mark brand-mark-sm">T</div>
              </div>
              <div className="topbar-headings">
                <h1>{title}</h1>
                {!isConsole ? <p className="topbar-subtitle">{subtitle}</p> : null}
              </div>
            </div>
            <div className="topbar-actions">
              <button
                type="button"
                className="icon-btn drawer-toggle"
                onClick={toggleDrawer}
                aria-label={drawerOpen ? "Close navigation" : "Open navigation"}
                aria-expanded={drawerOpen}
              >
                {drawerOpen ? <CloseIcon /> : <MenuIcon />}
              </button>
              <StatusBadge
                label={
                  wsStatus === "connected"
                    ? "Live"
                    : wsStatus === "reconnecting" || wsStatus === "connecting"
                      ? "Connecting"
                      : "Offline"
                }
                tone={
                  wsStatus === "connected"
                    ? "ok"
                    : wsStatus === "reconnecting" || wsStatus === "connecting"
                      ? "warning"
                      : "muted"
                }
              />
              <button
                type="button"
                className="theme-toggle"
                onClick={toggleTheme}
                aria-label={`Switch to ${nextTheme} mode`}
                aria-pressed={theme === "dark"}
                title={`Switch to ${nextTheme} mode`}
              >
                {theme === "dark" ? <SunIcon /> : <MoonIcon />}
                <span className="theme-toggle-label">
                  {theme === "dark" ? "Light" : "Dark"}
                </span>
              </button>
            </div>
          </div>
        </header>

        <main className={`content ${isConsole ? "content-console" : ""}`}>
          <ApprovalsBanner />
          {children}
        </main>
      </div>

      <nav className="mobile-tabbar" aria-label="Mobile navigation">
        {primaryMobile.map((item) => {
          const Icon = item.icon;
          const isActive = item.id === activeNavId;
          return (
            <a
              key={item.id}
              href={item.path}
              className={`tab-item ${isActive ? "tab-item-active" : ""}`}
              aria-current={isActive ? "page" : undefined}
              onClick={(e) => handleNavClick(item.path, e)}
            >
              <Icon />
              <span className="tab-label">{item.shortLabel}</span>
            </a>
          );
        })}
        <button
          type="button"
          className={`tab-item tab-button ${isSecondaryActive || moreOpen ? "tab-item-active" : ""}`}
          onClick={() => setMoreOpen(true)}
          aria-expanded={moreOpen}
          aria-label="More pages"
        >
          <MoreIcon />
          <span className="tab-label">More</span>
        </button>
      </nav>

      <Modal
        open={moreOpen}
        title="More Modules"
        description="Navigate to additional control-plane views."
        onClose={() => setMoreOpen(false)}
      >
        <div className="grouped-card">
          <ul className="grouped-list">
            {secondaryMobile.map((item) => {
              const Icon = item.icon;
              const isActive = item.id === activeNavId;
              return (
                <li key={item.id} className="grouped-row grouped-row-inline">
                  <a
                    href={item.path}
                    className={`sheet-nav-link ${isActive ? "sheet-nav-link-active" : ""}`}
                    aria-current={isActive ? "page" : undefined}
                    onClick={(e) => handleNavClick(item.path, e)}
                  >
                    <Icon />
                    <span>{item.label}</span>
                  </a>
                </li>
              );
            })}
          </ul>
        </div>
      </Modal>

      {/* Mobile navigation drawer — rendered unconditionally so nav works without JS */}
      <div
        className={`mobile-drawer-backdrop ${drawerOpen ? "" : "drawer-hidden"}`}
      >
        <div
          className="mobile-drawer"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="mobile-drawer-header">
              <button
                type="button"
                className="icon-btn"
                onClick={toggleDrawer}
                aria-label="Close navigation"
              >
                <CloseIcon />
              </button>
              <div className="brand-text">
                <div className="brand-title">Termux AI OS</div>
                <div className="brand-subtitle">Control Plane</div>
              </div>
            </div>
            <nav className="mobile-drawer-nav" aria-label="Navigation">
              <ul className="mobile-drawer-list">
                {NAV_ITEMS.map((item) => {
                  const Icon = item.icon;
                  const isActive = item.id === activeNavId;
                  return (
                    <li key={item.id}>
                      <a
                        href={item.path}
                        className={`drawer-item ${isActive ? "drawer-item-active" : ""}`}
                        aria-current={isActive ? "page" : undefined}
                        onClick={(e) => handleNavClick(item.path, e)}
                      >
                        <Icon />
                        <span>{item.label}</span>
                      </a>
                    </li>
                  );
                })}
              </ul>
            </nav>
          </div>
        </div>

      <noscript>
        <nav className="noscript-nav" aria-label="Navigation">
          <h2>Navigation</h2>
          <ul className="noscript-nav-list">
            {NAV_ITEMS.map((item) => (
              <li key={item.id} className="noscript-nav-item">
                <a href={item.path} className="noscript-nav-link">
                  {item.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </noscript>
    </div>
  );
}
