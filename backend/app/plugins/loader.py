"""Safe plugin discovery, SHA-256 integrity check, and controlled loading."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import inspect
import json
import sys
from pathlib import Path
from typing import Any

from app.domain.enums import ToolSourceType
from app.domain.errors import AppError, policy_denied
from app.plugins.manifest import PluginManifest
from app.security.path_guard import resolve_within_root
from app.tools.base import ToolDefinition, ToolExecutionContext
from app.tools.registry import ToolRegistry


_IGNORED_DIR_NAMES = frozenset({"__pycache__", ".git"})
_IGNORED_SUFFIXES = frozenset({".pyc", ".pyo"})


def compute_plugin_integrity(plugin_dir: Path, manifest_path: Path, entrypoint_path: Path) -> str:
    """Compute recursive SHA-256 digest over manifest.json and all plugin files.

    Includes every non-cache file inside ``plugin_dir`` (sorted by POSIX relative
    path) so tampering with imported helper modules invalidates approval.
    """
    resolved_dir = plugin_dir.resolve()
    files: list[tuple[str, Path]] = []

    for candidate in sorted(plugin_dir.rglob("*")):
        rel_parts = candidate.relative_to(plugin_dir).parts
        if any(part in _IGNORED_DIR_NAMES for part in rel_parts):
            continue
        if candidate.is_symlink():
            target = candidate.resolve()
            if target != resolved_dir and resolved_dir not in target.parents:
                raise policy_denied(
                    f"Plugin symlink '{candidate.relative_to(plugin_dir)}' escapes plugin folder."
                )
        if not candidate.is_file():
            continue
        if candidate.suffix in _IGNORED_SUFFIXES or candidate.name == ".DS_Store":
            continue
        rel_posix = candidate.relative_to(plugin_dir).as_posix()
        files.append((rel_posix, candidate))

    # Ensure manifest and entrypoint are always accounted for even if caller passes custom paths.
    seen = {rel for rel, _ in files}
    for extra in (manifest_path, entrypoint_path):
        try:
            rel_posix = extra.relative_to(plugin_dir).as_posix()
        except ValueError:
            rel_posix = extra.name
        if rel_posix not in seen and extra.is_file():
            files.append((rel_posix, extra))

    files.sort(key=lambda item: item[0])
    hasher = hashlib.sha256()
    for rel_posix, path in files:
        hasher.update(rel_posix.encode("utf-8"))
        hasher.update(b"\x00")
        hasher.update(path.read_bytes())
        hasher.update(b"\x00")
    return f"sha256:{hasher.hexdigest()}"


def inspect_plugin_dir(plugin_dir: Path) -> tuple[PluginManifest, Path, str]:
    """Validate manifest.json and entrypoint path containment, returning hash."""
    manifest_path = plugin_dir / "manifest.json"
    if not manifest_path.is_file():
        raise AppError("PLUGIN_INVALID", "Plugin directory is missing manifest.json.", 400)
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest = PluginManifest.model_validate(raw)

    entrypoint_path = resolve_within_root(plugin_dir, manifest.entrypoint)
    if entrypoint_path is None or not entrypoint_path.is_file():
        raise policy_denied(
            f"Plugin entrypoint '{manifest.entrypoint}' escapes plugin folder or does not exist."
        )

    digest = compute_plugin_integrity(plugin_dir, manifest_path, entrypoint_path)
    return manifest, entrypoint_path, digest


def _locate_plugin_dir(plugins_root: Path, entrypoint_path: Path) -> Path:
    root_resolved = plugins_root.resolve()
    current = entrypoint_path.parent.resolve()
    while current != root_resolved and root_resolved in current.parents:
        if (current / "manifest.json").is_file():
            return current
        current = current.parent
    return entrypoint_path.parent


def load_approved_plugin(
    *,
    plugin_id: str,
    plugins_root: Path,
    entrypoint_rel: str,
    expected_hash: str,
    tool_registry: ToolRegistry,
) -> int:
    """Verify SHA-256 hash matches admin-approved digest, then register tool handlers."""
    entrypoint_path = resolve_within_root(plugins_root, entrypoint_rel)
    if entrypoint_path is None or not entrypoint_path.is_file():
        raise policy_denied("Plugin entrypoint escapes plugins directory or is missing.")

    plugin_dir = _locate_plugin_dir(plugins_root, entrypoint_path)
    manifest, verified_entry, actual_hash = inspect_plugin_dir(plugin_dir)
    if actual_hash != expected_hash:
        raise policy_denied(
            "Plugin integrity hash mismatch! Files changed after admin approval — refusing to load."
        )

    module_name = f"termux_ai_os_plugin_{plugin_id.replace('-', '_')}"
    spec = importlib.util.spec_from_file_location(module_name, str(verified_entry))
    if spec is None or spec.loader is None:
        raise AppError("PLUGIN_LOAD_ERROR", "Unable to build module spec for plugin.", 500)

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)

    tool_registry.unregister_by_source(ToolSourceType.PLUGIN.value, plugin_id)
    registered_count = 0

    for tool_meta in manifest.tools:
        fn = getattr(module, tool_meta.handler, None)
        if not callable(fn):
            raise AppError(
                "PLUGIN_LOAD_ERROR",
                f"Declared tool handler '{tool_meta.handler}' not found in plugin.",
                500,
            )

        def _make_wrapper(callable_fn: Any) -> Any:
            async def _wrapped(args: dict[str, Any], ctx: ToolExecutionContext) -> Any:
                if inspect.iscoroutinefunction(callable_fn):
                    return await callable_fn(args, ctx)
                return await asyncio.to_thread(callable_fn, args, ctx)

            return _wrapped

        definition = ToolDefinition(
            source_type=ToolSourceType.PLUGIN,
            source_id=plugin_id,
            name=tool_meta.name,
            description=tool_meta.description,
            input_schema=tool_meta.input_schema,
            permission_scope=tool_meta.permission_scope,
            risk_level=tool_meta.risk_level,
            timeout_sec=tool_meta.timeout_sec,
            max_output_bytes=tool_meta.max_output_bytes,
        )
        tool_registry.register(definition, _make_wrapper(fn))
        registered_count += 1

    return registered_count
