import { useEffect, useRef, type FormEvent, type KeyboardEvent } from "react";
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
}: ChatComposerProps) {
  const localRef = useRef<HTMLTextAreaElement | null>(null);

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
            onClick={onCancel}
            aria-label="Stop generation"
            title="Stop"
          >
            <StopIcon width="15" height="15" />
          </button>
        ) : (
          <button
            type="submit"
            className="chat-composer-btn chat-composer-send"
            disabled={submitting || disabled}
            aria-label="Send"
            title="Send message"
          >
            <SendIcon width="16" height="16" />
          </button>
        )}
      </form>

      {error || value.length > 1000 ? (
        <div className="chat-composer-status">
          {error ? (
            <p className="field-error" role="alert">
              {error}
            </p>
          ) : (
            <span />
          )}
          {value.length > 1000 ? (
            <span className="chat-turn-time mono">{value.length} / 16000</span>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
