"""stage_skills.py copies only approved skills and leaves every copy loadable."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from app.core.skill_loader import load_skill_package

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "quantumhare" / "stage_skills.py"


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("stage_skills", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _skill(root: Path, folder: str, name: str) -> None:
    (root / folder).mkdir(parents=True)
    (root / folder / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: Test skill.\n---\nBody\n", encoding="utf-8"
    )


def test_renamed_plugin_skill_loads_under_its_new_id(tmp_path: Path) -> None:
    stage = _module()
    plugin, dest = tmp_path / "plugin", tmp_path / "dest"
    _skill(plugin, "debug", "debug")
    sources = stage.parse_sources([f"engineering={plugin}"])
    source = stage.find_source("engineering-debug", sources)
    assert source == plugin / "debug"
    dest.mkdir()
    assert stage.stage_one("engineering-debug", source, dest) is None
    assert load_skill_package(dest, "engineering-debug").id == "engineering-debug"


def test_skill_without_name_line_is_removed(tmp_path: Path) -> None:
    stage = _module()
    src, dest = tmp_path / "src", tmp_path / "dest"
    (src / "bad").mkdir(parents=True)
    (src / "bad" / "SKILL.md").write_text("---\ndescription: x\n---\n", encoding="utf-8")
    dest.mkdir()
    assert stage.stage_one("bad", src / "bad", dest) is not None
    assert not (dest / "bad").exists()


def test_only_approved_ids_are_read(tmp_path: Path) -> None:
    stage = _module()
    approved = tmp_path / "APPROVED.md"
    approved.write_text("# Title\n\n- **Date:** x\n\ntdd\nengineering-debug\nNot An Id\n")
    assert stage.approved_ids(approved) == ["tdd", "engineering-debug"]


def test_destination_outside_app_and_temp_is_refused(tmp_path: Path) -> None:
    stage = _module()
    with pytest.raises(SystemExit):
        stage.check_dest(SCRIPT.parent)
