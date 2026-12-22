"""Read-only adapter for the Ponytail coding-agent ruleset preset.

Ponytail (https://github.com/DietrichGebert/ponytail) is a skill/rule/hook
framework, NOT an MCP server. This adapter only inspects the local workspace
rule file if present and exposes verified metadata without inventing APIs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

PonytailLevel = Literal["lite", "full", "ultra", "off"]

PONYTAIL_REPOSITORY = "https://github.com/DietrichGebert/ponytail"
PONYTAIL_LEVELS: tuple[PonytailLevel, ...] = ("lite", "full", "ultra", "off")
_MAX_RULE_BYTES = 24_000

_LEVEL_NOTES: dict[PonytailLevel, str] = {
    "lite": "Build what was asked; name the smaller option in one line.",
    "full": "Default ruleset: smallest complete change, reuse existing code, minimal diff.",
    "ultra": "Also challenge parts of the request not justified by the need before building.",
    "off": "Ponytail ruleset inactive for the session.",
}


def default_rule_path() -> Path:
    """Resolve the workspace-local Ponytail rule path relative to the repo root."""
    return Path(__file__).resolve().parents[3] / ".agents" / "rules" / "ponytail.md"


def get_ponytail_status(
    *,
    level: PonytailLevel = "full",
    include_ruleset: bool = False,
    rule_path: Path | None = None,
) -> dict[str, Any]:
    """Return verified Ponytail integration status and optional rule text."""
    target = rule_path if rule_path is not None else default_rule_path()
    installed = target.is_file()
    result: dict[str, Any] = {
        "name": "ponytail",
        "type": "rules_and_skills_preset",
        "is_mcp_server": False,
        "repository": PONYTAIL_REPOSITORY,
        "rule_installed": installed,
        "active_level": level,
        "supported_levels": list(PONYTAIL_LEVELS),
        "level_description": _LEVEL_NOTES[level],
        "precedence_note": (
            "AGENTS.md security, validation, and testing rules always take precedence."
        ),
    }
    if include_ruleset and installed and level != "off":
        raw = target.read_bytes()[:_MAX_RULE_BYTES]
        result["ruleset"] = raw.decode("utf-8", errors="replace")
    return result
