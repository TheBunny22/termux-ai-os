"""Unit tests for canonical path containment guard."""

from __future__ import annotations

from pathlib import Path

from app.security.path_guard import resolve_within_root


def test_allows_valid_relative_file(tmp_path: Path) -> None:
    root = tmp_path / "dist"
    root.mkdir()
    target = root / "assets" / "app.js"
    target.parent.mkdir()
    target.write_text("console.log('ok')", encoding="utf-8")

    resolved = resolve_within_root(root, "assets/app.js")
    assert resolved == target.resolve()


def test_rejects_traversal_and_absolute_and_null_bytes(tmp_path: Path) -> None:
    root = tmp_path / "dist"
    root.mkdir()

    assert resolve_within_root(root, "../secret.txt") is None
    assert resolve_within_root(root, "assets/../../secret.txt") is None
    assert resolve_within_root(root, "index.html\x00.txt") is None
    assert resolve_within_root(root, str((tmp_path / "outside.txt").resolve())) is None
