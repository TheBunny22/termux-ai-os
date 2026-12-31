import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Stepper } from "../components/ui/Stepper";

describe("Stepper", () => {
  const steps = [
    { label: "Identity" },
    { label: "Provider" },
    { label: "Tools" },
    { label: "Memory" },
    { label: "Context" },
    { label: "Behavior" },
    { label: "Review" },
  ];

  it("renders all steps with the current step active", () => {
    render(<Stepper steps={steps} currentStep={3} />);

    expect(screen.getByRole("button", { name: /1 Identity/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /7 Review/ })).toBeInTheDocument();

    const active = screen.getByRole("button", { name: /3 Tools/ });
    expect(active).toHaveAttribute("aria-current", "step");
  });

  it("marks earlier steps as completed", () => {
    render(<Stepper steps={steps} currentStep={3} />);

    const step1 = screen.getByRole("button", { name: /1 Identity/ });
    const step2 = screen.getByRole("button", { name: /2 Provider/ });
    expect(step1.className).toContain("wizard-step-pill-completed");
    expect(step2.className).toContain("wizard-step-pill-completed");
  });

  it("calls onStepClick when a step is clicked", () => {
    const onStepClick = vi.fn();
    render(<Stepper steps={steps} currentStep={1} onStepClick={onStepClick} />);

    const step5 = screen.getByRole("button", { name: /5 Context/ });
    fireEvent.click(step5);
    expect(onStepClick).toHaveBeenCalledWith(5);
  });

  it("does not call onStepClick for the current step", () => {
    const onStepClick = vi.fn();
    render(<Stepper steps={steps} currentStep={2} onStepClick={onStepClick} />);

    const step2 = screen.getByRole("button", { name: /2 Provider/ });
    fireEvent.click(step2);
    expect(onStepClick).not.toHaveBeenCalled();
  });

  it("shows a compact progress summary with step count and label", () => {
    render(<Stepper steps={steps} currentStep={4} />);
    expect(screen.getByText("Step 4 of 7: Memory")).toBeInTheDocument();
  });
});
