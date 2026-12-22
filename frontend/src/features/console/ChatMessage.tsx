import { useState } from "react";
import type { BackendMessage } from "../../api/modules/controlPlane";
import {
  AgentsIcon,
  CheckIcon,
  CopyIcon,
  RefreshIcon,
  StopIcon,
  VolumeIcon,
} from "../../components/ui/Icons";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { formatRelativeTime } from "../../utils/format";
import { ChatMarkdown } from "./ChatMarkdown";
import { ToolActivityCard } from "./ToolActivityCard";

interface ChatMessageProps {
  message: BackendMessage;
  agentName: string;
  onRetry?: (() => void) | undefined;
  isSpeaking?: boolean;
  onToggleSpeak?: (() => void) | undefined;
}

function formatIsoTimestamp(value: string): string {
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? value : new Date(parsed).toISOString();
}

function CopyIconButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard?.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard may be restricted on non-HTTPS origins.
    }
  };

  return (
    <button
      type="button"
      className="chat-action-icon"
      style={{ minWidth: "32px", minHeight: "32px" }}
      onClick={handleCopy}
      aria-label={copied ? "Message copied" : "Copy message"}
      title={copied ? "Copied" : "Copy"}
    >
      {copied ? <CheckIcon width="14" height="14" /> : <CopyIcon width="14" height="14" />}
    </button>
  );
}

export function ChatMessage({
  message,
  agentName,
  onRetry,
  isSpeaking = false,
  onToggleSpeak,
}: ChatMessageProps) {
  if (message.role === "tool") {
    const duration =
      typeof message.metadata?.duration_ms === "number" ? message.metadata.duration_ms : null;
    const status = typeof message.metadata?.status === "string" ? message.metadata.status : "ok";
    return (
      <div className="chat-turn chat-turn-tool">
        <ToolActivityCard
          item={{
            id: message.id,
            type: status === "ok" ? "result" : "call",
            name: message.tool_name ?? "tool",
            summary: message.content,
            durationMs: duration,
          }}
        />
      </div>
    );
  }

  if (message.role === "user") {
    return (
      <article className="chat-turn chat-turn-user">
        <div className="chat-user-bubble">
          <p className="chat-user-text">{message.content}</p>
        </div>
        <div className="chat-turn-footer chat-turn-footer-user" style={{ gap: "8px", minHeight: "32px" }}>
          <span className="chat-turn-time" title={formatIsoTimestamp(message.created_at)}>
            {formatRelativeTime(message.created_at)}
          </span>
          {message.content ? <CopyIconButton text={message.content} /> : null}
        </div>
      </article>
    );
  }

  if (message.role === "system") {
    return (
      <article className="chat-turn chat-turn-system">
        <p className="chat-system-text">{message.content}</p>
      </article>
    );
  }

  const isEmpty = !message.content.trim();
  const isPartial = message.metadata?.partial === true;

  return (
    <article className="chat-turn chat-turn-assistant">
      <div className="chat-assistant-head">
        <span className="chat-assistant-avatar" aria-hidden="true">
          <AgentsIcon width="14" height="14" />
        </span>
        <span className="chat-assistant-name">{agentName}</span>
        {isPartial ? <StatusBadge label="Partial" tone="warning" /> : null}
        <span className="chat-turn-time" title={formatIsoTimestamp(message.created_at)}>
          {formatRelativeTime(message.created_at)}
        </span>
      </div>

      <div className="chat-assistant-body">
        {isEmpty ? (
          <p className="chat-empty-reply">(No text returned by the provider.)</p>
        ) : (
          <ChatMarkdown content={message.content} />
        )}
      </div>

      {(message.content || onRetry || onToggleSpeak) ? (
        <div className="chat-turn-footer chat-turn-footer-assistant" style={{ gap: "8px", minHeight: "32px" }}>
          {message.content ? <CopyIconButton text={message.content} /> : null}
          {message.content && onToggleSpeak ? (
            <button
              type="button"
              className="chat-action-icon"
              style={{ minWidth: "32px", minHeight: "32px" }}
              onClick={onToggleSpeak}
              aria-label={isSpeaking ? "Stop reading response" : "Read response aloud"}
              aria-pressed={isSpeaking}
              title={isSpeaking ? "Stop reading" : "Read aloud"}
            >
              {isSpeaking ? <StopIcon width="14" height="14" /> : <VolumeIcon width="14" height="14" />}
            </button>
          ) : null}
          {onRetry ? (
            <button
              type="button"
              className="chat-action-icon"
              style={{ minWidth: "32px", minHeight: "32px" }}
              onClick={onRetry}
              aria-label="Retry response"
              title="Retry"
            >
              <RefreshIcon width="14" height="14" />
            </button>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}
