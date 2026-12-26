"""Convert the QuantumHare Claude Code agents into Termux AI OS agent blueprints.

Reads the four ``qh-*.md`` agent files, the orchestrator instructions and the root
company rules, and writes one ``AgentBlueprint`` v1 JSON per agent plus ``GAPS.md``.
Output is deterministic: running it twice gives the same bytes.

Usage:
    python scripts/quantumhare/convert_agents.py \
        --agents-dir C:/Users/Asus/Documents/Bunny/.claude/agents \
        --root-agents C:/Users/Asus/Documents/Bunny/AGENTS.md \
        --orchestrator C:/Users/Asus/Documents/Bunny/harness/orchestrator.md \
        --out integrations/quantumhare
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.core.intelligence import AgentIntelligenceConfig, LoopConfig  # noqa: E402
from app.schemas.blueprints import AgentBlueprint  # noqa: E402

MAX_PROMPT = 16000
SPECIALISTS = (
    "qh-business-solutions",
    "qh-engineering-lead",
    "qh-principal-architect",
    "qh-quality-platform",
)
ORCHESTRATOR = "qh-orchestrator"
# Run limits copied from the app's own templates (blueprint_service.py): Team Lead and Coding Agent.
ORCHESTRATOR_LOOP = LoopConfig(
    max_iterations=10, max_tool_calls=10, timeout_sec=900, ask_before="medium"
)
SPECIALIST_LOOP = LoopConfig(
    max_iterations=15, max_tool_calls=20, timeout_sec=600, ask_before="medium"
)
# Root AGENTS.md sections the agents cite and that fit in the prompt budget.
EMBEDDED_SECTIONS = ("1", "2", "7", "8", "9", "10")
ROOT_FILE_RE = re.compile(r"`Documents\\Bunny\\AGENTS\.md`")
ROOT_NAME_RE = re.compile(r"root `AGENTS\.md`", re.IGNORECASE)
WINDOWS_PATH_RE = re.compile(r"(Documents\\|[A-Za-z]:[\\/])")
SKILL_TOKEN_RE = re.compile(r"`([a-z0-9][a-z0-9:-]*)`")
HEADER_RE = re.compile(r"\A---\n(.*?)\n---\n", re.S)

PREAMBLE = (
    "You run inside Termux AI OS as one agent of the QuantumHare team.\n"
    "- You cannot run commands, builds, tests, git or linters. Never claim a check passed: "
    "mark it NOT RUN and hand it to the owner with the exact command to run.\n"
    "- You can read and write files only in your own workspace folder. File paths below refer "
    "to the owner's PC; if you need one, ask the owner to upload it.\n"
    '- "Company rules" means the Company rules section at the end of these instructions.\n'
    "- Skills named below are available only if the owner installed and approved them in this "
    "app. Never claim a skill you did not load.\n"
)

ORCHESTRATOR_DELEGATION = (
    "## 2. Delegation in Termux AI OS\n\n"
    "- Simple and medium requests: answer directly, applying the specialist's rules as you "
    "know them.\n"
    "- Major requests, or when the owner asks for an independent review: give each part to a "
    "specialist with the `agent_delegate` tool. Use the slug exactly: "
    + ", ".join(f"`{s}`" for s in SPECIALISTS)
    + ".\n"
    "- Each task you delegate must stand alone: objective, context, scope and what not to "
    "touch, deliverable and format, evidence required, approvals already given (quote the "
    'owner\'s words) or "none".\n'
    "- Check each answer before you use it. A specialist's summary is not evidence.\n\n"
)

ORCHESTRATOR_OBSERVABILITY = (
    "## 7. Observability and recovery\n\n"
    "- Store one memory per delegation and per protected-operation request: date, task, "
    "agents, status, approvals.\n"
    "- On failure retry at most once, never claim success, and report the real state.\n"
)


@dataclass
class Converted:
    slug: str
    blueprint: AgentBlueprint
    unmapped_tools: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    skills_without_files: list[str] = field(default_factory=list)
    path_notes: list[str] = field(default_factory=list)


def parse_header(text: str) -> tuple[dict[str, str], str]:
    match = HEADER_RE.match(text.replace("\r\n", "\n"))
    if not match:
        raise SystemExit("Agent file has no '---' header.")
    fields: dict[str, str] = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields, text.replace("\r\n", "\n")[match.end() :]


def root_sections(root_text: str) -> str:
    parts = re.split(r"(?m)^(## .*)$", root_text.replace("\r\n", "\n"))
    kept = []
    for i in range(1, len(parts), 2):
        number = parts[i][3:].split(".", 1)[0].strip()
        if number in EMBEDDED_SECTIONS:
            kept.append(parts[i] + parts[i + 1].rstrip() + "\n")
    if len(kept) != len(EMBEDDED_SECTIONS):
        missing = ", ".join(EMBEDDED_SECTIONS)
        raise SystemExit(f"Root AGENTS.md is missing one of sections {missing}")
    body = "\n".join(kept)
    # Folder names stay; the owner's PC prefix goes (the app cannot open it anyway).
    body = body.replace("Documents\\Bunny\\", "")
    # Demote to ### so they sit under one "Company rules" heading.
    body = re.sub(r"(?m)^## ", "### ", body)
    return "## Company rules (root AGENTS.md; they win over everything above)\n\n" + body


def map_tools(names: list[str], tool_map: dict[str, Any]) -> tuple[list[str], list[str]]:
    tools: list[str] = list(tool_map["always"])
    unmapped: list[str] = []
    for name in names:
        if name not in tool_map["map"]:
            raise SystemExit(f"Tool '{name}' is not in tool_map.json.")
        target = tool_map["map"][name]
        if target is None:
            unmapped.append(name)
            continue
        for tool in target:
            if tool not in tool_map["known_app_tools"]:
                raise SystemExit(f"Tool map target '{tool}' is not a known app tool.")
            if tool not in tools:
                tools.append(tool)
    return sorted(tools), unmapped


def extract_skills(body: str) -> list[str]:
    """Skill ids from the table rows of the '## Skills' section, ':' turned into '-'."""
    match = re.search(r"(?ms)^## Skills.*?(?=^## |\Z)", body)
    if not match:
        return []
    found: list[str] = []
    for line in match.group(0).splitlines():
        if not line.startswith("|") or set(line) <= set("|- "):
            continue
        for token in SKILL_TOKEN_RE.findall(line):
            skill = token.replace(":", "-")
            if skill not in found:
                found.append(skill)
    return found


def adapt_body(body: str) -> tuple[str, list[str]]:
    notes = []
    if ROOT_FILE_RE.search(body):
        notes.append("Reads of `Documents\\Bunny\\AGENTS.md` point to the embedded Company rules.")
    body = ROOT_FILE_RE.sub("the Company rules", body)
    body = ROOT_NAME_RE.sub(
        lambda m: "The Company rules" if m.group(0)[0] == "R" else "the Company rules", body
    )
    for line in body.splitlines():
        if WINDOWS_PATH_RE.search(line):
            raise SystemExit(f"Unhandled Windows path in agent text: {line.strip()}")
    for path in sorted(set(re.findall(r"`([^`\s]*[\\/][^`\s]*)`", body))):
        notes.append(f"Mentions `{path}`, which is not in the app; the agent asks for an upload.")
    return body.strip(), notes


def adapt_orchestrator(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"(?m)^# .*\n", "# qh-orchestrator: team lead\n", text, count=1)
    text = re.sub(r"(?m)^\*Loaded into every Claude Code session.*\n\n", "", text)
    text = re.sub(
        r"(?ms)^The \*\*main session is the orchestrator\*\*.*?\n\n",
        "You are the Chief of Staff: you take the request, classify it, decide who does the "
        "work, keep decisions consistent, track approvals and own the final answer.\n\n",
        text,
    )
    text = re.sub(r"(?ms)^## 2\. Delegation modes.*?(?=^## 3\.)", ORCHESTRATOR_DELEGATION, text)
    text = re.sub(r"(?ms)^## 7\. Observability.*\Z", ORCHESTRATOR_OBSERVABILITY, text)
    text = text.replace(" Definitions: `.claude/agents/`.", "")
    text = text.replace("(§2, mode A)", "(§2)")
    text = text.replace(
        " `anthropic-skills:deep-research` runs only in the main session, because it needs the "
        "Agent tool.",
        "",
    )
    text = re.sub(
        r"(?m)^Route with the root `AGENTS\.md` §6 and `harness/skill-routing\.md`\. ",
        "",
        text,
    )
    text = text.replace(
        "Record each approval asked for and each one given in `harness/runs/RUN_LOG.md`.",
        "Store each approval asked for and each one given as a memory.",
    )
    text = text.replace(
        "- Proposed company decisions go in `harness/DECISION_REGISTER.md` as **Proposed**.",
        "- Mark proposed company decisions **Proposed** and list them for the owner.",
    )
    return text.strip()


def build_prompt(body: str, rules: str) -> str:
    return f"{PREAMBLE}\n{body}\n\n{rules}"


def make_blueprint(
    name: str,
    description: str,
    prompt: str,
    tools: list[str],
    skills: list[str],
    loop: LoopConfig,
) -> AgentBlueprint:
    blueprint = AgentBlueprint(
        name=name,
        description=description[:500],
        system_prompt=prompt,
        tools=tools,
        skills=skills,
        intelligence=AgentIntelligenceConfig(loop=loop),
    )
    if len(blueprint.system_prompt) > MAX_PROMPT:
        raise SystemExit(f"{name}: system_prompt is {len(prompt)} chars (limit {MAX_PROMPT}).")
    return AgentBlueprint.model_validate(json.loads(blueprint.model_dump_json()))


def convert_specialist(path: Path, rules: str, tool_map: dict[str, Any]) -> Converted:
    header, body = parse_header(path.read_text(encoding="utf-8"))
    slug = header["name"]
    tool_names = [t.strip() for t in header.get("tools", "").split(",") if t.strip()]
    # The app only delegates to agents that also hold agent_delegate (run_service._teammates).
    tools, unmapped = map_tools([*tool_names, "Agent"], tool_map)
    named = extract_skills(body)
    no_file = set(tool_map.get("skills_without_files", []))
    skills = [s for s in named if s not in no_file]
    missing = [s for s in named if s in no_file]
    body, notes = adapt_body(body)
    description = header.get("description", "")
    if unmapped:
        description = f"No {'/'.join(unmapped)} in this app. " + description
    prompt = build_prompt(body, rules)
    blueprint = make_blueprint(slug, description, prompt, tools, skills, SPECIALIST_LOOP)
    return Converted(
        slug, blueprint, unmapped, skills, skills_without_files=missing, path_notes=notes
    )


def convert_orchestrator(path: Path, rules: str, tool_map: dict[str, Any]) -> Converted:
    body = adapt_orchestrator(path.read_text(encoding="utf-8"))
    body, notes = adapt_body(body)
    tools, _ = map_tools(["Agent"], tool_map)
    description = (
        "QuantumHare Chief of Staff. Classifies each request and hands parts to the four qh-* "
        "specialists with agent_delegate."
    )
    prompt = build_prompt(body, rules)
    blueprint = make_blueprint(ORCHESTRATOR, description, prompt, tools, [], ORCHESTRATOR_LOOP)
    return Converted(ORCHESTRATOR, blueprint, path_notes=notes)


def write_gaps(out: Path, items: list[Converted]) -> None:
    lines = [
        "# QuantumHare team port: gaps",
        "",
        "Generated by `scripts/quantumhare/convert_agents.py`. Do not edit by hand.",
        "",
        "| Agent | Prompt chars | Tools with no app equivalent | Skills it names |",
        "|---|---|---|---|",
    ]
    for item in items:
        lines.append(
            f"| `{item.slug}` | {len(item.blueprint.system_prompt)} | "
            f"{', '.join(item.unmapped_tools) or 'none'} | {len(item.skills)} |"
        )
    lines += ["", "## Skills to import (plan 01-02, owner approval U22)", ""]
    all_skills = sorted({s for item in items for s in item.skills})
    lines += [f"- `{s}`" for s in all_skills]
    lines += [
        "",
        "## Named skills with no file to copy (left out of the blueprints)",
        "",
        "Built into Claude Code or claude.ai, or need its Agent tool.",
        "",
    ]
    for item in items:
        if item.skills_without_files:
            names = ", ".join(f"`{s}`" for s in item.skills_without_files)
            lines.append(f"- `{item.slug}`: {names}")
    lines += ["", "## Path references", ""]
    for item in items:
        for note in item.path_notes:
            lines.append(f"- `{item.slug}`: {note}")
    lines += [
        "",
        "## Not carried over",
        "",
        "- Root `AGENTS.md` §0, §3 to §6, §11, §12 and the appendix (prompt budget). §6 skill "
        "routing is replaced by each agent's own skill table.",
        "- Claude Code model choice (`model: inherit`): the owner picks a provider and model "
        "at import.",
        "- Command execution: agents that need builds, tests or git report those checks as "
        "NOT RUN.",
        "",
    ]
    (out / "GAPS.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agents-dir", type=Path, required=True)
    parser.add_argument("--root-agents", type=Path, required=True)
    parser.add_argument("--orchestrator", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    tool_map = json.loads((args.out / "tool_map.json").read_text(encoding="utf-8"))
    rules = root_sections(args.root_agents.read_text(encoding="utf-8"))
    items = [convert_specialist(args.agents_dir / f"{s}.md", rules, tool_map) for s in SPECIALISTS]
    items.insert(0, convert_orchestrator(args.orchestrator, rules, tool_map))

    target = args.out / "blueprints"
    target.mkdir(parents=True, exist_ok=True)
    for item in items:
        data = json.loads(item.blueprint.model_dump_json())
        text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        (target / f"{item.slug}.json").write_text(text, encoding="utf-8", newline="\n")
        print(f"{item.slug}: {len(item.blueprint.system_prompt)} chars, {len(data['tools'])} tools")
    write_gaps(args.out, items)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
