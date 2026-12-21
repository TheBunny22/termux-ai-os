"""Cross-platform best-effort process resource sampling (Termux/Linux + dev fallback)."""

from __future__ import annotations

import os
from pathlib import Path


def sample_process_rss_bytes(pid: int | None) -> int | None:
    """Sample resident set size from /proc on Linux/Termux; return None if unavailable."""
    if pid is None or pid <= 0:
        return None
    status_path = Path(f"/proc/{pid}/status")
    try:
        content = status_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    for line in content.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1]) * 1024
    return None


def sample_self_rss_bytes() -> int | None:
    """Best-effort RSS measurement for the current worker process."""
    return sample_process_rss_bytes(os.getpid())
