"""Context-window estimation, priority token budgeting, and safe compaction."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from app.core.history import repair_tool_pairs
from app.core.intelligence import ContextConfig
from app.providers.base import ChatMessage, ToolSpec


def estimate_tokens(text: str) -> int:
    """Lightweight Termux-safe heuristic (~4 chars/token)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def estimate_message_tokens(msg: ChatMessage) -> int:
    total = 4 + estimate_tokens(msg.content)
    if msg.tool_calls:
        for tc in msg.tool_calls:
            total += estimate_tokens(tc.name) + estimate_tokens(
                json.dumps(tc.arguments, default=str)
            )
    return total


def estimate_tools_tokens(tools: list[ToolSpec]) -> int:
    if not tools:
        return 0
    return sum(
        estimate_tokens(t.name)
        + estimate_tokens(t.description)
        + estimate_tokens(json.dumps(t.input_schema, default=str))
        + 12
        for t in tools
    )


@dataclass
class ContextMetrics:
    context_window: int
    max_output_tokens: int
    safety_margin: int
    system_tokens: int
    memory_tokens: int
    tool_tokens: int
    history_tokens: int
    current_user_tokens: int
    estimated_input_tokens: int
    available_budget: int
    compactions: int = 0
    overflow_warning: bool = False
    estimated: bool = True
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "safety_margin": self.safety_margin,
            "system_tokens": self.system_tokens,
            "memory_tokens": self.memory_tokens,
            "tool_tokens": self.tool_tokens,
            "history_tokens": self.history_tokens,
            "current_user_tokens": self.current_user_tokens,
            "estimated_input_tokens": self.estimated_input_tokens,
            "available_budget": self.available_budget,
            "compactions": self.compactions,
            "overflow_warning": self.overflow_warning,
            "estimated": self.estimated,
            "notes": list(self.notes),
        }


@dataclass
class BuiltContext:
    messages: list[ChatMessage]
    metrics: ContextMetrics
    summary: str | None = None


def _compact_tool_text(content: str, max_chars: int = 1200) -> str:
    if len(content) <= max_chars:
        return content
    return (
        f"{content[:max_chars]}\n… [truncated {len(content) - max_chars} chars for context budget]"
    )


def summarize_messages(
    dropped: list[ChatMessage],
    *,
    original_task: str,
    completed_steps: list[str] | None = None,
    pending_steps: list[str] | None = None,
) -> str:
    """Deterministic structured summary (zero extra LLM round-trip on Termux)."""
    lines: list[str] = [f"Task: {original_task[:240]}"]
    if completed_steps:
        lines.append("Completed: " + "; ".join(s[:80] for s in completed_steps[:8]))
    if pending_steps:
        lines.append("Pending: " + "; ".join(s[:80] for s in pending_steps[:8]))
    snippets: list[str] = []
    seen: set[str] = set()
    for msg in dropped:
        text = msg.content.strip().replace("\n", " ")
        if not text:
            continue
        short = text[:160]
        if short in seen:
            continue
        seen.add(short)
        label = f"tool({msg.tool_name})" if msg.role == "tool" and msg.tool_name else msg.role
        snippets.append(f"- {label}: {short}")
        if len(snippets) >= 6:
            break
    if snippets:
        lines.append("Earlier context:")
        lines.extend(snippets)
    return "\n".join(lines)


class TokenBudgetManager:
    """Allocates context-window tokens with priority protection for system & user messages."""

    def build(
        self,
        *,
        config: ContextConfig,
        system_prompt: str,
        memory_block: str,
        history: list[ChatMessage],
        current_user: str,
        tools: list[ToolSpec],
        completed_steps: list[str] | None = None,
        pending_steps: list[str] | None = None,
    ) -> BuiltContext:
        tool_tokens = estimate_tools_tokens(tools)
        input_limit = max(
            512,
            config.context_window - config.max_output_tokens - config.safety_margin - tool_tokens,
        )

        system_msg = ChatMessage(role="system", content=system_prompt) if system_prompt else None
        system_tokens = estimate_message_tokens(system_msg) if system_msg else 0
        user_msg = ChatMessage(role="user", content=current_user)
        user_tokens = estimate_message_tokens(user_msg)

        memory_msg: ChatMessage | None = None
        memory_tokens = 0
        notes: list[str] = []
        compactions = 0

        if memory_block.strip():
            mem_budget = max(
                0, min(config.memory_reserve, input_limit - system_tokens - user_tokens)
            )
            trimmed_mem = memory_block.strip()
            if mem_budget > 0 and estimate_tokens(trimmed_mem) > mem_budget:
                char_cap = max(120, mem_budget * 4)
                trimmed_mem = trimmed_mem[:char_cap] + "\n…"
                compactions += 1
                notes.append("Trimmed retrieved memory to fit memory budget.")
            if mem_budget > 0:
                memory_msg = ChatMessage(role="system", content=trimmed_mem)
                memory_tokens = estimate_message_tokens(memory_msg)
            else:
                notes.append("Omitted memory block due to tight context budget.")

        remaining_for_history = max(
            0,
            min(
                config.history_budget,
                input_limit - system_tokens - memory_tokens - user_tokens,
            ),
        )

        # Keep most recent history messages within remaining budget; compact tool outputs & dupes.
        kept: list[ChatMessage] = []
        dropped: list[ChatMessage] = []
        seen_hashes: set[str] = set()
        used_hist = 0
        for msg in reversed(history):
            if msg.role == "system":
                continue
            dedupe_key = f"{msg.role}:{msg.content.strip()[:200]}"
            if dedupe_key in seen_hashes and msg.role != "tool" and not msg.tool_calls:
                compactions += 1
                continue
            seen_hashes.add(dedupe_key)
            candidate = msg
            if msg.role == "tool" and len(msg.content) > 1200 and config.auto_compact:
                candidate = ChatMessage(
                    role=msg.role,
                    content=_compact_tool_text(msg.content),
                    tool_name=msg.tool_name,
                    tool_call_id=msg.tool_call_id,
                )
                compactions += 1
            tok = estimate_message_tokens(candidate)
            if used_hist + tok <= remaining_for_history:
                kept.append(candidate)
                used_hist += tok
            else:
                dropped.append(candidate)
        kept.reverse()
        dropped.reverse()
        # Trimming can split a tool call from its result; providers reject such halves.
        kept = repair_tool_pairs(kept)
        used_hist = sum(estimate_message_tokens(m) for m in kept)

        summary_text: str | None = None
        summary_msg: ChatMessage | None = None
        summary_tokens = 0
        if dropped and config.auto_compact:
            summary_text = summarize_messages(
                dropped,
                original_task=current_user,
                completed_steps=completed_steps,
                pending_steps=pending_steps,
            )
            summary_tokens = estimate_tokens(summary_text) + 4
            if (
                system_tokens + memory_tokens + summary_tokens + used_hist + user_tokens
                <= input_limit
            ):
                summary_msg = ChatMessage(
                    role="system",
                    content=f"[Compacted conversation summary]\n{summary_text}",
                )
                compactions += 1
                notes.append(f"Compacted {len(dropped)} older message(s) into structured summary.")
            else:
                summary_tokens = 0
                notes.append(f"Dropped {len(dropped)} older message(s) to preserve prompt.")
        elif dropped:
            notes.append(f"Dropped {len(dropped)} older message(s) (auto_compact disabled).")

        out_messages: list[ChatMessage] = []
        if system_msg:
            out_messages.append(system_msg)
        if memory_msg:
            out_messages.append(memory_msg)
        if summary_msg:
            out_messages.append(summary_msg)
        out_messages.extend(kept)
        out_messages.append(user_msg)

        estimated_input = (
            system_tokens + memory_tokens + summary_tokens + used_hist + user_tokens + tool_tokens
        )
        effective_cap = max(
            0, config.context_window - config.max_output_tokens - config.safety_margin
        )
        available = max(0, effective_cap - estimated_input)
        overflow = estimated_input > effective_cap
        if overflow:
            notes.append("Estimated prompt exceeds effective input budget; review context window.")

        metrics = ContextMetrics(
            context_window=config.context_window,
            max_output_tokens=config.max_output_tokens,
            safety_margin=config.safety_margin,
            system_tokens=system_tokens,
            memory_tokens=memory_tokens,
            tool_tokens=tool_tokens,
            history_tokens=used_hist + summary_tokens,
            current_user_tokens=user_tokens,
            estimated_input_tokens=estimated_input,
            available_budget=available,
            compactions=compactions,
            overflow_warning=overflow,
            estimated=True,
            notes=notes,
        )
        return BuiltContext(messages=out_messages, metrics=metrics, summary=summary_text)
