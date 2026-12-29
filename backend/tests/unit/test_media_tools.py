"""Unit tests for workspace-confined media, TTS, and ffmpeg/ffprobe built-in tools."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.errors import AppError
from app.tools.base import ToolExecutionContext
from app.tools.builtins.media import _normalize_edge_rate, get_media_tools


def _ctx(workspace: Path) -> ToolExecutionContext:
    return ToolExecutionContext(
        agent_id="video-creator-test",
        run_id="run-media-test",
        workspace_dir=workspace,
        timeout_sec=30.0,
        max_output_bytes=16_384,
    )


async def test_media_tools_options_espeak_ffprobe_ffmpeg_and_escape_guard(tmp_path: Path) -> None:
    tools = {d.name: h for d, h in get_media_tools()}
    ctx = _ctx(tmp_path)

    # 1. Options detect installed engines honestly.
    opts = await tools["media.tts_options"]({}, ctx)
    by_engine = {e["engine"]: e for e in opts["engines"]}
    assert set(by_engine) == {"edge_tts", "gtts", "espeak"}
    assert by_engine["edge_tts"]["available"] is True
    assert by_engine["gtts"]["available"] is True
    assert by_engine["espeak"]["available"] is True
    assert opts["ffmpeg_available"] is True
    assert opts["ffprobe_available"] is True

    # 2. Path escape rejected.
    with pytest.raises(AppError):
        await tools["media.tts_generate"](
            {"engine": "espeak", "text": "hello", "output_path": "../escape.wav"},
            ctx,
        )
    with pytest.raises(AppError):
        await tools["media.ffprobe"]({"path": "../escape.wav"}, ctx)

    # 3. Generate real offline WAV via espeak.
    gen = await tools["media.tts_generate"](
        {"engine": "espeak", "text": "Termux AI OS test audio", "output_path": "vo.wav"},
        ctx,
    )
    assert gen["output_path"] == "vo.wav"
    assert gen["bytes"] > 100

    # 4. Inspect with ffprobe.
    probe = await tools["media.ffprobe"]({"path": "vo.wav"}, ctx)
    assert "metadata" in probe
    assert float(probe["metadata"]["format"]["duration"]) > 0.1

    # 5. Extract 16kHz mono WAV and run silence_detect with ffmpeg.
    ext = await tools["media.ffmpeg"](
        {"preset": "extract_audio_16k", "input_path": "vo.wav", "output_path": "vo_16k.wav"},
        ctx,
    )
    assert ext["output_path"] == "vo_16k.wav"
    assert ext["bytes"] > 100

    sil = await tools["media.ffmpeg"](
        {"preset": "silence_detect", "input_path": "vo_16k.wav"},
        ctx,
    )
    assert sil["returncode"] == 0

    # 6. pad_audio hits target duration cleanly.
    padded = await tools["media.ffmpeg"](
        {
            "preset": "pad_audio",
            "input_path": "vo_16k.wav",
            "output_path": "vo_4s.wav",
            "end_sec": 4.0,
        },
        ctx,
    )
    assert padded["bytes"] > 100
    padded_probe = await tools["media.ffprobe"]({"path": "vo_4s.wav"}, ctx)
    assert abs(float(padded_probe["metadata"]["format"]["duration"]) - 4.0) < 0.25

    # 7. create_video renders real playable H.264/AAC MP4 and returns video_block.
    vid = await tools["media.ffmpeg"](
        {
            "preset": "create_video",
            "input_path": "vo_16k.wav",
            "output_path": "reel.mp4",
            "end_sec": 3.0,
            "aspect": "16:9",
        },
        ctx,
    )
    assert vid["output_path"] == "reel.mp4"
    assert vid["bytes"] > 1_000
    assert vid["video_block"].startswith("```video\n")
    assert "inline=1" in vid["preview_url"]

    # 8. make_reel end-to-end auto-select harness (using offline espeak).
    reel = await tools["media.make_reel"](
        {
            "text": "Hello from Termux AI OS auto reel harness.",
            "output_path": "auto_reel.mp4",
            "duration_sec": 3.0,
            "aspect": "9:16",
            "engine": "espeak",
        },
        ctx,
    )
    assert reel["engine_used"] == "espeak"
    assert reel["output_path"] == "auto_reel.mp4"
    assert reel["bytes"] > 1_000
    assert reel["video_block"].startswith("```video\n")


def test_normalize_edge_rate() -> None:
    assert _normalize_edge_rate("") == "+0%"
    assert _normalize_edge_rate("normal") == "+0%"
    assert _normalize_edge_rate("1.0") == "+0%"
    assert _normalize_edge_rate("1.2x") == "+20%"
    assert _normalize_edge_rate("0.85") == "-15%"
    assert _normalize_edge_rate("slow") == "-15%"
    assert _normalize_edge_rate("fast") == "+15%"
    assert _normalize_edge_rate("+10%") == "+10%"
    assert _normalize_edge_rate("-5%") == "-5%"
    assert _normalize_edge_rate("bogus") == "+0%"
