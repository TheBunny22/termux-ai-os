"""Copy the owner-approved QuantumHare skills into a Termux AI OS skills folder.

Only ids listed in ``integrations/quantumhare/skills/APPROVED.md`` are copied. Each copy is
checked with the app's own ``load_skill_package``; a copy that fails is removed and reported.
The script never contacts the app: approval stays with the owner in the Skills screen.

Usage:
    python scripts/quantumhare/stage_skills.py \
        --source C:/Users/Asus/.claude/skills \
        --source engineering=<engineering plugin>/skills \
        [--dest <app skills folder>]   # default: the app's Settings().skills_dir
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config import Settings  # noqa: E402
from app.core.skill_loader import SKILL_FILE, SkillFormatError, load_skill_package  # noqa: E402

APPROVED = REPO_ROOT / "integrations" / "quantumhare" / "skills" / "APPROVED.md"
ID_LINE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
NAME_LINE = re.compile(r"(?m)^name:.*$")


def approved_ids(path: Path = APPROVED) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if ID_LINE.match(line.strip())]


def parse_sources(values: list[str]) -> list[tuple[str, Path]]:
    """``prefix=path`` means skill ``prefix-x`` comes from ``path/x``; a bare path has no prefix."""
    sources = []
    for value in values:
        prefix, sep, path = value.partition("=")
        if sep and not re.fullmatch(r"[a-z0-9-]+", prefix):
            raise SystemExit(f"Bad source prefix '{prefix}'.")
        sources.append((prefix if sep else "", Path(path if sep else value)))
    return sources


def find_source(skill_id: str, sources: list[tuple[str, Path]]) -> Path | None:
    for prefix, root in sources:
        name = skill_id
        if prefix:
            if not skill_id.startswith(prefix + "-"):
                continue
            name = skill_id[len(prefix) + 1 :]
        candidate = root / name
        if (candidate / SKILL_FILE).is_file():
            return candidate
    return None


def check_dest(dest: Path) -> Path:
    resolved = dest.expanduser().resolve()
    allowed = [Settings().skills_dir.expanduser().resolve(), Path(tempfile.gettempdir()).resolve()]
    if not any(resolved == root or root in resolved.parents for root in allowed):
        raise SystemExit(f"Refusing {resolved}: use the app's skills folder or a temp folder.")
    return resolved


def stage_one(skill_id: str, source: Path, dest: Path) -> str | None:
    """Copy one skill; return an error message, or None when it loads."""
    target = dest / skill_id
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target, symlinks=True)
    skill_file = target / SKILL_FILE
    text = skill_file.read_text(encoding="utf-8")
    # A renamed folder (engineering-debug from debug) needs a matching name line.
    if not NAME_LINE.search(text):
        shutil.rmtree(target)
        return "SKILL.md has no name line."
    skill_file.write_text(NAME_LINE.sub(f"name: {skill_id}", text, count=1), encoding="utf-8")
    try:
        load_skill_package(dest, skill_id)
    except SkillFormatError as exc:
        shutil.rmtree(target)
        return str(exc)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", action="append", required=True)
    parser.add_argument("--dest", type=Path, default=None)
    args = parser.parse_args()

    sources = parse_sources(args.source)
    dest = check_dest(args.dest or Settings().skills_dir)
    dest.mkdir(parents=True, exist_ok=True)

    staged, failed = [], []
    for skill_id in approved_ids():
        source = find_source(skill_id, sources)
        error = "no SKILL.md in any source" if source is None else stage_one(skill_id, source, dest)
        if error:
            failed.append(f"{skill_id}: {error}")
        else:
            staged.append(skill_id)
    print(f"Staged {len(staged)} skill(s) into {dest}")
    for line in failed:
        print(f"FAILED {line}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
