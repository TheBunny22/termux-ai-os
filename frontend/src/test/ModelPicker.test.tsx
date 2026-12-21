import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ModelPicker } from "../components/ui/ModelPicker";
import type { BackendModelInfo } from "../api/modules/controlPlane";

const MODELS: BackendModelInfo[] = [
  { id: "gemini-2.5-flash-preview-tts", name: "Gemini 2.5 Flash TTS", provider_type: "gemini", context_window: null },
  { id: "gemini-2.5-pro", name: "Gemini 2.5 Pro", provider_type: "gemini", context_window: null },
  { id: "gemini-2.5-flash", name: "Gemini 2.5 Flash", provider_type: "gemini", context_window: null },
];

describe("ModelPicker combobox", () => {
  it("opens all models even when a model is already selected", () => {
    const onChange = vi.fn();
    render(
      <ModelPicker
        id="agent-model"
        value="gemini-2.5-flash-preview-tts"
        onChange={onChange}
        models={MODELS}
        loading={false}
        error={null}
        providerSelected
        onRefresh={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("combobox"));
    const options = screen.getAllByRole("option");
    expect(options).toHaveLength(3);

    fireEvent.mouseDown(screen.getByRole("option", { name: /gemini-2\.5-pro/i }));
    expect(onChange).toHaveBeenCalledWith("gemini-2.5-pro");
  });

  it("filters live while typing and shows error retry state", () => {
    const onRefresh = vi.fn();
    const { rerender } = render(
      <ModelPicker
        id="agent-model"
        value="gemini-2.5-flash"
        onChange={vi.fn()}
        models={MODELS}
        loading={false}
        error={null}
        providerSelected
        onRefresh={onRefresh}
      />,
    );

    const input = screen.getByRole("combobox");
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "pro" } });
    expect(screen.getAllByRole("option")).toHaveLength(1);
    expect(screen.getByRole("option", { name: /gemini-2\.5-pro/i })).toBeInTheDocument();

    rerender(
      <ModelPicker
        id="agent-model"
        value=""
        onChange={vi.fn()}
        models={[]}
        loading={false}
        error="Provider unreachable"
        providerSelected
        onRefresh={onRefresh}
      />,
    );
    expect(screen.getByText("Provider unreachable")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });
});
