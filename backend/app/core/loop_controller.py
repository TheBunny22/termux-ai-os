"""AgenticLoopController enforcing budgets, loop guards, and no-progress stopping."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from app.core.intelligence import LoopConfig


class AgenticLoopController:
    """Tracks per-run iteration, tool-call, failure, and no-progress budgets."""

    def __init__(self, config: LoopConfig, tool_names: Iterable[str] = ()) -> None:
        self.config = config
        self.tool_names = frozenset(tool_names)
        self.iteration_count = 0
        self.tool_call_count = 0
        self.retry_count = 0
        self.no_progress_count = 0
        self.seen_call_counts: dict[str, int] = {}
        self.consecutive_tool_errors: dict[str, int] = {}
        self.last_tool_error: dict[str, str] = {}
        self.disabled_tools: set[str] = set()
        self.seen_outputs: set[str] = set()

    def signature(self, tool_name: str, arguments: dict[str, Any]) -> str:
        return f"{tool_name}:{json.dumps(arguments, sort_keys=True, default=str)}"

    def check_tool_call(self, tool_name: str, arguments: dict[str, Any]) -> tuple[bool, str | None]:
        """Return (allowed, block_code). Enforces circuit breaker, loop guard, and call budget."""
        if tool_name in self.disabled_tools:
            return False, "TOOL_CIRCUIT_OPEN"
        if self.tool_call_count >= self.config.max_tool_calls:
            return False, "TOOL_STEP_LIMIT"
        sig = self.signature(tool_name, arguments)
        prior = self.seen_call_counts.get(sig, 0)
        self.seen_call_counts[sig] = prior + 1
        if prior >= self.config.max_repeated_calls:
            self.no_progress_count += 1
            return False, "TOOL_LOOP_DETECTED"
        return True, None

    def record_tool_outcome(
        self, tool_name: str, *, ok: bool, output: str, error: str = ""
    ) -> None:
        self.tool_call_count += 1
        if ok:
            self.consecutive_tool_errors[tool_name] = 0
            fingerprint = " ".join(output.split())[:240]
            if fingerprint and fingerprint in self.seen_outputs:
                self.no_progress_count += 1
            else:
                self.seen_outputs.add(fingerprint)
                self.no_progress_count = 0
        else:
            # One broken tool must not end a run that can still use its other tools: the
            # circuit breaker drops that tool, and the call and round limits still apply.
            if not self.tool_names - self.disabled_tools - {tool_name}:
                self.no_progress_count += 1
            errs = self.consecutive_tool_errors.get(tool_name, 0) + 1
            self.consecutive_tool_errors[tool_name] = errs
            self.last_tool_error[tool_name] = error[:120]
            if errs >= self.config.max_consecutive_failures:
                self.disabled_tools.add(tool_name)

    def should_force_finalize(self) -> tuple[bool, str | None]:
        if self.tool_call_count >= self.config.max_tool_calls and self.config.max_tool_calls > 0:
            return True, "tool_budget_reached"
        if self.no_progress_count >= self.config.no_progress_threshold:
            return True, "no_progress_detected"
        return False, None
