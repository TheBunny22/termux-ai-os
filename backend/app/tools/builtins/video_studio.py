"""Multi-agent Video Studio tools: model routing, plan validation, cinematic render, QA frames."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import textwrap
from pathlib import Path
from typing import Any
from urllib.parse import quote

from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.domain.errors import policy_denied
from app.security.path_guard import resolve_within_root
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DESIGN_SYSTEM_PATH = _REPO_ROOT / "integrations" / "video-creator" / "design_system.json"
_DB_PATH = _REPO_ROOT / "backend" / "db" / "termux_ai_os.db"
_SAFE_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")
MAX_OUTPUT_BYTES = 16_384
RENDER_TIMEOUT_SEC = 180
MIN_QA_SCORE = 85

_ALLOWED_TRANSITIONS = frozenset({"fade", "smoothleft", "smoothup", "dissolve", "wipeleft"})

_ROLE_CAPABILITIES: dict[str, list[str]] = {
    "vs-orchestrator": ["planning", "tool_calling", "structured_json"],
    "vs-creative-director": ["reasoning", "multimodal", "creative"],
    "vs-content-research": ["web_research", "reasoning", "long_context", "writing"],
    "vs-storyboard-planner": ["visual_reasoning", "structured_planning"],
    "vs-visual-designer": ["design_systems", "visual_reasoning", "multimodal"],
    "vs-asset-agent": ["asset_search", "multimodal", "licensing"],
    "vs-motion-designer": ["creative", "animation", "timing"],
    "vs-video-engineer": ["coding", "reasoning", "tool_calling"],
    "vs-audio-designer": ["audio", "creative", "tool_calling"],
    "vs-qa-critic": ["visual_analysis", "reasoning", "critical_review"],
}

_PROVIDER_STRENGTHS: dict[str, dict[str, Any]] = {
    "gemini": {
        "caps": [
            "multimodal",
            "visual_analysis",
            "visual_reasoning",
            "long_context",
            "reasoning",
            "creative",
            "writing",
            "planning",
            "structured_json",
            "tool_calling",
            "coding",
        ],
        "models": {
            "fast": "gemini-3.5-flash-lite",
            "balanced": "gemini-3.5-flash-lite",
            "premium": "gemini-3.5-flash",
        },
    },
    "nvidia": {
        "caps": [
            "reasoning",
            "coding",
            "structured_json",
            "structured_planning",
            "planning",
            "tool_calling",
            "writing",
        ],
        "models": {
            "fast": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "balanced": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "premium": "nvidia/nemotron-3.5-lightning-30b-a3b",
        },
    },
    "openrouter": {
        "caps": [
            "reasoning",
            "coding",
            "creative",
            "writing",
            "multimodal",
            "visual_analysis",
            "structured_json",
            "tool_calling",
            "web_research",
        ],
        "models": {
            "fast": "nvidia/nemotron-3.5-lightning:free",
            "balanced": "nvidia/nemotron-3.5-super-vl:free",
            "premium": "nvidia/nemotron-3-ultra-550b-a55b:free",
        },
    },
}


def _safe_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in _SAFE_ENV_KEYS}


def _ws_path(ctx: ToolExecutionContext, rel_path: str, *, must_exist: bool) -> Path:
    cleaned = rel_path.strip()
    if not cleaned:
        raise ValueError("Path must not be empty.")
    target = resolve_within_root(ctx.workspace_dir, cleaned)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if must_exist and not target.is_file():
        raise FileNotFoundError(f"File '{cleaned}' does not exist in workspace.")
    return target


def _ws_read_studio(ctx: ToolExecutionContext, rel_path: str) -> Path:
    """Resolve a read-only studio file in ctx.workspace_dir or a sibling vs-* workspace."""
    cleaned = rel_path.strip()
    if not cleaned:
        raise ValueError("Path must not be empty.")
    target = resolve_within_root(ctx.workspace_dir, cleaned)
    if target is None:
        raise policy_denied("Path escapes the agent's restricted workspace directory.")
    if target.is_file():
        return target
    # Sibling lookup strictly limited to vs-* agent workspaces in the same agents/ parent.
    agents_root = ctx.workspace_dir.resolve().parent
    if _DB_PATH.is_file() and agents_root.is_dir():
        con = sqlite3.connect(str(_DB_PATH))
        try:
            vs_ids = [
                str(r[0])
                for r in con.execute("SELECT id FROM agents WHERE slug LIKE 'vs-%'").fetchall()
            ]
        finally:
            con.close()
        for vid in vs_ids:
            cand = resolve_within_root(agents_root / vid, cleaned)
            if cand is not None and cand.is_file():
                return cand
    raise FileNotFoundError(f"File '{cleaned}' does not exist in studio workspaces.")


def _load_design_system() -> dict[str, Any]:
    if _DESIGN_SYSTEM_PATH.is_file():
        return json.loads(_DESIGN_SYSTEM_PATH.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
    raise FileNotFoundError("integrations/video-creator/design_system.json is missing.")


def _esc_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("\n", " ")
    )


def _hex_ff(color: str) -> str:
    """Convert '#070b14' or '#0f172a@0.78' to FFmpeg '0x070b14' / '0x0f172a@0.78'."""
    return color.replace("#", "0x")


async def _run_proc(cmd: list[str], *, cwd: Path, timeout_sec: float) -> dict[str, Any]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd),
        env=_safe_env(),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise TimeoutError(f"Command timed out after {timeout_sec}s.") from None
    return {
        "returncode": proc.returncode,
        "stdout": stdout_b[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace"),
        "stderr": stderr_b[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace"),
    }


def _read_enabled_providers() -> list[dict[str, str]]:
    if not _DB_PATH.is_file():
        return []
    con = sqlite3.connect(str(_DB_PATH))
    try:
        rows = con.execute(
            "SELECT id, name, provider_type, default_model "
            "FROM provider_configs WHERE enabled = 1 ORDER BY name"
        ).fetchall()
    finally:
        con.close()
    return [
        {
            "id": str(r[0]),
            "name": str(r[1]),
            "provider_type": str(r[2]).lower(),
            "default_model": str(r[3] or ""),
        }
        for r in rows
    ]


async def _select_model(args: dict[str, Any], _ctx: ToolExecutionContext) -> dict[str, Any]:
    profile = str(args.get("profile", "balanced")).strip().lower()
    if profile not in {"fast", "balanced", "premium"}:
        raise ValueError("profile must be one of: fast, balanced, premium.")
    providers = _read_enabled_providers()
    routing: dict[str, dict[str, Any]] = {}
    for role, req_caps in _ROLE_CAPABILITIES.items():
        ranked: list[tuple[int, dict[str, str], str]] = []
        for p in providers:
            meta: dict[str, Any] = _PROVIDER_STRENGTHS.get(
                p["provider_type"], {"caps": [], "models": {}}
            )
            caps: set[str] = set(meta["caps"])
            score = sum(1 for c in req_caps if c in caps)
            models: dict[str, str] = meta["models"]
            model = p["default_model"] or models.get(profile, "")
            ranked.append((score, p, model))
        ranked.sort(key=lambda item: item[0], reverse=True)
        if ranked:
            best_score, best_p, best_model = ranked[0]
            fallbacks = [
                {"provider": p["name"], "provider_type": p["provider_type"], "model": m}
                for _, p, m in ranked[1:]
            ]
            routing[role] = {
                "required_capabilities": req_caps,
                "selected_provider": best_p["name"],
                "selected_provider_id": best_p["id"],
                "selected_model": best_model,
                "capability_score": f"{best_score}/{len(req_caps)}",
                "fallbacks": fallbacks,
            }
        else:
            routing[role] = {
                "required_capabilities": req_caps,
                "selected_provider": None,
                "selected_model": None,
                "capability_score": f"0/{len(req_caps)}",
                "fallbacks": [],
            }
    return {
        "profile": profile,
        "enabled_providers": [p["name"] for p in providers],
        "routing": routing,
    }


async def _plan_validate(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    plan_type = str(args.get("plan_type", "")).strip().lower()
    raw_data = args.get("data")
    path_str = str(args.get("path", "")).strip()
    if raw_data is None and path_str:
        target = _ws_path(ctx, path_str, must_exist=True)
        raw_data = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError("Provide either 'data' (JSON object) or 'path' to a workspace JSON file.")

    errors: list[str] = []
    if plan_type == "creative_brief":
        for key in (
            "concept", "audience", "mood", "visual_direction", "color_system", "typography",
        ):
            val = raw_data.get(key)
            if not val or (isinstance(val, str) and len(val.strip()) < 6):
                errors.append(f"Missing or too vague: '{key}'.")
    elif plan_type == "content_plan":
        scenes = raw_data.get("scenes")
        if not isinstance(scenes, list) or len(scenes) < 2:
            errors.append("'scenes' must contain at least 2 entries.")
        else:
            for idx, s in enumerate(scenes):
                if not isinstance(s, dict) or not str(s.get("objective", "")).strip():
                    errors.append(f"scenes[{idx}] missing 'objective'.")
    elif plan_type == "storyboard":
        scenes = raw_data.get("scenes")
        if not isinstance(scenes, list) or len(scenes) < 2:
            errors.append("'scenes' must contain at least 2 scenes.")
        else:
            total = 0.0
            for idx, s in enumerate(scenes):
                if not isinstance(s, dict):
                    errors.append(f"scenes[{idx}] must be an object.")
                    continue
                dur = float(s.get("duration_sec", 0))
                if dur <= 0:
                    errors.append(f"scenes[{idx}] duration_sec must be > 0.")
                total += dur
                if not str(s.get("headline", "")).strip():
                    errors.append(f"scenes[{idx}] missing 'headline'.")
                if not str(s.get("narrative_purpose", "")).strip():
                    errors.append(f"scenes[{idx}] missing 'narrative_purpose'.")
            if total < 3.0:
                errors.append(f"Total duration ({total:.1f}s) is too short (< 3s).")
    elif plan_type == "visual_qa_report":
        score = float(raw_data.get("overall_score", -1))
        if score < 0 or score > 100:
            errors.append("'overall_score' must be between 0 and 100.")
        if not isinstance(raw_data.get("defects"), list):
            errors.append("'defects' must be a list.")
        if score < MIN_QA_SCORE:
            corrections = raw_data.get("required_corrections")
            if not isinstance(corrections, list) or not corrections:
                errors.append(
                    f"Score {score} < {MIN_QA_SCORE} requires non-empty 'required_corrections'."
                )
    else:
        raise ValueError(
            "plan_type must be one of: creative_brief, content_plan, storyboard, visual_qa_report."
        )

    qa_accepted = (
        float(raw_data.get("overall_score", 0)) >= MIN_QA_SCORE
        if plan_type == "visual_qa_report" and not errors
        else None
    )
    return {
        "plan_type": plan_type,
        "valid": len(errors) == 0,
        "errors": errors,
        "qa_accepted": qa_accepted,
        "min_qa_score": MIN_QA_SCORE if plan_type == "visual_qa_report" else None,
    }


def _build_scene_filter(
    *,
    width: int,
    height: int,
    duration: float,
    palette: dict[str, str],
    typography: dict[str, Any],
    aspect: str,
    scene: dict[str, Any],
    scene_idx: int,
    scene_count: int,
) -> str:
    scale = typography["scale"][aspect]
    safe_x = int(scale["safe_x"])
    card_w = width - safe_x * 2
    card_h = int(height * (0.44 if aspect == "9:16" else 0.56))
    card_y = (height - card_h) // 2

    kicker_raw = scene.get("kicker") or scene.get("tagline") or f"SCENE {scene_idx + 1}"
    kicker = _esc_drawtext(str(kicker_raw).upper()[:42])
    raw_headline = str(
        scene.get("headline") or scene.get("title") or "Untitled Scene"
    ).strip()
    wrap_w = 18 if aspect == "9:16" else 28
    headline_lines = textwrap.wrap(raw_headline, width=wrap_w)[:3] or ["Untitled"]
    raw_sub = str(
        scene.get("subline") or scene.get("body") or scene.get("description") or ""
    ).strip()
    sub_wrap = 32 if aspect == "9:16" else 52
    sub_lines = textwrap.wrap(raw_sub, width=sub_wrap)[:2] if raw_sub else []

    head_font = typography["headline_font"]
    body_font = typography["body_font"]
    head_size = int(scale["headline"])
    sub_size = int(scale["subline"])
    kick_size = int(scale["kicker"])
    meta_size = int(scale["meta"])

    accent = _hex_ff(palette["accent"])
    card_bg = _hex_ff(palette["card"])
    text_col = _hex_ff(palette["text"])
    muted_col = _hex_ff(palette["muted"])

    # Smooth cubic ease-out fade & vertical drift (0.0 -> 0.55s entrance, hold).
    fade_in = r"min(1\,t/0.55)"
    rise = r"round((1-pow(max(0\,1-t/0.65)\,3))*42)"

    filters = [
        # Atmospheric radial vignette + subtle animated card backing
        "vignette=PI/4.5",
        f"drawbox=x={safe_x}:y={card_y}:w={card_w}:h={card_h}:color={card_bg}:t=fill",
        f"drawbox=x={safe_x}:y={card_y}:w={card_w}:h=6:color={accent}:t=fill",
        # Subtle bottom accent rule inside card
        f"drawbox=x={safe_x}:y={card_y + card_h - 3}:w={card_w}:h=3:color={accent}@0.55:t=fill",
        # Kicker label
        (
            f"drawtext=fontfile={body_font}:text='{kicker}':fontsize={kick_size}:"
            f"fontcolor={accent}:x={safe_x + 48}:y={card_y + 44}:alpha='{fade_in}'"
        ),
        # Scene index badge (top-right inside card)
        (
            f"drawtext=fontfile={body_font}:text='{scene_idx + 1:02d} / {scene_count:02d}':"
            f"fontsize={meta_size}:fontcolor={muted_col}:"
            f"x={safe_x + card_w - 130}:y={card_y + 46}:alpha='{fade_in}'"
        ),
    ]

    line_y = card_y + 128
    for line in headline_lines:
        esc = _esc_drawtext(line)
        filters.append(
            f"drawtext=fontfile={head_font}:text='{esc}':fontsize={head_size}:"
            f"fontcolor={text_col}:x={safe_x + 48}:y={line_y}+{rise}:alpha='{fade_in}'"
        )
        line_y += int(head_size * 1.18)

    sub_fade = r"min(1\,max(0\,(t-0.25)/0.55))"
    sub_y = line_y + 28
    for sline in sub_lines:
        esc = _esc_drawtext(sline)
        filters.append(
            f"drawtext=fontfile={body_font}:text='{esc}':fontsize={sub_size}:"
            f"fontcolor={muted_col}:x={safe_x + 48}:y={sub_y}:alpha='{sub_fade}'"
        )
        sub_y += int(sub_size * 1.32)

    return ",".join(filters)


async def _render_storyboard(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is not installed on this host.")
    ds = _load_design_system()
    aspect = str(args.get("aspect", "9:16")).strip()
    if aspect not in ds["resolutions"]:
        raise ValueError("aspect must be one of: 9:16, 16:9, 1:1.")
    width, height = int(ds["resolutions"][aspect][0]), int(ds["resolutions"][aspect][1])
    fps = 24
    palette_name = str(args.get("palette", "obsidian-cyan")).strip()
    palette = ds["palettes"].get(palette_name) or ds["palettes"]["obsidian-cyan"]
    transition = str(args.get("transition", "fade")).strip().lower()
    if transition not in _ALLOWED_TRANSITIONS:
        transition = "fade"
    trans_dur = 0.45

    scenes = args.get("scenes")
    sb_path = str(args.get("storyboard_path", "")).strip()
    if scenes is None and sb_path:
        sb_file = _ws_read_studio(ctx, sb_path)
        sb_data = json.loads(sb_file.read_text(encoding="utf-8"))
        scenes = sb_data.get("scenes")
        if "aspect" not in args and sb_data.get("aspect") in ds["resolutions"]:
            aspect = str(sb_data["aspect"])
            width, height = int(ds["resolutions"][aspect][0]), int(ds["resolutions"][aspect][1])
        if "palette" not in args and sb_data.get("palette") in ds["palettes"]:
            palette_name = str(sb_data["palette"])
            palette = ds["palettes"][palette_name]
        if "transition" not in args and str(sb_data.get("transition", "")).lower() in (
            _ALLOWED_TRANSITIONS
        ):
            transition = str(sb_data["transition"]).lower()
    if not isinstance(scenes, list) or len(scenes) < 1:
        raise ValueError("Provide 'scenes' list or 'storyboard_path' with at least 1 scene.")

    out_rel = str(args.get("output_path", "studio_reel.mp4")).strip() or "studio_reel.mp4"
    out_path = _ws_path(ctx, out_rel, must_exist=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_path.parent / f".tmp_{out_path.stem}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    clip_paths: list[Path] = []
    durations: list[float] = []
    try:
        scene_targets: list[float] = []
        for idx, scene in enumerate(scenes):
            raw_dur = scene.get("duration_sec")
            if raw_dur is None:
                raw_dur = scene.get("duration", 4.0)
            target_dur = max(1.8, float(raw_dur))
            scene_targets.append(target_dur)
            # Pad non-final clips by trans_dur so xfade overlap preserves exact total duration.
            clip_dur = target_dur + (trans_dur if idx < len(scenes) - 1 else 0.0)
            durations.append(clip_dur)
            clip = tmp_dir / f"scene_{idx:02d}.mp4"
            bg_c0 = _hex_ff(palette["bg_top"])
            bg_c1 = _hex_ff(palette["bg_bottom"])
            bg_c2 = _hex_ff(palette["accent_alt"] if idx % 2 else palette["accent"])
            grad_src = (
                f"gradients=s={width}x{height}:r={fps}:d={clip_dur:.3f}:"
                f"c0={bg_c0}:c1={bg_c1}:c2={bg_c2}:nb_colors=3:speed=0.015:type=radial"
            )
            vf = _build_scene_filter(
                width=width,
                height=height,
                duration=clip_dur,
                palette=palette,
                typography=ds["typography"],
                aspect=aspect,
                scene=scene,
                scene_idx=idx,
                scene_count=len(scenes),
            )
            res = await _run_proc(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", grad_src,
                    "-vf", f"{vf},format=yuv420p",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                    "-r", str(fps), "-an", str(clip),
                ],
                cwd=ctx.workspace_dir,
                timeout_sec=RENDER_TIMEOUT_SEC,
            )
            if res["returncode"] != 0:
                raise RuntimeError(f"Scene {idx} render failed: {res['stderr'][-500:]}")
            clip_paths.append(clip)

        # Concatenate with real xfade transitions
        silent_out = tmp_dir / "joined.mp4"
        if len(clip_paths) == 1:
            shutil.copy2(clip_paths[0], silent_out)
            total_dur = durations[0]
        else:
            cmd = ["ffmpeg", "-y"]
            for cp in clip_paths:
                cmd += ["-i", str(cp)]
            fc_parts: list[str] = []
            offset = durations[0] - trans_dur
            prev = "[0:v]"
            for i in range(1, len(clip_paths)):
                nxt = f"[v{i}]" if i < len(clip_paths) - 1 else "[vout]"
                fc_parts.append(
                    f"{prev}[{i}:v]xfade=transition={transition}:"
                    f"duration={trans_dur:.2f}:offset={max(0.1, offset):.3f}{nxt}"
                )
                prev = nxt
                offset += durations[i] - trans_dur
            total_dur = sum(durations) - trans_dur * (len(clip_paths) - 1)
            cmd += [
                "-filter_complex", ";".join(fc_parts),
                "-map", "[vout]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(silent_out),
            ]
            res = await _run_proc(cmd, cwd=ctx.workspace_dir, timeout_sec=RENDER_TIMEOUT_SEC)
            if res["returncode"] != 0:
                raise RuntimeError(f"xfade join failed: {res['stderr'][-500:]}")

        audio_rel = str(args.get("audio_path", "")).strip()
        if audio_rel:
            audio_file = _ws_read_studio(ctx, audio_rel)
            res = await _run_proc(
                [
                    "ffmpeg", "-y", "-i", str(silent_out), "-i", str(audio_file),
                    "-filter_complex",
                    f"[1:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad=whole_dur={total_dur:.3f}[a]",
                    "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_path),
                ],
                cwd=ctx.workspace_dir,
                timeout_sec=RENDER_TIMEOUT_SEC,
            )
            if res["returncode"] != 0:
                raise RuntimeError(f"audio mux failed: {res['stderr'][-500:]}")
        else:
            shutil.copy2(silent_out, out_path)

        # Generate thumbnail PNG from mid of first scene
        thumb_rel = f"{out_path.stem}_thumb.png"
        thumb_path = out_path.parent / thumb_rel
        await _run_proc(
            ["ffmpeg", "-y", "-ss", "0.8", "-i", str(out_path), "-frames:v", "1", str(thumb_path)],
            cwd=ctx.workspace_dir,
            timeout_sec=30.0,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    rel_out = str(out_path.relative_to(ctx.workspace_dir.resolve()))
    dl = f"/api/v1/agents/{ctx.agent_id}/files/content?path={quote(rel_out)}"
    src = f"{dl}&inline=1"
    payload = json.dumps({"src": src, "downloadUrl": dl, "title": out_path.name})
    return {
        "output_path": rel_out,
        "thumbnail_path": str(thumb_path.relative_to(ctx.workspace_dir.resolve()))
        if thumb_path.exists()
        else None,
        "bytes": out_path.stat().st_size,
        "resolution": f"{width}x{height}",
        "aspect": aspect,
        "fps": fps,
        "duration_sec": round(total_dur, 2),
        "palette": palette_name,
        "transition": transition,
        "scene_count": len(scenes),
        "preview_url": src,
        "download_url": dl,
        "video_block": f"```video\n{payload}\n```",
    }


async def _extract_frames(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is not installed on this host.")
    in_path = _ws_read_studio(ctx, str(args.get("input_path", "")))
    count = max(2, min(12, int(args.get("count", 6))))
    out_dir_rel = str(args.get("output_dir", "qa_frames")).strip() or "qa_frames"
    out_dir = _ws_path(ctx, out_dir_rel, must_exist=False)
    out_dir.mkdir(parents=True, exist_ok=True)

    probe = await _run_proc(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(in_path),
        ],
        cwd=ctx.workspace_dir,
        timeout_sec=20.0,
    )
    dur = max(0.5, float(probe["stdout"].strip() or "1.0"))
    fps_expr = f"{count / dur:.4f}"
    pattern = out_dir / "frame_%02d.png"
    res = await _run_proc(
        [
            "ffmpeg", "-y", "-i", str(in_path),
            "-vf", f"fps={fps_expr},scale=360:-1",
            "-frames:v", str(count), str(pattern),
        ],
        cwd=ctx.workspace_dir,
        timeout_sec=45.0,
    )
    if res["returncode"] != 0:
        raise RuntimeError(f"Frame extraction failed: {res['stderr'][:500]}")

    sheet_path = out_dir / "qa_contact_sheet.png"
    cols = 3
    rows = (count + cols - 1) // cols
    await _run_proc(
        [
            "ffmpeg", "-y", "-i", str(pattern),
            "-vf", f"tile={cols}x{rows}:padding=8:margin=8:color=0x0b1020",
            "-frames:v", "1", str(sheet_path),
        ],
        cwd=ctx.workspace_dir,
        timeout_sec=30.0,
    )
    frames = sorted(
        str(p.relative_to(ctx.workspace_dir.resolve())) for p in out_dir.glob("frame_*.png")
    )
    return {
        "duration_sec": round(dur, 2),
        "frame_count": len(frames),
        "frames": frames,
        "contact_sheet": str(sheet_path.relative_to(ctx.workspace_dir.resolve()))
        if sheet_path.exists()
        else None,
    }


def get_video_studio_tools() -> list[tuple[ToolDefinition, ToolHandler]]:
    return [
        (
            ToolDefinition(
                name="video.select_model",
                description=(
                    "Inspect live configured providers and select optimal provider/model routing "
                    "with fallback chains for each video studio role (fast / balanced / premium)."
                ),
                source_type=ToolSourceType.BUILTIN,
                permission_scope="video.select_model",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
                input_schema={
                    "type": "object",
                    "properties": {
                        "profile": {"type": "string", "enum": ["fast", "balanced", "premium"]},
                    },
                    "additionalProperties": False,
                },
            ),
            _select_model,
        ),
        (
            ToolDefinition(
                name="video.plan_validate",
                description=(
                    "Validate creative_brief, content_plan, storyboard, or visual_qa_report JSON "
                    "(enforces non-vague briefs, scene purposes, and QA score >= 85)."
                ),
                source_type=ToolSourceType.BUILTIN,
                permission_scope="video.plan_validate",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
                input_schema={
                    "type": "object",
                    "properties": {
                        "plan_type": {
                            "type": "string",
                            "enum": [
                                "creative_brief",
                                "content_plan",
                                "storyboard",
                                "visual_qa_report",
                            ],
                        },
                        "data": {"type": "object"},
                        "path": {"type": "string", "maxLength": 240},
                    },
                    "required": ["plan_type"],
                    "additionalProperties": False,
                },
            ),
            _plan_validate,
        ),
        (
            ToolDefinition(
                name="video.render_storyboard",
                description=(
                    "Render a polished multi-scene motion-graphics MP4 (1080x1920 9:16, 16:9, or "
                    "1:1 @ 24 FPS) with atmospheric gradients, vignette, eased typography, card "
                    "layout, xfade transitions, optional normalized audio, thumbnail, and "
                    "video_block."
                ),
                source_type=ToolSourceType.BUILTIN,
                permission_scope="video.render_storyboard",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=RENDER_TIMEOUT_SEC + 15,
                input_schema={
                    "type": "object",
                    "properties": {
                        "scenes": {"type": "array", "items": {"type": "object"}},
                        "storyboard_path": {"type": "string", "maxLength": 240},
                        "output_path": {"type": "string", "maxLength": 240},
                        "audio_path": {"type": "string", "maxLength": 240},
                        "aspect": {"type": "string", "enum": ["9:16", "16:9", "1:1"]},
                        "palette": {
                            "type": "string",
                            "enum": [
                                "obsidian-cyan",
                                "indigo-violet",
                                "ember-slate",
                                "emerald-carbon",
                            ],
                        },
                        "transition": {
                            "type": "string",
                            "enum": ["fade", "smoothleft", "smoothup", "dissolve", "wipeleft"],
                        },
                    },
                    "additionalProperties": False,
                },
            ),
            _render_storyboard,
        ),
        (
            ToolDefinition(
                name="video.extract_frames",
                description=(
                    "Extract representative PNG frames from a workspace MP4 and stitch a contact "
                    "sheet (qa_contact_sheet.png) for independent visual QA inspection."
                ),
                source_type=ToolSourceType.BUILTIN,
                permission_scope="video.extract_frames",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=60,
                input_schema={
                    "type": "object",
                    "properties": {
                        "input_path": {"type": "string", "minLength": 1, "maxLength": 240},
                        "output_dir": {"type": "string", "maxLength": 240},
                        "count": {"type": "integer", "minimum": 2, "maximum": 12},
                    },
                    "required": ["input_path"],
                    "additionalProperties": False,
                },
            ),
            _extract_frames,
        ),
    ]


__all__ = ["get_video_studio_tools"]
