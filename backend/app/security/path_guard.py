"""Canonical path containment helper preventing directory/symlink traversal."""

from __future__ import annotations

from pathlib import Path


def resolve_within_root(root: Path, relative_path: str) -> Path | None:
    """Resolve ``relative_path`` strictly inside ``root`` or return ``None``.

    Rejects null bytes, absolute paths, ``..`` escapes, and symlinks resolving
    outside ``root``.
    """
    if "\x00" in relative_path:
        return None

    candidate = Path(relative_path)
    if candidate.is_absolute():
        return None

    resolved_root = root.resolve()
    resolved_target = (resolved_root / candidate).resolve()

    if not resolved_target.is_relative_to(resolved_root):
        return None

    return resolved_target
