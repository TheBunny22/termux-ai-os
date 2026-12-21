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


def parse_proc_meminfo(content: str) -> tuple[int | None, int | None]:
    """Parse ``MemTotal`` and used bytes from Linux/Termux ``/proc/meminfo`` text."""
    total_kb: int | None = None
    available_kb: int | None = None
    for line in content.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                total_kb = int(parts[1])
        elif line.startswith("MemAvailable:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                available_kb = int(parts[1])
    if total_kb is None:
        return None, None
    total_bytes = total_kb * 1024
    if available_kb is None:
        return total_bytes, None
    used_bytes = max(0, (total_kb - available_kb) * 1024)
    return total_bytes, used_bytes


def sample_host_memory_bytes() -> tuple[int | None, int | None]:
    """Return ``(total_bytes, used_bytes)`` on Linux/Termux, or ``(None, None)`` elsewhere."""
    try:
        content = Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None, None
    return parse_proc_meminfo(content)


def sample_load_average_1m() -> float | None:
    """Return 1-minute OS load average when supported (Linux/Termux/POSIX)."""
    if not hasattr(os, "getloadavg"):
        return None
    try:
        load1, _load5, _load15 = os.getloadavg()
        return round(float(load1), 2)
    except OSError:
        return None
