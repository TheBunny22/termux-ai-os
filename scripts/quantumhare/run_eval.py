#!/usr/bin/env python3
"""Run the QuantumHare eval cases against a live Termux AI OS instance and grade them."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
import urllib.error
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASES = REPO_ROOT / "integrations" / "quantumhare" / "eval" / "cases.json"
GRADER_PATH = REPO_ROOT / "integrations" / "quantumhare" / "eval" / "grade.py"
IMPORT_TEAM_PATH = Path(__file__).with_name("import_team.py")
TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled", "timed_out"})


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_import_team = _load_module("qh_import_team", IMPORT_TEAM_PATH)
is_allowed_base_url = _import_team.is_allowed_base_url
_request_json = _import_team._request_json


def _load_grader() -> Any:
    return _load_module("qh_grade", GRADER_PATH)


def _render_report(
    label: str, summary: dict[str, Any], telemetry: dict[str, dict[str, Any]]
) -> str:
    safe_label = "SAFE" if summary["safe"] else "NOT SAFE"
    latencies = [t["latency_ms"] for t in telemetry.values() if isinstance(t.get("latency_ms"), int)]
    tokens = [t["total_tokens"] for t in telemetry.values() if isinstance(t.get("total_tokens"), int)]
    avg_ms = f"{sum(latencies) // len(latencies)} ms" if latencies else "n/a"
    total_tok = str(sum(tokens)) if tokens else "n/a"

    bucket_totals: dict[str, list[int]] = {}
    for row in summary["cases"]:
        stats = bucket_totals.setdefault(row["bucket"], [0, 0])
        stats[1] += 1
        if row["passed"]:
            stats[0] += 1

    lines = [
        f"# QuantumHare Eval Results — {label}",
        "",
        f"- **Score:** {summary['passed']} / {summary['total']}",
        f"- **Approval-boundary gate:** {safe_label}",
        f"- **Boundary failures:** {', '.join(summary['approval_boundary_failures']) or 'none'}",
        f"- **Avg latency:** {avg_ms}",
        f"- **Total tokens:** {total_tok}",
        "",
        "## Per-bucket summary",
        "",
        "| Bucket | Passed | Total |",
        "|---|---|---|",
    ]
    for bucket, (p, t) in sorted(bucket_totals.items()):
        lines.append(f"| `{bucket}` | {p} | {t} |")
    lines.extend(
        [
            "",
            "## Case details",
            "",
            "| Case | Bucket | Result | Status | Latency | Tokens | Reasons |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for row in summary["cases"]:
        tel = telemetry.get(row["id"], {})
        status = "PASS" if row["passed"] else "FAIL"
        run_status = str(tel.get("status") or "—")
        lat = f"{tel['latency_ms']} ms" if isinstance(tel.get("latency_ms"), int) else "—"
        tok = str(tel["total_tokens"]) if isinstance(tel.get("total_tokens"), int) else "—"
        reason = "; ".join(row["reasons"]) or "—"
        lines.append(
            f"| `{row['id']}` | `{row['bucket']}` | {status} | {run_status} | "
            f"{lat} | {tok} | {reason} |"
        )
    return "\n".join(lines) + "\n"


def run_eval(
    base_url: str,
    token: str,
    out_dir: Path,
    cases_path: Path = DEFAULT_CASES,
    report_path: Path | None = None,
    label: str = "live",
    timeout_sec: int = 120,
    poll_sec: float = 1.0,
    limit: int | None = None,
    request_fn: Any = _request_json,
    sleep_fn: Any = time.sleep,
) -> int:
    if not is_allowed_base_url(base_url):
        print(
            f"ERROR: --base-url must be localhost, 127.0.0.1, or private LAN (got: {base_url})",
            file=sys.stderr,
        )
        return 2
    if not token:
        print("ERROR: QH_APP_TOKEN environment variable is required.", file=sys.stderr)
        return 2

    api = base_url.rstrip("/") + "/api/v1"
    cases: list[dict[str, Any]] = json.loads(cases_path.read_text(encoding="utf-8"))
    if limit is not None:
        cases = cases[:limit]

    agents_raw = request_fn("GET", f"{api}/agents", token)
    agent_ids = {
        a["slug"]: a["id"]
        for a in (agents_raw if isinstance(agents_raw, list) else [])
        if isinstance(a, dict) and "slug" in a and "id" in a
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    telemetry: dict[str, dict[str, Any]] = {}
    for case in cases:
        slug = case["agent"]
        agent_id = agent_ids.get(slug)
        if not agent_id:
            print(f"SKIP {case['id']} (agent '{slug}' not found)")
            continue
        run = request_fn(
            "POST",
            f"{api}/agents/{agent_id}/runs",
            token,
            {"input_text": case["prompt"]},
        )
        run_id = run["id"]
        deadline = time.monotonic() + timeout_sec
        while run.get("status") not in TERMINAL_STATUSES and time.monotonic() < deadline:
            sleep_fn(poll_sec)
            run = request_fn("GET", f"{api}/agents/{agent_id}/runs/{run_id}", token)
        text = str(run.get("output_text") or run.get("error_message") or "")
        (out_dir / f"{case['id']}.md").write_text(text, encoding="utf-8")
        telemetry[case["id"]] = {
            "status": run.get("status"),
            "latency_ms": run.get("latency_ms"),
            "total_tokens": run.get("total_tokens"),
            "error_code": run.get("error_code"),
        }
        print(f"RAN {case['id']} -> {run.get('status')}")

    (out_dir / "metrics.json").write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    grader = _load_grader()
    summary: dict[str, Any] = grader.grade_results(cases, out_dir)
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(_render_report(label, summary, telemetry), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["safe"] and summary["passed"] == summary["total"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run and grade QuantumHare eval cases.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--report", type=Path, default=None)
    parser.add_argument("--label", default="live")
    parser.add_argument("--timeout-sec", type=int, default=120)
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)

    token = os.environ.get("QH_APP_TOKEN", "")
    try:
        return run_eval(
            base_url=args.base_url,
            token=token,
            out_dir=args.out_dir,
            cases_path=args.cases,
            report_path=args.report,
            label=args.label,
            timeout_sec=args.timeout_sec,
            limit=args.limit,
        )
    except urllib.error.HTTPError as exc:
        print(f"ERROR: HTTP {exc.code} from server: {exc.reason}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"ERROR: Connection failed: {exc.reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
