"""Standalone isolated agent worker process entrypoint.

Run by the supervisor via:
    python -m app.runtime.worker --agent-id <id> --process-id <gen>

Security guarantees:
- Holds NO database connection and NO raw provider API keys.
- Operates strictly inside its assigned working directory.
- Exits cleanly when stdin hits EOF (prevents zombie orphans if supervisor dies).
- Communicates solely via validated NDJSON frames on stdin/stdout.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from typing import Any

from app.runtime.protocol import decode_frame, encode_frame
from app.runtime.resources import sample_self_rss_bytes

_write_lock = threading.Lock()


def _send(msg_type: str, payload: dict[str, Any] | None = None) -> None:
    raw = encode_frame(msg_type, payload)
    with _write_lock:
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()


def _heartbeat_loop(
    process_id: str,
    interval_sec: float,
    stop_event: threading.Event,
    started_monotonic: float,
) -> None:
    while not stop_event.wait(timeout=interval_sec):
        try:
            _send(
                "heartbeat",
                {
                    "process_id": process_id,
                    "active_runs": 0,
                    "rss_bytes": sample_self_rss_bytes(),
                    "uptime_sec": round(time.monotonic() - started_monotonic, 2),
                },
            )
        except (BrokenPipeError, OSError):
            stop_event.set()
            return


def run_worker(agent_id: str, process_id: str) -> int:
    """Execute the NDJSON IPC event loop until shutdown or supervisor EOF."""
    stop_event = threading.Event()
    started = time.monotonic()
    heartbeat_thread: threading.Thread | None = None

    _send(
        "ready",
        {
            "agent_id": agent_id,
            "process_id": process_id,
            "pid": os.getpid(),
            "cwd": os.getcwd(),
        },
    )

    try:
        while not stop_event.is_set():
            line = sys.stdin.buffer.readline()
            if not line:
                # Supervisor closed pipe (or died): exit cleanly to avoid orphan processes.
                stop_event.set()
                break

            try:
                frame = decode_frame(line)
            except Exception as exc:
                _send(
                    "log",
                    {"level": "error", "message": f"Invalid IPC frame received: {exc}"},
                )
                continue

            if frame.type == "init":
                interval = float(frame.payload.get("heartbeat_interval_sec", 10))
                interval = max(0.2, min(120.0, interval))
                _send(
                    "log",
                    {
                        "level": "info",
                        "message": (
                            f"Worker initialized for model '{frame.payload.get('model')}' "
                            f"with {len(frame.payload.get('allowed_tools', []))} allowed tool(s)."
                        ),
                    },
                )
                if heartbeat_thread is None:
                    heartbeat_thread = threading.Thread(
                        target=_heartbeat_loop,
                        args=(process_id, interval, stop_event, started),
                        daemon=True,
                    )
                    heartbeat_thread.start()

            elif frame.type == "heartbeat.ack":
                continue

            elif frame.type == "shutdown":
                _send("log", {"level": "info", "message": "Graceful shutdown requested."})
                _send("goodbye", {"process_id": process_id})
                stop_event.set()
                break

    finally:
        stop_event.set()
        if heartbeat_thread is not None:
            heartbeat_thread.join(timeout=1.0)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Termux AI OS isolated agent worker")
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--process-id", required=True)
    args = parser.parse_args()
    return run_worker(args.agent_id, args.process_id)


if __name__ == "__main__":
    raise SystemExit(main())
