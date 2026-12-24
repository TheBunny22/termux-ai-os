"""Run backend tests from the repository root. Used by qa.config.json."""

from __future__ import annotations

import subprocess
import sys

from check import BACKEND, resolve_python

if __name__ == "__main__":
    command = [resolve_python(), "-m", "pytest", *sys.argv[1:]]
    raise SystemExit(subprocess.run(command, cwd=BACKEND, check=False).returncode)
