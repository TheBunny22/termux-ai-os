"""Context-window estimation, priority token budgeting, and safe compaction."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from app.core.history import repair_tool_pairs
from app.core.intelligence import ContextConfig
from app.core.memory_manager import wrap_conversation_summary
from app.providers.base import ChatMessage, ToolSpec

_MIN_TOOL_TOKENS = 100
_CUT_NOTE_TOKENS = 20
_HISTORY_TOOL_TOKENS = 300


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


def split_turns(history: list[ChatMessage]) -> list[list[ChatMessage]]:
    """Group messages into turns, each starting with the user's message."""
    turns: list[list[ChatMessage]] = []
    for msg in history:
        if msg.role == "system":
            continue
        if msg.role == "user" or not turns:
            turns.append([])
        turns[-1].append(msg)
    return turns


def digest_dropped(dropped: list[ChatMessage]) -> str:
    """List the user's own dropped messages, for turns the saved summary does not cover yet."""
    asked = [" ".join(m.content.split())[:200] for m in dropped if m.role == "user"]
    lines = [f"- {text}" for text in asked[-12:] if text]
    return "\n".join(["Earlier user messages:", *lines]) if lines else ""


def _fit_block(block: str, max_tokens: int) -> str:
    """Drop whole lines from the end of a tagged block, keeping its closing tag."""
    lines = block.strip().split("\n")
    while len(lines) > 3 and estimate_tokens("\n".join(lines)) > max_tokens:
        del lines[-2]
    text = "\n".join(lines)
    return text if estimate_tokens(text) <= max_tokens else ""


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
        saved_summary: str = "",
    ) -> BuiltContext:
        tool_tokens = estimate_tools_tokens(tools)
        input_limit = input_token_limit(config, tools)

        system_msg = ChatMessage(role="system", content=system_prompt) if system_prompt else None
        system_tokens = estimate_message_tokens(system_msg) if system_msg else 0
        user_msg = ChatMessage(role="user", content=current_user)
        user_tokens = estimate_message_tokens(user_msg)

        notes: list[str] = []
        compactions = 0

        memory_text = memory_block.strip()
        if memory_text:
            fitted = _fit_block(
                memory_text,
                max(0, min(config.memory_reserve, input_limit - system_tokens - user_tokens)),
            )
            if fitted != memory_text:
                compactions += 1
                notes.append("Trimmed retrieved memory to fit memory budget.")
            memory_text = fitted
        memory_tokens = estimate_tokens(memory_text)

        room = max(0, input_limit - system_tokens - memory_tokens - user_tokens)
        for_results = min(config.tool_reserve, room // 2) if tools else 0
        summary_text = saved_summary.strip()
        remaining = min(config.history_budget, room - for_results - estimate_tokens(summary_text))

        # Keep whole turns, newest first, and stop at the first one that does not fit: a gap in
        # the middle would leave answers without their questions.
        turns = split_turns(history)
        kept: list[ChatMessage] = []
        used_hist = 0
        while turns:
            turn = turns[-1]
            if config.auto_compact:
                turn = [_shorten(m, _HISTORY_TOOL_TOKENS) if m.role == "tool" else m for m in turn]
            cost = sum(estimate_message_tokens(m) for m in turn)
            if used_hist + cost > remaining and not kept:
                share = remaining // len(turn) - _CUT_NOTE_TOKENS - 4
                turn = [_shorten(m, share) for m in turn] if share >= _CUT_NOTE_TOKENS else turn
                cost = sum(estimate_message_tokens(m) for m in turn)
            if used_hist + cost > remaining or turn[0].role != "user":
                break
            compactions += sum(1 for a, b in zip(turn, turns[-1], strict=True) if a is not b)
            kept[:0] = turn
            used_hist += cost
            turns.pop()
        # Unpaired tool calls or results are rejected by providers.
        kept = repair_tool_pairs(kept)
        used_hist = sum(estimate_message_tokens(m) for m in kept)

        dropped = [m for turn in turns for m in turn]
        if dropped and config.auto_compact:
            digest = digest_dropped(dropped)
            if digest and estimate_tokens(f"{summary_text}{digest}") + used_hist < room - 100:
                summary_text = f"{summary_text}\n{digest}".strip()
            compactions += 1
            notes.append(f"Compacted {len(dropped)} older message(s) into structured summary.")
        elif dropped:
            notes.append(f"Dropped {len(dropped)} older message(s) (auto_compact disabled).")

        summary_block = wrap_conversation_summary(summary_text)
        summary_tokens = estimate_tokens(summary_block)
        out_messages = [system_msg] if system_msg else []
        out_messages += [*kept, user_msg]
        # Memories and summaries can quote web pages, so they travel with the user's messages and
        # never gain the authority of a system message.
        context = "\n\n".join(block for block in (memory_text, summary_block) if block)
        if context:
            first = 1 if system_msg else 0
            opening = out_messages[first]
            out_messages[first] = opening.model_copy(
                update={"content": f"{context}\n\n{opening.content}"}
            )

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
        return BuiltContext(messages=out_messages, metrics=metrics, summary=summary_text or None)
