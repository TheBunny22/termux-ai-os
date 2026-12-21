import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { BackendModelInfo } from "../../api/modules/controlPlane";
import { RefreshIcon } from "./Icons";

interface ModelPickerProps {
  id: string;
  value: string;
  onChange: (value: string) => void;
  models: BackendModelInfo[];
  loading: boolean;
  error: string | null;
  providerSelected: boolean;
  onRefresh: () => void;
  placeholder?: string;
}

export function ModelPicker({
  id,
  value,
  onChange,
  models,
  loading,
  error,
  providerSelected,
  onRefresh,
  placeholder = "Select or type model ID",
}: ModelPickerProps) {
  const listboxId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const [open, setOpen] = useState(false);
  const [filterQuery, setFilterQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(-1);

  useEffect(() => {
    const handleOutside = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
        setFilterQuery("");
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  const filteredModels = useMemo(() => {
    const q = filterQuery.trim().toLowerCase();
    if (!q) return models;
    return models.filter(
      (m) => m.id.toLowerCase().includes(q) || m.name.toLowerCase().includes(q),
    );
  }, [models, filterQuery]);

  const openDropdown = () => {
    setFilterQuery("");
    setActiveIndex(-1);
    setOpen(true);
  };

  const selectModel = (modelId: string) => {
    onChange(modelId);
    setOpen(false);
    setFilterQuery("");
    setActiveIndex(-1);
    inputRef.current?.focus();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) {
        openDropdown();
        return;
      }
      setActiveIndex((prev) =>
        filteredModels.length === 0 ? -1 : Math.min(prev + 1, filteredModels.length - 1),
      );
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) return;
      setActiveIndex((prev) => Math.max(prev - 1, 0));
    } else if (event.key === "Enter" && open && activeIndex >= 0) {
      const choice = filteredModels[activeIndex];
      if (choice) {
        event.preventDefault();
        selectModel(choice.id);
      }
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      setOpen(false);
      setFilterQuery("");
    }
  };

  return (
    <div ref={rootRef} className="combobox-root">
      <div className="combobox-row">
        <div className="combobox-control">
          <input
            ref={inputRef}
            id={id}
            type="text"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={open}
            aria-controls={listboxId}
            aria-activedescendant={
              open && activeIndex >= 0 ? `${listboxId}-opt-${activeIndex}` : undefined
            }
            autoComplete="off"
            spellCheck={false}
            className="input mono combobox-input"
            value={value}
            placeholder={loading ? "Loading models…" : placeholder}
            onFocus={openDropdown}
            onClick={() => {
              if (!open) openDropdown();
            }}
            onChange={(e) => {
              onChange(e.target.value);
              setFilterQuery(e.target.value);
              setActiveIndex(-1);
              if (!open) setOpen(true);
            }}
            onKeyDown={handleKeyDown}
          />
          <button
            type="button"
            className="combobox-chevron"
            aria-label={open ? "Close model list" : "Open model list"}
            tabIndex={-1}
            onClick={() => {
              if (open) {
                setOpen(false);
                setFilterQuery("");
              } else {
                openDropdown();
                inputRef.current?.focus();
              }
            }}
          >
            <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
              <path
                d={open ? "M4 10l4-4 4 4" : "M4 6l4 4 4-4"}
                stroke="currentColor"
                strokeWidth="1.75"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </button>
        </div>

        <button
          type="button"
          className="btn btn-secondary btn-compact combobox-refresh"
          disabled={!providerSelected || loading}
          aria-label="Refresh models"
          title="Reload models from provider"
          onClick={() => {
            onRefresh();
            openDropdown();
          }}
        >
          <RefreshIcon />
          <span>{loading ? "Loading…" : "Refresh"}</span>
        </button>
      </div>

      {open ? (
        <div id={listboxId} role="listbox" aria-label="Available models" className="combobox-menu">
          {!providerSelected ? (
            <div className="combobox-status">Select a provider adapter to load models.</div>
          ) : loading ? (
            <div className="combobox-status">Loading models from provider…</div>
          ) : error ? (
            <div className="combobox-status combobox-status-error">
              <span>{error}</span>
              <button type="button" className="link-btn" onClick={onRefresh}>
                Retry
              </button>
            </div>
          ) : filteredModels.length === 0 ? (
            <div className="combobox-status">
              {models.length === 0
                ? "No models returned by this provider. You can type a model ID manually."
                : `No models match "${filterQuery}". Press Tab or keep typing to use it as a custom ID.`}
            </div>
          ) : (
            filteredModels.map((item, idx) => {
              const selected = item.id === value;
              const active = idx === activeIndex;
              return (
                <button
                  key={item.id}
                  id={`${listboxId}-opt-${idx}`}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  className={`combobox-option${selected ? " combobox-option-selected" : ""}${active ? " combobox-option-active" : ""}`}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    selectModel(item.id);
                  }}
                >
                  <span className="combobox-option-main mono">{item.id}</span>
                  {selected ? <span className="combobox-check">Selected</span> : null}
                </button>
              );
            })
          )}
        </div>
      ) : null}

      {!open && error && providerSelected ? (
        <p className="field-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
