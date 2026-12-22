import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ChatMessage } from "../features/console/ChatMessage";
import { ConsoleToolbar } from "../features/console/ConsoleToolbar";
import { speakText, stopSpeaking, stripMarkdownForSpeech } from "../features/console/tts";

describe("Console TTS auto-read", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("strips Markdown syntax for natural speech", () => {
    const raw = [
      "## Summary",
      "Check **Termux AI OS** and [docs](https://example.com).",
      "```py\nprint('hi')\n```",
      "| A | B |",
      "See `run_service` at https://foo.test/bar.",
    ].join("\n");
    const cleaned = stripMarkdownForSpeech(raw);
    expect(cleaned).not.toContain("**");
    expect(cleaned).not.toContain("##");
    expect(cleaned).not.toContain("print('hi')");
    expect(cleaned).not.toContain("https://");
    expect(cleaned).toContain("Summary");
    expect(cleaned).toContain("Termux AI OS");
    expect(cleaned).toContain("docs");
    expect(cleaned).toContain("Code block omitted.");
    expect(cleaned).toContain("run_service");
  });

  it("speaks cleaned text and stops via Web Speech API", () => {
    const speak = vi.fn();
    const cancel = vi.fn();
    class FakeUtterance {
      text: string;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(text: string) {
        this.text = text;
      }
    }
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
    Object.defineProperty(window, "speechSynthesis", {
      value: { speak, cancel },
      configurable: true,
    });

    const ok = speakText("**Hello** world");
    expect(ok).toBe(true);
    expect(cancel).toHaveBeenCalledTimes(1);
    expect(speak).toHaveBeenCalledTimes(1);
    expect((speak.mock.calls[0]?.[0] as FakeUtterance).text).toBe("Hello world");

    stopSpeaking();
    expect(cancel).toHaveBeenCalledTimes(2);
  });

  it("renders per-message read/stop button and toolbar auto-read toggle", () => {
    const onToggleSpeak = vi.fn();
    const { rerender } = render(
      <ChatMessage
        message={{
          id: "m1",
          agent_id: "a1",
          run_id: "r1",
          role: "assistant",
          content: "Hello",
          tool_name: null,
          tool_call_id: null,
          metadata: {},
          created_at: "2026-12-21T00:00:00Z",
        }}
        agentName="Researcher"
        isSpeaking={false}
        onToggleSpeak={onToggleSpeak}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Read response aloud" }));
    expect(onToggleSpeak).toHaveBeenCalledTimes(1);

    rerender(
      <ChatMessage
        message={{
          id: "m1",
          agent_id: "a1",
          run_id: "r1",
          role: "assistant",
          content: "Hello",
          tool_name: null,
          tool_call_id: null,
          metadata: {},
          created_at: "2026-12-21T00:00:00Z",
        }}
        agentName="Researcher"
        isSpeaking={true}
        onToggleSpeak={onToggleSpeak}
      />,
    );
    expect(screen.getByRole("button", { name: "Stop reading response" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    const onToggleAutoRead = vi.fn();
    const { rerender: rerenderBar } = render(
      <ConsoleToolbar
        agents={[]}
        selectedAgentId=""
        onSelectAgent={vi.fn()}
        activeRun={null}
        currentStage={null}
        showSearch={false}
        onToggleSearch={vi.fn()}
        showRunsPanel={false}
        onToggleRunsPanel={vi.fn()}
        showDetails={false}
        onToggleDetails={vi.fn()}
        ttsSupported={true}
        autoRead={false}
        onToggleAutoRead={onToggleAutoRead}
        onRefresh={vi.fn()}
        loadingHistory={false}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Enable auto-read responses" }));
    expect(onToggleAutoRead).toHaveBeenCalledTimes(1);

    rerenderBar(
      <ConsoleToolbar
        agents={[]}
        selectedAgentId=""
        onSelectAgent={vi.fn()}
        activeRun={null}
        currentStage={null}
        showSearch={false}
        onToggleSearch={vi.fn()}
        showRunsPanel={false}
        onToggleRunsPanel={vi.fn()}
        showDetails={false}
        onToggleDetails={vi.fn()}
        ttsSupported={false}
        autoRead={false}
        onToggleAutoRead={onToggleAutoRead}
        onRefresh={vi.fn()}
        loadingHistory={false}
      />,
    );
    expect(screen.queryByRole("button", { name: /auto-read/i })).not.toBeInTheDocument();
  });
});
