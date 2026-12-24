"""Context-window estimation, priority token budgeting, and safe compaction."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from app.core.history import repair_tool_pairs
from app.core.intelligence import ContextConfig
from app.providers.base import ChatMessage, ToolSpec

_MIN_TOOL_TOKENS = 100
_CUT_NOTE_TOKENS = 20


def estimate_tokens(text: str) -> int:
    """Lightweight Termux-safe heuristic: ~4 ASCII chars per token, 1 per other character."""
    if not text:
        return 0
    if text.isascii():
        return math.ceil(len(text) / 4)
    other = sum(1 for c in text if not c.isascii())
    return math.ceil((len(text) - other) / 4) + other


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


def _shorten(msg: ChatMessage, max_tokens: int) -> ChatMessage:
    """Cut a message to about ``max_tokens``, telling the model that text is missing."""
    tokens = estimate_tokens(msg.content)
    if tokens <= max_tokens:
        return msg
    keep = int(len(msg.content) * max_tokens / tokens)
    note = f"\n… [{len(msg.content) - keep} characters removed to fit the context window]"
    return msg.model_copy(update={"content": msg.content[:keep] + note})


def fit_tool_results(messages: list[ChatMessage], input_limit: int) -> int:
    """Shorten tool results in place until the prompt fits; return how many were cut.

    Older results are cut first. The latest batch, which the model has not read yet, shares
    whatever room is left.
    """
    excess = sum(estimate_message_tokens(m) for m in messages) - input_limit
    if excess <= 0:
        return 0
    calls = [i for i, m in enumerate(messages) if m.tool_calls]
    latest_start = calls[-1] if calls else len(messages)
    tool_rows = [i for i, m in enumerate(messages) if m.role == "tool"]
    cut = 0

    def shorten(index: int, max_tokens: int) -> None:
        nonlocal excess, cut
        before = estimate_message_tokens(messages[index])
        shorter = _shorten(messages[index], max_tokens)
        after = estimate_message_tokens(shorter)
        if after < before:
            messages[index] = shorter
            excess -= before - after
            cut += 1

    for i in tool_rows:
        if excess <= 0:
            return cut
        if i < latest_start:
            shorten(i, _MIN_TOOL_TOKENS)
    if excess <= 0:
        return cut
    latest = sorted(
        (i for i in tool_rows if i > latest_start),
        key=lambda i: estimate_tokens(messages[i].content),
    )
    room = sum(estimate_tokens(messages[i].content) for i in latest) - excess
    for position, i in enumerate(latest):
        # Smallest first, so results that need less than an equal share leave room for the rest.
        share = max(_MIN_TOOL_TOKENS, room // (len(latest) - position) - _CUT_NOTE_TOKENS)
        shorten(i, share)
        room -= estimate_tokens(messages[i].content)
    return cut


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


def input_token_limit(config: ContextConfig, tools: list[ToolSpec]) -> int:
    """Tokens available for messages after reserving output, safety margin, and tool schemas."""
    reserved = config.max_output_tokens + config.safety_margin + estimate_tools_tokens(tools)
    return max(512, config.context_window - reserved)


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
        input_limit = input_token_limit(config, tools)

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
