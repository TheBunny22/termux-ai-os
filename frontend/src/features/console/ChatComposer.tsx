import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { SendIcon, StopIcon } from "../../components/ui/Icons";

interface ChatComposerProps {
  value: string;
  onChange: (next: string) => void;
  onSubmit: (event: FormEvent) => void;
  onCancel: () => void;
  isRunning: boolean;
  submitting: boolean;
  disabled: boolean;
  placeholder: string;
  error: string;
  focusRef?: React.MutableRefObject<HTMLTextAreaElement | null>;
  modeToggle?: {
    mode: "auto" | "approval";
    busy: boolean;
    onChange: (next: "auto" | "approval") => void;
  };
}

export function ChatComposer({
  value,
  onChange,
  onSubmit,
  onCancel,
  isRunning,
  submitting,
  disabled,
  placeholder,
  error,
  focusRef,
  modeToggle,
}: ChatComposerProps) {
  const localRef = useRef<HTMLTextAreaElement | null>(null);
  const [isNarrowViewport, setIsNarrowViewport] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const media = window.matchMedia("(max-width: 899px)");
    const update = () => setIsNarrowViewport(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  const setRef = (el: HTMLTextAreaElement | null) => {
    localRef.current = el;
    if (focusRef) focusRef.current = el;
  };

  useEffect(() => {
    const el = localRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 144)}px`;
  }, [value]);

  useEffect(() => {
    const vv = typeof window !== "undefined" ? window.visualViewport : null;
    if (!vv) return;
    const onResize = () => {
      const el = localRef.current;
      if (el && document.activeElement === el) {
        el.scrollIntoView({ block: "nearest" });
      }
    };
    vv.addEventListener("resize", onResize);
    return () => vv.removeEventListener("resize", onResize);
  }, []);

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      // On touch devices with narrow viewports, let Return insert a newline naturally.
      const isNarrowTouch =
        typeof window !== "undefined" &&
        typeof window.matchMedia === "function" &&
        window.matchMedia("(pointer: coarse) and (max-width: 899px)").matches;
      if (isNarrowTouch) return;
      event.preventDefault();
      if (!isRunning && !submitting && !disabled && value.trim()) {
        event.currentTarget.form?.requestSubmit();
      }
    }
  };

  return (
    <div className="chat-composer-dock">
      <form className="chat-composer-pill" onSubmit={onSubmit} noValidate>
        <textarea
          ref={setRef}
          rows={1}
          className="chat-composer-input"
          aria-label="Prompt message"
          placeholder={placeholder}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={isRunning || submitting || disabled}
        />

        {isRunning ? (
          <button
            type="button"
            className="chat-composer-btn chat-composer-stop"
            style={{ transition: "opacity 150ms ease, transform 150ms ease, background-color 150ms ease" }}
            onClick={onCancel}
            aria-label="Stop generation"
            title="Stop generation"
          >
            <StopIcon width="15" height="15" />
          </button>
        ) : (
          <button
            type="submit"
            className="chat-composer-btn chat-composer-send"
            style={{ transition: "opacity 150ms ease, transform 150ms ease, background-color 150ms ease" }}
            disabled={submitting || disabled}
            aria-busy={submitting}
            aria-label="Send"
            title={submitting ? "Sending message…" : "Send message"}
          >
            <SendIcon width="16" height="16" />
          </button>
        )}
      </form>

      {modeToggle || error || value.length > 1000 || !isNarrowViewport ? (
        <div className="chat-composer-status">
          <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
            {modeToggle ? (
              <div
                role="group"
                aria-label="Tool execution mode"
                style={{
                  display: "inline-flex",
                  borderRadius: 999,
                  border: "1px solid var(--border-subtle, rgba(148,163,184,.25))",
                  overflow: "hidden",
                  flexShrink: 0,
                }}
              >
                {(["auto", "approval"] as const).map((opt) => {
                  const active = modeToggle.mode === opt;
                  return (
                    <button
                      key={opt}
                      type="button"
                      disabled={modeToggle.busy}
                      aria-pressed={active}
                      onClick={() => {
                        if (!active) modeToggle.onChange(opt);
                      }}
                      style={{
                        border: 0,
                        padding: "3px 9px",
                        fontSize: 11,
                        fontWeight: active ? 600 : 500,
                        cursor: modeToggle.busy ? "wait" : "pointer",
                        background: active
                          ? "var(--accent, #2563eb)"
                          : "transparent",
                        color: active ? "#fff" : "var(--text-muted, #94a3b8)",
                      }}
                    >
                      {opt === "auto" ? "Auto" : "Approval"}
                    </button>
                  );
                })}
              </div>
            ) : null}
            {error ? (
              <p className="field-error" role="alert">
                {error}
              </p>
            ) : !isNarrowViewport ? (
              <span className="chat-turn-time" style={{ opacity: 0.78 }}>
                Enter to send · Shift+Enter for new line
              </span>
            ) : null}
          </div>
          {value.length > 1000 ? (
            <span className="chat-turn-time mono">{value.length} / 16000</span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
