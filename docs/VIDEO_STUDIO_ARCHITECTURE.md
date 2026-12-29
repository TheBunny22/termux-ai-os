# Termux AI OS — Multi-Agent Video Production Studio Architecture

> **Reference video note:** No Reference A or Reference B video files were attached to the task request. Visual quality targets below reflect the explicitly specified benchmark characteristics (1080×1920, 9:16, 24 FPS, H.264/AAC, atmospheric gradients, controlled typography, clean transitions, and independent QA ≥ 85/100).

## 1. Studio Team (10 Specialized Agents)

All agents live as reusable blueprints under `integrations/video-creator/blueprints/vs-*.json` and run on Termux AI OS's existing `AgentService`, `AgentCoreService`, `SkillService`, `ToolRegistry`, and bounded `agent_delegate` orchestration.

| # | Agent Slug | Role | Output Artifact | Primary Capability Profile |
|---|---|---|---|---|
| 1 | `vs-orchestrator` | Production Orchestrator | Final production report & QA gate | Planning, tool calling, structured JSON |
| 2 | `vs-creative-director` | Creative Director | `creative_brief.json` | Reasoning, multimodal, creative |
| 3 | `vs-content-research` | Research & Content Agent | `content_plan.json` | Web research, long context, writing |
| 4 | `vs-storyboard-planner` | Storyboard & Scene Planner | `storyboard.json` | Visual reasoning, structured planning |
| 5 | `vs-visual-designer` | Visual Designer | Design tokens & asset manifest | Design systems, layout, contrast |
| 6 | `vs-asset-agent` | Asset Generation & Licensing | Verified CC0/BY asset list | Direct Openverse API, license check |
| 7 | `vs-motion-designer` | Motion Designer | Easing/transition/timing specs | Motion grammar, kinetic typography |
| 8 | `vs-video-engineer` | Scene & Video Engineer | Rendered MP4 + thumbnail + Remotion/HyperFrames | Coding, `video.render_storyboard` |
| 9 | `vs-audio-designer` | Audio & Sound Designer | Normalized voiceover/music mix | `media.make_reel`, `media.tts_*`, `media.ffmpeg` |
| 10 | `vs-qa-critic` | Independent Video QA & Critic | `visual_qa_report.json` | `video.extract_frames`, critical review |

## 2. Pipeline Flow

1. **Understand & Direct:** `vs-orchestrator` delegates to `vs-creative-director` → `creative_brief.json` (validated via `video.plan_validate`).
2. **Research & Script:** `vs-content-research` → `content_plan.json`.
3. **Storyboard:** `vs-storyboard-planner` → `storyboard.json` (validated via `video.plan_validate`).
4. **Design & Assets (parallel):** `vs-visual-designer` + `vs-asset-agent` (direct Openverse API via `web_fetch`).
5. **Motion System:** `vs-motion-designer` refines easing, camera movement, and `xfade` transition continuity.
6. **Audio:** `vs-audio-designer` builds normalized narration (`edge_tts` → `gtts` → offline `espeak` fallback).
7. **Render:** `vs-video-engineer` runs `video.render_storyboard` (deterministic FFmpeg 9.1 gradient/vignette/drawtext/xfade pipeline — replaces raw `testsrc2`).
8. **Independent QA:** `vs-qa-critic` extracts scene frames + contact sheet via `video.extract_frames`, inspects metrics/composition, and outputs `visual_qa_report.json`. Scores `< 85` are rejected with actionable scene-level corrections.
9. **Export:** Final H.264/AAC `+faststart` MP4, thumbnail PNG, and `video_block` embedded directly in **Control Center Chat** and **3D Office → Videos**.

## 3. Provider & Model Routing (`video.select_model`)

`video.select_model` inspects **live** enabled providers in `provider_configs` (never exposing secrets) and maps roles across three profiles:

- **`fast`** — Lowest latency/cost for quick social drafts.
- **`balanced`** (default) — Strong creative/coding quality with controlled cost.
- **`premium`** — Best reasoning + multimodal QA models and extra revision headroom.

## 4. Target Technical Specs

- Vertical reel default: `1080 × 1920` (`9:16`), `24 FPS`, H.264 (`yuv420p`, `+faststart`), AAC (`192 kbps`, `-16 LUFS`).
- Also supports `16:9` (`1920 × 1080`) and `1:1` (`1080 × 1080`) dynamically.
- Fonts verified on this Termux host: `Inter-Regular.ttf`, `Geist-Regular.ttf`, `DroidSans-Bold.ttf`.

## 5. Limitations & Honest Status

- No local `openai-whisper` binary on Termux (use `media.ffmpeg(preset="extract_audio_16k")` + hosted STT API or desktop `faster-whisper`).
- No Pillow wheel available on Android ARM64 Python 3.14; rendering uses native FFmpeg 9.1 (`libfreetype` `drawtext`, `vignette`, `xfade`, `drawbox`, `blend`) with zero extra native dependencies.
- Vision-based frame inspection requires a multimodal-capable configured provider (e.g. `Gemini`) when called by the QA agent.
