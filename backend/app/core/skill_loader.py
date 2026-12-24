"""Read SKILL.md packages from disk. Skill files are only ever read, never executed."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from app.security.path_guard import resolve_within_root

SKILL_FILE = "SKILL.md"
SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_MAX_FILES = 200
_MAX_TOTAL_BYTES = 5 * 1024 * 1024
_MAX_DESCRIPTION_CHARS = 1000
_KEY_RE = re.compile(r"^([A-Za-z_][\w-]*):\s*(.*)$")


class SkillFormatError(ValueError):
    """A skill directory is missing, malformed, or exceeds limits."""


@dataclass(frozen=True)
class SkillPackage:
    id: str
    description: str
    content_hash: str
    files: list[str]


def _parse_frontmatter(text: str) -> dict[str, str]:
    """Parse the flat string keys used by SKILL.md, including folded block values."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillFormatError("SKILL.md must start with a '---' metadata block.")
    fields: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in lines[1:]:
        if line.strip() == "---":
            return {key: " ".join(parts).strip() for key, parts in fields.items()}
        match = _KEY_RE.match(line)
        if match:
            value = match.group(2).strip()
            if value in (">", ">-", "|", "|-"):
                value = ""
            elif len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            current = [value] if value else []
            fields[match.group(1)] = current
        elif current is not None and line[:1].isspace() and line.strip():
            current.append(line.strip())
    raise SkillFormatError("SKILL.md metadata block is not closed with '---'.")


def load_skill_package(root: Path, skill_id: str) -> SkillPackage:
    """Validate ``root/skill_id`` and fingerprint every file in it."""
    directory = resolve_within_root(root, skill_id) if SKILL_ID_RE.match(skill_id) else None
    if directory is None:
        raise SkillFormatError("Skill folder name must use lowercase letters, digits and '-'.")
    if not (directory / SKILL_FILE).is_file():
        raise SkillFormatError("SKILL.md is missing.")

    digest = hashlib.sha256()
    files: list[str] = []
    total = 0
    for path in sorted(directory.rglob("*"), key=lambda p: p.relative_to(directory).as_posix()):
        if path.is_symlink():
            raise SkillFormatError("Symbolic links are not allowed in skills.")
        if not path.is_file():
            continue
        relative = path.relative_to(directory).as_posix()
        total += path.stat().st_size
        if len(files) >= _MAX_FILES or total > _MAX_TOTAL_BYTES:
            raise SkillFormatError(f"Skill exceeds {_MAX_FILES} files or 5 MB.")
        files.append(relative)
        digest.update(relative.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())

    try:
        fields = _parse_frontmatter((directory / SKILL_FILE).read_text(encoding="utf-8"))
    except UnicodeDecodeError as exc:
        raise SkillFormatError("SKILL.md must be UTF-8 text.") from exc
    if fields.get("name") != skill_id:
        raise SkillFormatError("The 'name' in SKILL.md must match its folder name.")
    description = fields.get("description", "")
    if not description:
        raise SkillFormatError("SKILL.md needs a 'description'.")
    return SkillPackage(
        id=skill_id,
        description=description[:_MAX_DESCRIPTION_CHARS],
        content_hash=digest.hexdigest(),
        files=files,
    )


def read_skill_file(root: Path, skill_id: str, relative_path: str) -> str:
    """Read one UTF-8 file, strictly confined to the skill's own folder."""
    directory = resolve_within_root(root, skill_id) if SKILL_ID_RE.match(skill_id) else None
    target = resolve_within_root(directory, relative_path) if directory else None
    if target is None or not target.is_file():
        raise SkillFormatError("File not found in this skill.")
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise SkillFormatError("Only UTF-8 text files can be read.") from exc
