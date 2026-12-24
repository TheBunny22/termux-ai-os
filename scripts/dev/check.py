"""Run repository lint, format, type-check, test, and build checks."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"


def resolve_python() -> str:
    """Prefer the backend virtualenv interpreter when present."""
    candidates = [
        BACKEND / ".venv" / "Scripts" / "python.exe",
        BACKEND / ".venv" / "bin" / "python",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def resolve_npm() -> str:
    """Resolve npm executable cross-platform (Windows npm.cmd)."""
    found = shutil.which("npm.cmd") or shutil.which("npm")
    if not found:
        raise RuntimeError("npm executable was not found on PATH.")
    return found


def run_step(name: str, cmd: list[str], cwd: Path) -> bool:
    """Execute one verification command and print its status."""
    print(f"\n==> {name} ({cwd.name}): {' '.join(cmd)}")
    completed = subprocess.run(cmd, cwd=cwd, check=False)
    ok = completed.returncode == 0
    print(f"<== {name}: {'PASS' if ok else f'FAIL (exit {completed.returncode})'}")
    return ok


def no_hidden_source() -> bool:
    """Fail when .gitignore hides a source file: it works here and breaks every fresh clone."""
    cmd = ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "--"]
    paths = ["frontend/src", "backend/app", "backend/tests", "scripts"]
    found = subprocess.run(
        [*cmd, *paths], cwd=ROOT, check=False, capture_output=True, text=True
    )
    hidden = [f for f in found.stdout.splitlines() if "__pycache__" not in f]
    print("\n==> Source files hidden by .gitignore")
    print("\n".join(hidden) or "none")
    print(f"<== Source files hidden by .gitignore: {'FAIL' if hidden else 'PASS'}")
    return not hidden


def main() -> int:
    python = resolve_python()
    npm = resolve_npm()

    steps: list[tuple[str, list[str], Path]] = [
        ("Backend lint", [python, "-m", "ruff", "check", "."], BACKEND),
        ("Backend format", [python, "-m", "ruff", "format", "--check", "."], BACKEND),
        ("Backend type check", [python, "-m", "mypy", "app"], BACKEND),
        ("Backend tests", [python, "-m", "pytest"], BACKEND),
        ("Frontend lint", [npm, "run", "lint"], FRONTEND),
        ("Frontend type check", [npm, "run", "typecheck"], FRONTEND),
        ("Frontend tests", [npm, "test"], FRONTEND),
        ("Frontend build", [npm, "run", "build"], FRONTEND),
    ]

    results = [
        no_hidden_source(),
        *(run_step(name, cmd, cwd) for name, cmd, cwd in steps),
    ]
    passed = sum(results)
    total = len(results)
    print(f"\nSummary: {passed}/{total} checks passed.")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
