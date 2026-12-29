"""Safe workspace-confined media, TTS, and ffmpeg/ffprobe built-in tools (no shell)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from app.domain.enums import ToolRiskLevel, ToolSourceType
from app.domain.errors import policy_denied
from app.security.path_guard import resolve_within_root
from app.tools.base import ToolDefinition, ToolExecutionContext, ToolHandler

MAX_TTS_CHARS = 5_000
MAX_OUTPUT_BYTES = 16_384
FFPROBE_TIMEOUT_SEC = 20
FFMPEG_TIMEOUT_SEC = 60
_SAFE_ENV_KEYS = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR")

_EDGE_SAMPLE_VOICES: tuple[str, ...] = (
    "en-US-AriaNeural",
    "en-US-GuyNeural",
    "en-GB-SoniaNeural",
    "en-IN-NeerjaNeural",
    "en-IN-PrabhatNeural",
    "hi-IN-SwaraNeural",
    "hi-IN-MadhurNeural",
)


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


_EDGE_RATE_RE = re.compile(r"^[+-]\d{1,3}%$")


def _normalize_edge_rate(raw: str) -> str:
    """Coerce common LLM rate strings ('normal', '1.0', '1.2x', 'slow', 'fast') to edge-tts %."""
    val = raw.strip().lower()
    if not val or val in {"normal", "default", "medium", "1", "1.0", "1.0x"}:
        return "+0%"
    if val == "slow":
        return "-15%"
    if val == "fast":
        return "+15%"
    if _EDGE_RATE_RE.match(val):
        return val
    try:
        mult = float(val.rstrip("x"))
    except ValueError:
        return "+0%"
    pct = max(-50, min(100, round((mult - 1.0) * 100)))
    return f"{pct:+d}%"


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


async def _tts_options(_args: dict[str, Any], _ctx: ToolExecutionContext) -> dict[str, Any]:
    engines: list[dict[str, Any]] = [
        {
            "engine": "edge_tts",
            "available": _has_module("edge_tts"),
            "offline": False,
            "format": "mp3",
            "sample_voices": list(_EDGE_SAMPLE_VOICES),
            "note": "High-quality neural voices (English, Hindi, Indian English, etc.).",
        },
        {
            "engine": "gtts",
            "available": _has_module("gtts"),
            "offline": False,
            "format": "mp3",
            "sample_voices": ["en", "en-in", "hi", "es", "fr"],
            "note": "Simple Google Translate TTS fallback (pass language code as voice).",
        },
        {
            "engine": "espeak",
            "available": shutil.which("espeak") is not None,
            "offline": True,
            "format": "wav",
            "sample_voices": ["en", "en-us", "en-gb", "hi"],
            "note": "Fast local offline speech synthesizer (robotic, zero network needed).",
        },
    ]
    return {
        "engines": engines,
        "ffmpeg_available": shutil.which("ffmpeg") is not None,
        "ffprobe_available": shutil.which("ffprobe") is not None,
        "transcription_note": (
            "Local openai-whisper is unavailable on Termux. Use media.ffmpeg "
            "(preset=extract_audio_16k or silence_detect) plus a hosted Whisper API "
            "(Groq/OpenAI/Gemini) or desktop faster-whisper for SRT/word timestamps."
        ),
    }


async def _tts_generate(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    engine = str(args.get("engine", "edge_tts")).strip().lower()
    text = str(args.get("text", "")).strip()
    out_rel = str(args.get("output_path", "")).strip()
    voice = str(args.get("voice", "")).strip()
    rate = str(args.get("rate", "+0%")).strip() or "+0%"

    if not text:
        raise ValueError("text must not be empty.")
    if len(text) > MAX_TTS_CHARS:
        raise ValueError(f"text exceeds maximum allowed length ({MAX_TTS_CHARS} chars).")
    out_path = _ws_path(ctx, out_rel, must_exist=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if engine == "edge_tts":
        if not _has_module("edge_tts"):
            raise RuntimeError("edge-tts is not installed in backend venv.")
        chosen_voice = voice or "en-US-AriaNeural"
        normalized_rate = _normalize_edge_rate(rate)
        import edge_tts

        communicate = edge_tts.Communicate(text, voice=chosen_voice, rate=normalized_rate)
        await communicate.save(str(out_path))
    elif engine == "gtts":
        if not _has_module("gtts"):
            raise RuntimeError("gTTS is not installed in backend venv.")
        chosen_voice = voice or "en"
        from gtts import gTTS  # type: ignore[import-untyped]

        tld = "co.in" if chosen_voice == "en-in" else "com"
        lang = "en" if chosen_voice == "en-in" else chosen_voice
        await asyncio.to_thread(lambda: gTTS(text=text, lang=lang, tld=tld).save(str(out_path)))
    elif engine == "espeak":
        if shutil.which("espeak") is None:
            raise RuntimeError("espeak is not installed on this host.")
        chosen_voice = voice or "en"
        res = await _run_proc(
            ["espeak", "-v", chosen_voice, "-w", str(out_path), text],
            cwd=ctx.workspace_dir,
            timeout_sec=30.0,
        )
        if res["returncode"] != 0:
            raise RuntimeError(f"espeak failed: {res['stderr'][:400]}")
    else:
        raise ValueError("engine must be one of: edge_tts, gtts, espeak.")

    return {
        "engine": engine,
        "voice": chosen_voice,
        "output_path": str(out_path.relative_to(ctx.workspace_dir.resolve())),
        "bytes": out_path.stat().st_size if out_path.exists() else 0,
    }


async def _ffprobe(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    if shutil.which("ffprobe") is None:
        raise RuntimeError("ffprobe is not installed on this host.")
    target = _ws_path(ctx, str(args.get("path", "")), must_exist=True)
    res = await _run_proc(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,size,bit_rate",
            "-show_streams",
            "-of",
            "json",
            str(target),
        ],
        cwd=ctx.workspace_dir,
        timeout_sec=FFPROBE_TIMEOUT_SEC,
    )
    if res["returncode"] != 0:
        raise RuntimeError(f"ffprobe failed: {res['stderr'][:500]}")
    try:
        return {"metadata": json.loads(res["stdout"])}
    except json.JSONDecodeError:
        return {"raw": res["stdout"]}


async def _ffmpeg(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg is not installed on this host.")
    preset = str(args.get("preset", "")).strip()
    in_path = _ws_path(ctx, str(args.get("input_path", "")), must_exist=True)
    out_rel = str(args.get("output_path", "")).strip()

    if preset == "silence_detect":
        res = await _run_proc(
            [
                "ffmpeg",
                "-i",
                str(in_path),
                "-af",
                "silencedetect=noise=-30dB:d=0.4",
                "-f",
                "null",
                "-",
            ],
            cwd=ctx.workspace_dir,
            timeout_sec=FFMPEG_TIMEOUT_SEC,
        )
        return {"preset": preset, "returncode": res["returncode"], "log": res["stderr"]}

    out_path = _ws_path(ctx, out_rel, must_exist=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if preset == "extract_audio_16k":
        cmd = [
            "ffmpeg", "-y", "-i", str(in_path),
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(out_path),
        ]
    elif preset == "normalize_audio":
        cmd = [
            "ffmpeg", "-y", "-i", str(in_path),
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", str(out_path),
        ]
    elif preset == "pad_audio":
        duration = str(max(1.0, float(args.get("end_sec", 28))))
        cmd = [
            "ffmpeg", "-y", "-i", str(in_path),
            "-af", f"loudnorm=I=-16:TP=-1.5:LRA=11,apad=whole_dur={duration}",
            "-t", duration, str(out_path),
        ]
    elif preset == "create_video":
        aspect = str(args.get("aspect", "16:9")).strip()
        size = "720x1280" if aspect == "9:16" else "1280x720"
        end_sec_val = args.get("end_sec")
        if end_sec_val is not None:
            dur = str(max(1.0, float(end_sec_val)))
            audio_filter = f"loudnorm=I=-16:TP=-1.5:LRA=11,apad=whole_dur={dur}"
            dur_args = ["-t", dur]
        else:
            audio_filter = "loudnorm=I=-16:TP=-1.5:LRA=11"
            dur_args = ["-shortest"]
        cmd = [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c=#0b1020:s={size}:r=24",
            "-f", "lavfi", "-i", f"testsrc2=s={size}:r=24",
            "-i", str(in_path),
            "-filter_complex",
            "[0:v][1:v]blend=all_mode=screen:all_opacity=0.2,format=yuv420p[v];"
            f"[2:a]{audio_filter}[a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            *dur_args,
            str(out_path),
        ]
    elif preset == "trim":
        start = str(float(args.get("start_sec", 0)))
        end = str(float(args.get("end_sec", 10)))
        cmd = [
            "ffmpeg", "-y", "-ss", start, "-to", end, "-i", str(in_path),
            "-c:v", "libx264", "-c:a", "aac", str(out_path),
        ]
    elif preset == "scale_9x16":
        cmd = [
            "ffmpeg", "-y", "-i", str(in_path),
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
            "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path),
        ]
    elif preset == "scale_16x9":
        cmd = [
            "ffmpeg", "-y", "-i", str(in_path),
            "-vf",
            "scale=1920:1080:force_original_aspect_ratio=decrease,"
            "pad=1920:1080:(ow-iw)/2:(oh-ih)/2",
            "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path),
        ]
    elif preset == "mux_audio":
        audio_path = _ws_path(ctx, str(args.get("audio_path", "")), must_exist=True)
        cmd = [
            "ffmpeg", "-y", "-i", str(in_path), "-i", str(audio_path),
            "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-shortest", str(out_path),
        ]
    else:
        raise ValueError(
            "preset must be one of: extract_audio_16k, normalize_audio, pad_audio, "
            "create_video, trim, scale_9x16, scale_16x9, mux_audio, silence_detect."
        )

    res = await _run_proc(cmd, cwd=ctx.workspace_dir, timeout_sec=FFMPEG_TIMEOUT_SEC)
    if res["returncode"] != 0:
        raise RuntimeError(f"ffmpeg ({preset}) failed: {res['stderr'][:500]}")
    rel_out = str(out_path.relative_to(ctx.workspace_dir.resolve()))
    result: dict[str, Any] = {
        "preset": preset,
        "output_path": rel_out,
        "bytes": out_path.stat().st_size if out_path.exists() else 0,
    }
    if preset == "create_video":
        from urllib.parse import quote

        dl = f"/api/v1/agents/{ctx.agent_id}/files/content?path={quote(rel_out)}"
        src = f"{dl}&inline=1"
        payload = json.dumps({"src": src, "downloadUrl": dl, "title": out_path.name})
        result["preview_url"] = src
        result["download_url"] = dl
        result["video_block"] = f"```video\n{payload}\n```"
    return result


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


def _is_hindi(text: str) -> bool:
    return bool(_DEVANAGARI_RE.search(text))


async def _make_reel(args: dict[str, Any], ctx: ToolExecutionContext) -> dict[str, Any]:
    """One-call harness: auto-select best TTS (edge_tts -> gtts -> espeak) and render MP4."""
    text = str(args.get("text", "")).strip()
    if not text:
        raise ValueError("text must not be empty.")
    if len(text) > MAX_TTS_CHARS:
        raise ValueError(f"text exceeds maximum allowed length ({MAX_TTS_CHARS} chars).")

    out_rel = str(args.get("output_path", "reel.mp4")).strip() or "reel.mp4"
    aspect = str(args.get("aspect", "16:9")).strip()
    duration_sec = float(args.get("duration_sec", 28.0))
    preferred_engine = str(args.get("engine", "auto")).strip().lower() or "auto"
    requested_voice = str(args.get("voice", "")).strip()
    rate = str(args.get("rate", "normal")).strip() or "normal"
    hindi = _is_hindi(text)

    def _pick(eng: str, default_voice: str) -> str:
        if preferred_engine == eng and requested_voice:
            return requested_voice
        return default_voice

    edge_default = "hi-IN-SwaraNeural" if hindi else "en-US-AriaNeural"
    candidates: list[tuple[str, str, str]] = [
        ("edge_tts", _pick("edge_tts", edge_default), ".mp3"),
        ("gtts", _pick("gtts", "hi" if hindi else "en"), ".mp3"),
        ("espeak", _pick("espeak", "hi" if hindi else "en"), ".wav"),
    ]
    if preferred_engine in {"edge_tts", "gtts", "espeak"}:
        candidates = [c for c in candidates if c[0] == preferred_engine] + [
            c for c in candidates if c[0] != preferred_engine
        ]

    stem = Path(out_rel).stem or "reel"
    errors: list[str] = []
    engine_used = ""
    voice_used = ""
    audio_rel = ""

    for eng, v, ext in candidates:
        candidate_audio = f"{stem}_vo{ext}"
        try:
            await _tts_generate(
                {
                    "engine": eng,
                    "voice": v,
                    "rate": rate,
                    "text": text,
                    "output_path": candidate_audio,
                },
                ctx,
            )
            engine_used, voice_used, audio_rel = eng, v, candidate_audio
            break
        except Exception as exc:
            errors.append(f"{eng}: {str(exc)[:140]}")

    if not engine_used:
        raise RuntimeError("All TTS engines failed: " + " | ".join(errors))

    vid = await _ffmpeg(
        {
            "preset": "create_video",
            "input_path": audio_rel,
            "output_path": out_rel,
            "end_sec": duration_sec,
            "aspect": aspect,
        },
        ctx,
    )
    return {
        "engine_used": engine_used,
        "voice_used": voice_used,
        "audio_path": audio_rel,
        "fallback_notes": errors or None,
        "output_path": vid["output_path"],
        "bytes": vid["bytes"],
        "duration_sec": duration_sec,
        "aspect": aspect,
        "preview_url": vid["preview_url"],
        "download_url": vid["download_url"],
        "video_block": vid["video_block"],
    }


def get_media_tools() -> list[tuple[ToolDefinition, ToolHandler]]:
    return [
        (
            ToolDefinition(
                name="media.tts_options",
                description="List available TTS engines, sample voices, and ffmpeg status.",
                source_type=ToolSourceType.BUILTIN,
                permission_scope="media.tts_options",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=10,
                input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            ),
            _tts_options,
        ),
        (
            ToolDefinition(
                name="media.tts_generate",
                description=(
                    "Generate voiceover audio inside the agent workspace using "
                    "edge_tts, gtts, or espeak."
                ),
                source_type=ToolSourceType.BUILTIN,
                permission_scope="media.tts_generate",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=45,
                input_schema={
                    "type": "object",
                    "properties": {
                        "engine": {"type": "string", "enum": ["edge_tts", "gtts", "espeak"]},
                        "text": {"type": "string", "minLength": 1, "maxLength": MAX_TTS_CHARS},
                        "output_path": {"type": "string", "minLength": 1, "maxLength": 240},
                        "voice": {"type": "string", "maxLength": 80},
                        "rate": {
                            "type": "string",
                            "maxLength": 16,
                            "description": "e.g. '+0%', '+10%', '-15%', 'normal', 'slow', 'fast'",
                        },
                    },
                    "required": ["engine", "text", "output_path"],
                    "additionalProperties": False,
                },
            ),
            _tts_generate,
        ),
        (
            ToolDefinition(
                name="media.ffprobe",
                description="Inspect duration, streams, and metadata of a workspace media file.",
                source_type=ToolSourceType.BUILTIN,
                permission_scope="media.ffprobe",
                risk_level=ToolRiskLevel.LOW,
                timeout_sec=FFPROBE_TIMEOUT_SEC + 5,
                input_schema={
                    "type": "object",
                    "properties": {"path": {"type": "string", "minLength": 1, "maxLength": 240}},
                    "required": ["path"],
                    "additionalProperties": False,
                },
            ),
            _ffprobe,
        ),
        (
            ToolDefinition(
                name="media.ffmpeg",
                description=(
                    "Run a safe allowlisted ffmpeg preset inside the agent workspace "
                    "(extract_audio_16k, normalize_audio, pad_audio, create_video, trim, "
                    "scale_9x16, scale_16x9, mux_audio, silence_detect)."
                ),
                source_type=ToolSourceType.BUILTIN,
                permission_scope="media.ffmpeg",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=FFMPEG_TIMEOUT_SEC + 5,
                input_schema={
                    "type": "object",
                    "properties": {
                        "preset": {
                            "type": "string",
                            "enum": [
                                "extract_audio_16k",
                                "normalize_audio",
                                "pad_audio",
                                "create_video",
                                "trim",
                                "scale_9x16",
                                "scale_16x9",
                                "mux_audio",
                                "silence_detect",
                            ],
                        },
                        "input_path": {"type": "string", "minLength": 1, "maxLength": 240},
                        "output_path": {"type": "string", "maxLength": 240},
                        "audio_path": {"type": "string", "maxLength": 240},
                        "aspect": {"type": "string", "enum": ["16:9", "9:16"]},
                        "start_sec": {"type": "number", "minimum": 0},
                        "end_sec": {"type": "number", "minimum": 0},
                    },
                    "required": ["preset", "input_path"],
                    "additionalProperties": False,
                },
            ),
            _ffmpeg,
        ),
        (
            ToolDefinition(
                name="media.make_reel",
                description=(
                    "End-to-end auto-fallback harness: picks the best available TTS engine "
                    "(edge_tts -> gtts -> espeak, auto-detects Hindi/English voice), normalizes "
                    "audio, renders H.264/AAC MP4 (16:9 or 9:16), and returns video_block."
                ),
                source_type=ToolSourceType.BUILTIN,
                permission_scope="media.make_reel",
                risk_level=ToolRiskLevel.MEDIUM,
                timeout_sec=90,
                input_schema={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "minLength": 1, "maxLength": MAX_TTS_CHARS},
                        "output_path": {"type": "string", "maxLength": 240},
                        "duration_sec": {"type": "number", "minimum": 1, "maximum": 180},
                        "aspect": {"type": "string", "enum": ["16:9", "9:16"]},
                        "engine": {
                            "type": "string",
                            "enum": ["auto", "edge_tts", "gtts", "espeak"],
                        },
                        "voice": {"type": "string", "maxLength": 80},
                        "rate": {"type": "string", "maxLength": 16},
                    },
                    "required": ["text"],
                    "additionalProperties": False,
                },
            ),
            _make_reel,
        ),
    ]


__all__ = ["get_media_tools"]
