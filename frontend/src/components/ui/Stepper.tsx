interface Step {
  label: string;
}

interface StepperProps {
  steps: Step[];
  currentStep: number;
  onStepClick?: (step: number) => void;
}

export function Stepper({ steps, currentStep, onStepClick }: StepperProps) {
  const safeCurrent = Math.min(Math.max(currentStep, 1), steps.length);
  const currentLabel = steps[safeCurrent - 1]?.label ?? "";
  const pct = steps.length > 0 ? Math.round((safeCurrent / steps.length) * 100) : 0;

  const handleClick = (index: number) => {
    if (onStepClick && index + 1 !== currentStep) {
      onStepClick(index + 1);
    }
  };

  return (
    <div className="wizard-stepper">
      <div className="wizard-step-summary" aria-live="polite">
        <span className="wizard-step-summary-text">
          Step {safeCurrent} of {steps.length}
          {currentLabel ? `: ${currentLabel}` : ""}
        </span>
        <div className="wizard-step-progress" aria-hidden="true">
          <div className="wizard-step-progress-fill" style={{ width: `${pct}%` }} />
        </div>
      </div>
      <nav className="wizard-steps" aria-label="Wizard steps">
        {steps.map((step, index) => {
          const isActive = index + 1 === currentStep;
          const isCompleted = index + 1 < currentStep;
          return (
            <button
              key={step.label}
              type="button"
              className={`wizard-step-pill ${isActive ? "wizard-step-pill-active" : ""} ${isCompleted ? "wizard-step-pill-completed" : ""}`}
              aria-current={isActive ? "step" : undefined}
              onClick={() => handleClick(index)}
            >
              <span className="step-number">{index + 1}</span>{" "}
              <span className="step-label">{step.label}</span>
            </button>
          );
        })}
      </nav>
    </div>
  );
}
