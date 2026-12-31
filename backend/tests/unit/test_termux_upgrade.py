"""scripts/termux/upgrade.sh, run with stand-ins for npm, node, and the other scripts."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path, PureWindowsPath

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "termux" / "upgrade.sh"
BASH = shutil.which("bash")


def _is_wsl_launcher(path: str) -> bool:
    """System32\\bash.exe and WindowsApps\\bash.EXE start WSL, which cannot see these files."""
    parts = {part.lower() for part in PureWindowsPath(path).parts}
    return "system32" in parts or "windowsapps" in parts


needs_posix_bash = pytest.mark.skipif(
    BASH is None or _is_wsl_launcher(BASH), reason="needs a POSIX bash"
)


@pytest.mark.parametrize(
    ("path", "is_wsl"),
    [
        (r"C:\Windows\System32\bash.exe", True),
        (r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\bash.EXE", True),
        (r"C:\Program Files\Git\usr\bin\bash.exe", False),
        ("/usr/bin/bash", False),
        ("/data/data/com.termux/files/usr/bin/bash", False),
    ],
)
def test_wsl_launcher_detection(path: str, is_wsl: bool) -> None:
    assert _is_wsl_launcher(path) is is_wsl


def _write(path: Path, body: str) -> None:
    assert BASH is not None
    path.parent.mkdir(parents=True, exist_ok=True)
    # Termux has no /usr/bin/env shim; use the resolved bash path.
    path.write_text(f"#!{BASH}\n{body}\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)


def _upgrade(root: Path, *args: str, build_works: bool = True) -> tuple[int, list[str], str]:
    """Returns the exit code, the steps that ran, and the dashboard that is left."""
    scripts = root / "scripts" / "termux"
    for name in ("backup", "stop", "setup"):
        _write(scripts / f"{name}.sh", f"echo {name} >> steps.txt")
    (scripts / "upgrade.sh").write_bytes(SCRIPT.read_bytes().replace(b"\r\n", b"\n"))
    _write(root / "bin" / "npm", 'echo "npm $1" >> ../steps.txt; mkdir -p node_modules')
    _write(
        root / "bin" / "node",
        "echo build >> ../steps.txt; mkdir -p node_modules/.dist-new\n"
        + ("echo new > node_modules/.dist-new/index.html" if build_works else "exit 1"),
    )
    for file in (root / "frontend" / "dist" / "index.html", root / "data/db/termux_ai_os.db"):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("old", encoding="utf-8")

    assert BASH is not None
    command = (
        'export PATH="$PWD/bin:$PATH" TERMUX_AI_OS_DATA_DIR="$PWD/data"; '
        'bash scripts/termux/upgrade.sh "$@"'
    )
    done = subprocess.run(
        [BASH, "-c", command, "upgrade", *args], cwd=root, capture_output=True, timeout=60
    )
    steps = root / "steps.txt"
    return (
        done.returncode,
        steps.read_text(encoding="utf-8").splitlines() if steps.exists() else [],
        (root / "frontend" / "dist" / "index.html").read_text(encoding="utf-8").strip(),
    )


@needs_posix_bash
def test_builds_the_dashboard_before_stopping_the_server(tmp_path: Path) -> None:
    assert _upgrade(tmp_path) == (0, ["npm ci", "build", "backup", "stop", "setup"], "new")


@needs_posix_bash
def test_a_failed_build_stops_and_replaces_nothing(tmp_path: Path) -> None:
    assert _upgrade(tmp_path, build_works=False) == (1, ["npm ci", "build"], "old")


@needs_posix_bash
def test_no_build_keeps_a_copied_dashboard(tmp_path: Path) -> None:
    assert _upgrade(tmp_path, "--no-build") == (0, ["backup", "stop", "setup"], "old")


@needs_posix_bash
def test_an_unknown_option_does_nothing(tmp_path: Path) -> None:
    assert _upgrade(tmp_path, "--nobuild") == (2, [], "old")
