"""Tests for Video Studio model routing, plan validation, cinematic rendering, and QA frames."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.errors import AppError
from app.tools.base import ToolExecutionContext
from app.tools.builtins.video_studio import get_video_studio_tools


def _ctx(workspace: Path) -> ToolExecutionContext:
    return ToolExecutionContext(
        agent_id="vs-test-agent",
        run_id="run-vs-test",
        workspace_dir=workspace,
        timeout_sec=120.0,
        max_output_bytes=16_384,
    )


async def test_select_model_and_plan_validate(tmp_path: Path) -> None:
    tools = {d.name: h for d, h in get_video_studio_tools()}
    ctx = _ctx(tmp_path)

    # 1. Model routing returns all 10 roles across fast/balanced/premium without secrets.
    for profile in ("fast", "balanced", "premium"):
        res = await tools["video.select_model"]({"profile": profile}, ctx)
        assert res["profile"] == profile
        assert len(res["routing"]) == 10
        assert "vs-qa-critic" in res["routing"]
        assert "vs-video-engineer" in res["routing"]
        assert "key" not in str(res).lower() or "api_key" not in str(res).lower()

    # 2. Vague creative brief rejected; rich brief accepted.
    bad_brief = await tools["video.plan_validate"](
        {"plan_type": "creative_brief", "data": {"concept": "ok"}},
        ctx,
    )
    assert bad_brief["valid"] is False
    assert len(bad_brief["errors"]) >= 4

    good_brief = await tools["video.plan_validate"](
        {
            "plan_type": "creative_brief",
            "data": {
                "concept": "Launch promo for Termux AI OS autonomous studio",
                "audience": "Mobile developers and AI builders",
                "mood": "Cinematic, crisp, confident",
                "visual_direction": "Obsidian-cyan gradients with editorial typography",
                "color_system": "obsidian-cyan",
                "typography": "DroidSans Bold + Inter Regular",
            },
        },
        ctx,
    )
    assert good_brief["valid"] is True

    # 3. QA report < 85 rejected (and requires corrections); >= 85 accepted.
    low_qa = await tools["video.plan_validate"](
        {
            "plan_type": "visual_qa_report",
            "data": {"overall_score": 72, "defects": ["Weak contrast on scene 2"]},
        },
        ctx,
    )
    assert low_qa["valid"] is False

    low_qa_corr = await tools["video.plan_validate"](
        {
            "plan_type": "visual_qa_report",
            "data": {
                "overall_score": 72,
                "defects": ["Weak contrast"],
                "required_corrections": ["Boost headline contrast on scene 2"],
            },
        },
        ctx,
    )
    assert low_qa_corr["valid"] is True
    assert low_qa_corr["qa_accepted"] is False

    pass_qa = await tools["video.plan_validate"](
        {"plan_type": "visual_qa_report", "data": {"overall_score": 91, "defects": []}},
        ctx,
    )
    assert pass_qa["valid"] is True
    assert pass_qa["qa_accepted"] is True


async def test_render_storyboard_and_extract_frames(tmp_path: Path) -> None:
    tools = {d.name: h for d, h in get_video_studio_tools()}
    ctx = _ctx(tmp_path)

    # Path escape blocked
    with pytest.raises(AppError):
        await tools["video.render_storyboard"](
            {
                "scenes": [{"duration_sec": 2.0, "headline": "Hi"}],
                "output_path": "../escape.mp4",
            },
            ctx,
        )

    # Render a real vertical 1080x1920 (9:16) 24 FPS 3-scene promo with xfade transitions
    scenes = [
        {
            "id": "s1",
            "duration_sec": 2.2,
            "kicker": "INTRODUCING",
            "headline": "Studio Motion on Mobile",
            "subline": "Atmospheric gradients, eased type, zero clutter.",
        },
        {
            "id": "s2",
            "duration_sec": 2.2,
            "kicker": "MULTI-AGENT",
            "headline": "10 Specialized AI Roles",
            "subline": "Directed, designed, rendered, and reviewed independently.",
        },
        {
            "id": "s3",
            "duration_sec": 2.2,
            "kicker": "QUALITY GATE",
            "headline": "Ship Only 85+ Work",
            "subline": "Termux AI OS Video Studio.",
        },
    ]
    out = await tools["video.render_storyboard"](
        {
            "scenes": scenes,
            "output_path": "promo_9x16.mp4",
            "aspect": "9:16",
            "palette": "obsidian-cyan",
            "transition": "smoothleft",
        },
        ctx,
    )
    assert out["resolution"] == "1080x1920"
    assert out["fps"] == 24
    assert abs(float(out["duration_sec"]) - 6.6) < 0.25
    assert out["bytes"] > 50_000
    assert out["thumbnail_path"] == "promo_9x16_thumb.png"
    assert (tmp_path / "promo_9x16_thumb.png").is_file()
    assert out["video_block"].startswith("```video\n")

    # Extract representative frames + contact sheet for independent visual QA
    qa = await tools["video.extract_frames"](
        {"input_path": "promo_9x16.mp4", "output_dir": "qa_frames", "count": 6},
        ctx,
    )
    assert qa["frame_count"] == 6
    assert qa["contact_sheet"] == "qa_frames/qa_contact_sheet.png"
    assert (tmp_path / "qa_frames" / "qa_contact_sheet.png").is_file()
