interface Step {
  label: string;
}

interface StepperProps {
  steps: Step[];
  currentStep: number;
  onStepClick?: (step: number) => void;
}

export function Stepper({ steps, currentStep, onStepClick }: StepperProps) {
  const handleClick = (index: number) => {
    if (onStepClick && index + 1 !== currentStep) {
      onStepClick(index + 1);
    }
  };

  return (
    <nav className="wizard-steps" aria-label="Wizard steps">
      {steps.map((step, index) => {
        const isActive = index + 1 === currentStep;
        const isCompleted = index + 1 < currentStep;
        return (
          <button
            key={index}
            type="button"
            className={`wizard-step-pill ${isActive ? "wizard-step-pill-active" : ""} ${isCompleted ? "wizard-step-pill-completed" : ""}`}
            aria-current={isActive ? "step" : undefined}
            disabled={isCompleted ? undefined : undefined}
            onClick={() => handleClick(index)}
          >
            <span className="step-number">{index + 1}</span>{" "}
            <span className="step-label">{step.label}</span>
          </button>
        );
      })}
    </nav>
  );
}
