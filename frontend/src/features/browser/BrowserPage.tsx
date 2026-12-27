import { useState, type FormEvent } from "react";
import { apiPost } from "../../api/http";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import {
  ChevronLeftIcon,
  CloseIcon,
  PlusIcon,
  RefreshIcon,
  SearchIcon,
  ShieldIcon,
} from "../../components/ui/Icons";

interface SearchResult {
  title?: string;
  url?: string;
  snippet?: string;
}

interface SearchResponse {
  results?: SearchResult[];
}

interface FetchResponse {
  url?: string;
  title?: string;
  content?: string;
  text?: string;
}

type TabView =
  | { kind: "empty" }
  | { kind: "search"; query: string; results: SearchResult[] }
  | { kind: "page"; url: string; title: string; content: string };

interface BrowserTab {
  id: string;
  label: string;
  input: string;
  history: string[];
  historyIndex: number;
  view: TabView;
  loading: boolean;
  error: string;
}

function makeTab(id: string): BrowserTab {
  return {
    id,
    label: "New tab",
    input: "",
    history: [],
    historyIndex: -1,
    view: { kind: "empty" },
    loading: false,
    error: "",
  };
}

function isUrlInput(raw: string): boolean {
  const s = raw.trim();
  return /^https?:\/\//i.test(s) || (/^[a-z0-9-]+(\.[a-z0-9-]+)+\b/i.test(s) && !s.includes(" "));
}

function normalizeUrl(raw: string): string {
  const s = raw.trim();
  return /^https?:\/\//i.test(s) ? s : `https://${s}`;
}

export function BrowserPage() {
  const [tabs, setTabs] = useState<BrowserTab[]>(() => [makeTab("tab-1")]);
  const [activeId, setActiveId] = useState("tab-1");
  const [nextSeq, setNextSeq] = useState(2);

  const active = tabs.find((t) => t.id === activeId) ?? tabs[0]!;

  const updateTab = (id: string, fn: (tab: BrowserTab) => BrowserTab) => {
    setTabs((prev) => prev.map((t) => (t.id === id ? fn(t) : t)));
  };

  const runTarget = async (tabId: string, rawInput: string, pushHistory: boolean) => {
    const target = rawInput.trim();
    if (!target) return;

    updateTab(tabId, (t) => ({
      ...t,
      input: target,
      loading: true,
      error: "",
      history: pushHistory ? [...t.history.slice(0, t.historyIndex + 1), target] : t.history,
      historyIndex: pushHistory ? t.historyIndex + 1 : t.historyIndex,
    }));

    try {
      if (isUrlInput(target)) {
        const url = normalizeUrl(target);
        const res = await apiPost<FetchResponse>("/api/v1/browser/fetch", { url });
        const title = res.title?.trim() || url;
        const content = res.content ?? res.text ?? "";
        updateTab(tabId, (t) => ({
          ...t,
          label: title.slice(0, 22),
          input: res.url ?? url,
          loading: false,
          view: { kind: "page", url: res.url ?? url, title, content },
        }));
      } else {
        const res = await apiPost<SearchResponse>("/api/v1/browser/search", {
          query: target,
          max_results: 8,
        });
        updateTab(tabId, (t) => ({
          ...t,
          label: target.slice(0, 22),
          loading: false,
          view: { kind: "search", query: target, results: res.results ?? [] },
        }));
      }
    } catch (err) {
      updateTab(tabId, (t) => ({
        ...t,
        loading: false,
        error: err instanceof Error ? err.message : "Could not load page.",
      }));
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void runTarget(active.id, active.input, true);
  };

  const handleNewTab = () => {
    const id = `tab-${nextSeq}`;
    setNextSeq((n) => n + 1);
    setTabs((prev) => [...prev, makeTab(id)]);
    setActiveId(id);
  };

  const handleCloseTab = (id: string) => {
    if (tabs.length === 1) {
      setTabs([makeTab("tab-1")]);
      setActiveId("tab-1");
      return;
    }
    const next = tabs.filter((t) => t.id !== id);
    setTabs(next);
    if (activeId === id) setActiveId(next[next.length - 1]!.id);
  };

  const handleBack = () => {
    if (active.historyIndex <= 0) return;
    const idx = active.historyIndex - 1;
    const target = active.history[idx]!;
    updateTab(active.id, (t) => ({ ...t, historyIndex: idx }));
    void runTarget(active.id, target, false);
  };

  const handleForward = () => {
    if (active.historyIndex >= active.history.length - 1) return;
    const idx = active.historyIndex + 1;
    const target = active.history[idx]!;
    updateTab(active.id, (t) => ({ ...t, historyIndex: idx }));
    void runTarget(active.id, target, false);
  };

  return (
    <div className="page-stack">
      <div className="trust-notice" role="note">
        <ShieldIcon />
        <span>
          Safe Termux browser: pages are fetched through the backend SSRF guard (private/local IPs
          blocked) and displayed as plain text so webpages cannot execute scripts or override agents.
        </span>
      </div>

      <div className="grouped-card">
        <div className="grouped-row" style={{ flexWrap: "wrap", gap: "6px" }}>
          <div className="action-group" role="tablist" aria-label="Browser tabs">
            {tabs.map((tab) => (
              <div key={tab.id} className="action-group" style={{ gap: "2px" }}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={tab.id === active.id}
                  className={`btn btn-compact ${tab.id === active.id ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setActiveId(tab.id)}
                >
                  {tab.label}
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={`Close ${tab.label}`}
                  onClick={() => handleCloseTab(tab.id)}
                >
                  <CloseIcon width="12" height="12" />
                </button>
              </div>
            ))}
            <button
              type="button"
              className="btn btn-secondary btn-compact"
              aria-label="New tab"
              onClick={handleNewTab}
            >
              <PlusIcon width="14" height="14" />
            </button>
          </div>
        </div>

        <form className="grouped-row" onSubmit={handleSubmit} noValidate>
          <div className="action-group" style={{ width: "100%", flexWrap: "nowrap" }}>
            <button
              type="button"
              className="icon-btn"
              aria-label="Back"
              disabled={active.historyIndex <= 0}
              onClick={handleBack}
            >
              <ChevronLeftIcon />
            </button>
            <button
              type="button"
              className="icon-btn"
              aria-label="Forward"
              disabled={active.historyIndex >= active.history.length - 1}
              onClick={handleForward}
            >
              <span style={{ display: "inline-flex", transform: "rotate(180deg)" }}>
                <ChevronLeftIcon />
              </span>
            </button>
            <button
              type="button"
              className="icon-btn"
              aria-label="Reload"
              disabled={!active.input.trim() || active.loading}
              onClick={() => void runTarget(active.id, active.input, false)}
            >
              <RefreshIcon />
            </button>
            <input
              type="text"
              className="input"
              aria-label="URL or search query"
              placeholder="Search or enter https://example.com"
              value={active.input}
              onChange={(e) => updateTab(active.id, (t) => ({ ...t, input: e.target.value }))}
              style={{ flex: 1, minWidth: 0 }}
            />
            <button
              type="submit"
              className="btn btn-primary btn-compact"
              disabled={!active.input.trim() || active.loading}
            >
              <SearchIcon width="14" height="14" />
              <span>Go</span>
            </button>
          </div>
        </form>
      </div>

      <div className="grouped-card">
        {active.loading ? (
          <LoadingState label="Fetching safely via Termux AI OS…" />
        ) : active.error ? (
          <ErrorState
            message={active.error}
            onRetry={() => void runTarget(active.id, active.input, false)}
          />
        ) : active.view.kind === "empty" ? (
          <EmptyState
            title="Start browsing or searching"
            description="Enter a search query or a public https:// URL above. Agents use the same SSRF-guarded web_search and web_fetch tools."
          />
        ) : active.view.kind === "search" ? (
          <ul className="grouped-list">
            {active.view.results.length === 0 ? (
              <li className="grouped-row">
                <span className="text-muted-sm">No results for “{active.view.query}”.</span>
              </li>
            ) : (
              active.view.results.map((item, idx) => (
                <li key={`${item.url ?? idx}`} className="agent-row">
                  <div className="agent-row-info">
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => item.url && void runTarget(active.id, item.url, true)}
                    >
                      {item.title || item.url}
                    </button>
                    <p className="agent-row-desc">{item.snippet}</p>
                    <span className="text-muted-sm mono">{item.url}</span>
                  </div>
                </li>
              ))
            )}
          </ul>
        ) : (
          <div style={{ padding: "12px 16px" }}>
            <h2 style={{ margin: "0 0 4px" }}>{active.view.title}</h2>
            <p className="text-muted-sm mono" style={{ marginBottom: "12px" }}>
              {active.view.url}
            </p>
            <pre className="skill-instructions">{active.view.content || "No readable text found."}</pre>
          </div>
        )}
      </div>
    </div>
  );
}
