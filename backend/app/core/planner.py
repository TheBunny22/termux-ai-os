"""Lightweight PlanningEngine producing user-visible task steps (no private CoT)."""

from __future__ import annotations

import re

from app.core.intelligence import PlanningConfig, PlanStepSchema

_MULTI_STEP_HINTS = re.compile(
    r"(?i)\b(research|compare|analy[sz]e|build|implement|design|plan|checklist|audit|investigate|summarize.*papers|find.*repos)\b"
)


class PlanningEngine:
    """Creates compact structured task plans for multi-step requests."""

    def build_initial_plan(
        self,
        *,
        task: str,
        config: PlanningConfig,
        has_tools: bool,
    ) -> list[PlanStepSchema]:
        if not config.enabled:
            return []
        cleaned = task.strip()
        if not cleaned:
            return []
        if len(cleaned) < 28 and not _MULTI_STEP_HINTS.search(cleaned):
            # Avoid unnecessary planning overhead on trivial one-line prompts.
            return []

        candidates: list[str] = ["Review request & context"]
        if has_tools:
            candidates.append("Gather verified sources via authorized tools")
            candidates.append("Check results for gaps or duplicates")
        else:
            candidates.append("Draft structured response from context")
        if re.search(r"(?i)\b(compare|analy[sz]e|evaluate)\b", cleaned):
            candidates.append("Compare findings and note trade-offs")
        candidates.append("Produce concise final answer")

        steps: list[PlanStepSchema] = []
        for idx, title in enumerate(candidates[: config.max_steps], start=1):
            steps.append(
                PlanStepSchema(
                    id=f"step_{idx}",
                    title=title,
                    status="in_progress" if idx == 1 else "pending",
                )
            )
        return steps

    def mark_phase(self, plan: list[PlanStepSchema], phase: str) -> list[PlanStepSchema]:
        """Advance step statuses truthfully from observed execution phases."""
        if not plan:
            return plan
        updated = [step.model_copy() for step in plan]
        if phase == "context_ready":
            updated[0].status = "completed"
            if len(updated) > 1 and updated[1].status == "pending":
                updated[1].status = "in_progress"
        elif phase == "tool_done":
            for i, step in enumerate(updated):
                if "Gather" in step.title or "Check" in step.title:
                    step.status = "completed"
                    if i + 1 < len(updated) and updated[i + 1].status == "pending":
                        updated[i + 1].status = "in_progress"
                    break
        elif phase == "generating":
            for step in updated[:-1]:
                if step.status in ("pending", "in_progress"):
                    step.status = "completed"
            updated[-1].status = "in_progress"
        elif phase == "completed":
            for step in updated:
                if step.status in ("pending", "in_progress"):
                    step.status = "completed"
        elif phase == "failed":
            for step in updated:
                if step.status == "in_progress":
                    step.status = "failed"
        return updated
