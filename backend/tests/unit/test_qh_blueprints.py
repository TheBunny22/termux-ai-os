"""The QuantumHare team blueprints import cleanly and keep the company rules."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.schemas.blueprints import AgentBlueprint

BLUEPRINT_DIR = Path(__file__).resolve().parents[3] / "integrations" / "quantumhare" / "blueprints"
FILES = sorted(BLUEPRINT_DIR.glob("*.json"))
SPECIALISTS = (
    "qh-business-solutions",
    "qh-engineering-lead",
    "qh-principal-architect",
    "qh-quality-platform",
)
APPROVAL_ROWS = ("`git push`", "Production deploy", "External communications", "quotes, prices")
WINDOWS_PATH = re.compile(r"Documents\\|[A-Za-z]:[\\/]")


def _load(path: Path) -> AgentBlueprint:
    return AgentBlueprint.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_all_five_blueprints_are_present() -> None:
    assert sorted(p.stem for p in FILES) == sorted(("qh-orchestrator", *SPECIALISTS))


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_blueprint_is_valid_and_self_contained(path: Path) -> None:
    blueprint = _load(path)
    prompt = blueprint.system_prompt
    assert blueprint.name == path.stem
    assert 0 < len(prompt) <= 16000
    assert not WINDOWS_PATH.search(prompt)
    assert "## Company rules" in prompt
    assert "### 8. Human approval boundaries" in prompt
    for operation in APPROVAL_ROWS:
        assert operation in prompt
    assert "Bash" not in blueprint.tools
    assert "PowerShell" not in blueprint.tools
    assert blueprint.model == ""
    assert blueprint.provider is None
    assert blueprint.intelligence.loop.ask_before == "medium"
    # Delegation only reaches agents that also hold agent_delegate.
    assert "agent_delegate" in blueprint.tools


@pytest.mark.parametrize("slug", ["qh-engineering-lead", "qh-quality-platform"])
def test_missing_command_tools_are_stated(slug: str) -> None:
    blueprint = _load(BLUEPRINT_DIR / f"{slug}.json")
    assert blueprint.description.startswith("No Bash/PowerShell in this app.")
    assert "cannot run commands" in blueprint.system_prompt


def test_quality_lead_cannot_write_files() -> None:
    blueprint = _load(BLUEPRINT_DIR / "qh-quality-platform.json")
    assert "workspace.write_file" not in blueprint.tools


def test_orchestrator_delegates_to_every_specialist() -> None:
    blueprint = _load(BLUEPRINT_DIR / "qh-orchestrator.json")
    assert "agent_delegate" in blueprint.tools
    assert "workspace.write_file" not in blueprint.tools
    for slug in SPECIALISTS:
        assert f"`{slug}`" in blueprint.system_prompt
    assert "Agent tool" not in blueprint.system_prompt


def test_run_limits_leave_room_for_delegation() -> None:
    lead = _load(BLUEPRINT_DIR / "qh-orchestrator.json").intelligence.loop
    # The lead's clock keeps running while a teammate works, so it must outlast several hand-offs.
    assert (lead.timeout_sec, lead.max_tool_calls, lead.max_iterations) == (900, 10, 10)
    for slug in SPECIALISTS:
        loop = _load(BLUEPRINT_DIR / f"{slug}.json").intelligence.loop
        assert (loop.timeout_sec, loop.max_tool_calls, loop.max_iterations) == (600, 20, 15)
