#!/usr/bin/env python3
"""Import the QuantumHare agent blueprints into a running Termux AI OS instance."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_BLUEPRINTS_DIR = Path(__file__).resolve().parents[2] / "integrations" / "quantumhare" / "blueprints"
ORCHESTRATOR_STEM = "qh-orchestrator"


def is_allowed_base_url(raw_url: str) -> bool:
    """Allow only loopback or RFC1918/private LAN HTTP(S) base URLs."""
    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.strip().lower()
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


def ordered_blueprints(blueprints_dir: Path) -> list[Path]:
    """Return specialist blueprints first (sorted), orchestrator last."""
    files = sorted(p for p in blueprints_dir.glob("qh-*.json") if p.is_file())
    specialists = [p for p in files if p.stem != ORCHESTRATOR_STEM]
    orchestrators = [p for p in files if p.stem == ORCHESTRATOR_STEM]
    return specialists + orchestrators


def is_pending_skill_warning(warning: str) -> bool:
    low = warning.lower()
    return "skill" in low and ("approv" in low or "pending" in low or "not approved" in low)


def _request_json(
    method: str,
    url: str,
    token: str,
    body: dict[str, Any] | None = None,
    timeout: int = 30,
) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def update_agent(
    api: str, token: str, agent: dict[str, Any], blueprint: dict[str, Any], request_fn: Any
) -> None:
    """Add missing tools and answer room to an agent. Its chats and memories stay."""
    slug = agent["slug"]
    url = f"{api}/agents/{agent['id']}"
    current = request_fn("GET", f"{url}/permissions", token) or []
    keys = ("scope_type", "resource_id", "action", "allowed")
    grants = [{key: item[key] for key in keys} for item in current]
    known = {g["resource_id"]: g["allowed"] for g in grants if g["scope_type"] == "tool"}
    missing = [t for t in blueprint.get("tools", []) if t not in known]
    for tool in blueprint.get("tools", []):
        if known.get(tool) is False:
            print(f"  KEEP {slug}: '{tool}' was switched off in the app and stays off")
    if missing:
        grants += [
            {"scope_type": "tool", "resource_id": t, "action": "invoke", "allowed": True}
            for t in missing
        ]
        request_fn("PUT", f"{url}/permissions", token, grants)

    params = dict(agent.get("parameters") or {})
    wanted = int(blueprint.get("parameters", {}).get("max_tokens", 0))
    raised = wanted > int(params.get("max_tokens", 0))
    if raised:
        body = {"parameters": {**params, "max_tokens": wanted}}
        request_fn("PATCH", url, token, body)
    tools_note = ", ".join(missing) or "none"
    tokens_note = str(wanted) if raised else "unchanged"
    print(f"UPDATE {slug} (tools added: {tools_note}; max_tokens: {tokens_note})")


def import_team(
    base_url: str,
    provider_id: str,
    token: str,
    model: str = "",
    blueprints_dir: Path = DEFAULT_BLUEPRINTS_DIR,
    replace: bool = False,
    update: bool = False,
    request_fn: Any = _request_json,
) -> int:
    if not is_allowed_base_url(base_url):
        print(f"ERROR: --base-url must be localhost, 127.0.0.1, or a private LAN URL (got: {base_url})", file=sys.stderr)
        return 2
    if not token:
        print("ERROR: QH_APP_TOKEN environment variable is required.", file=sys.stderr)
        return 2

    api = base_url.rstrip("/") + "/api/v1"
    files = ordered_blueprints(blueprints_dir)
    if not files:
        print(f"ERROR: No qh-*.json blueprints found in {blueprints_dir}", file=sys.stderr)
        return 1

    existing_list = request_fn("GET", f"{api}/agents", token)
    existing_by_slug = {
        a["slug"]: a["id"]
        for a in (existing_list if isinstance(existing_list, list) else [])
        if isinstance(a, dict) and "slug" in a and "id" in a
    }

    unexpected_warnings: list[str] = []
    for path in files:
        slug = path.stem
        if slug in existing_by_slug:
            if update:
                agent = next(a for a in existing_list if a.get("slug") == slug)
                blueprint = json.loads(path.read_text(encoding="utf-8"))
                update_agent(api, token, agent, blueprint, request_fn)
                continue
            if not replace:
                print(f"SKIP {slug} (already exists; pass --update to add missing settings)")
                continue
            request_fn("DELETE", f"{api}/agents/{existing_by_slug[slug]}", token)
            print(f"DELETE {slug}")

        blueprint = json.loads(path.read_text(encoding="utf-8"))
        if model and not str(blueprint.get("model", "")).strip():
            blueprint["model"] = model
        payload = {"slug": slug, "provider_id": provider_id, "blueprint": blueprint}
        res = request_fn("POST", f"{api}/agents/import", token, payload)
        warnings = res.get("warnings", []) if isinstance(res, dict) else []
        print(f"IMPORT {slug} (warnings: {len(warnings)})")
        for w in warnings:
            print(f"  WARNING [{slug}]: {w}")
            if not is_pending_skill_warning(str(w)):
                unexpected_warnings.append(f"{slug}: {w}")

    if unexpected_warnings:
        print(f"ERROR: {len(unexpected_warnings)} unexpected warning(s) during import.", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import QuantumHare qh-* blueprints into Termux AI OS.")
    parser.add_argument("--base-url", required=True, help="App base URL (localhost, 127.0.0.1, or private LAN)")
    parser.add_argument("--provider-id", required=True, help="Provider ID to assign to imported agents")
    parser.add_argument("--model", default="", help="Model ID to use when a blueprint leaves model empty")
    parser.add_argument("--blueprints-dir", type=Path, default=DEFAULT_BLUEPRINTS_DIR)
    existing = parser.add_mutually_exclusive_group()
    existing.add_argument(
        "--update",
        action="store_true",
        help="Add missing tools and max tokens to existing agents; keeps chats and memories",
    )
    existing.add_argument(
        "--replace", action="store_true", help="Delete and re-import existing slugs"
    )
    args = parser.parse_args(argv)

    token = os.environ.get("QH_APP_TOKEN", "")
    try:
        return import_team(
            base_url=args.base_url,
            provider_id=args.provider_id,
            token=token,
            model=args.model,
            blueprints_dir=args.blueprints_dir,
            replace=args.replace,
            update=args.update,
        )
    except urllib.error.HTTPError as exc:
        print(f"ERROR: HTTP {exc.code} from server: {exc.reason}", file=sys.stderr)
        return 1
    except urllib.error.URLError as exc:
        print(f"ERROR: Connection failed: {exc.reason}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
