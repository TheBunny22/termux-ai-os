import { useState, type FormEvent } from "react";
import { LoadingState } from "../../components/states/LoadingState";
import { FormField } from "../../components/ui/FormField";
import { MoonIcon, ShieldIcon, SunIcon } from "../../components/ui/Icons";
import { useTheme } from "../../hooks/useTheme";
import { useAuth } from "./AuthContext";

export function AuthGatePage() {
  const { status, error: contextError, setup, login } = useAuth();
  const { theme, toggleTheme } = useTheme();

  const [bootstrapToken, setBootstrapToken] = useState("");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  if (status === "loading") {
    return (
      <div className="auth-page">
        <div className="auth-card grouped-card">
          <LoadingState label="Checking Termux AI OS session…" />
        </div>
      </div>
    );
  }

  const isSetup = status === "setup";

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    if (isSetup && bootstrapToken.trim().length < 8) {
      setError("Enter the one-time bootstrap token printed by the backend.");
      return;
    }
    if (username.trim().length < 3) {
      setError("Username must be at least 3 characters.");
      return;
    }
    if (password.length < (isSetup ? 10 : 1)) {
      setError(isSetup ? "Password must be at least 10 characters." : "Enter your password.");
      return;
    }

    setSubmitting(true);
    try {
      if (isSetup) {
        await setup(bootstrapToken.trim(), username.trim(), password);
      } else {
        await login(username.trim(), password);
      }
      setPassword("");
      setBootstrapToken("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-theme-bar">
        <button
          type="button"
          className="theme-toggle"
          onClick={toggleTheme}
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
        >
          {theme === "dark" ? <SunIcon /> : <MoonIcon />}
          <span className="theme-toggle-label">{theme === "dark" ? "Light" : "Dark"}</span>
        </button>
      </div>

      <form className="auth-card grouped-card form-card" onSubmit={handleSubmit} noValidate>
        <div className="auth-brand">
          <div className="brand-mark" aria-hidden="true">
            T
          </div>
          <div>
            <h1 className="auth-title">
              {isSetup ? "Initial Control-Plane Setup" : "Sign In to Termux AI OS"}
            </h1>
            <p className="topbar-subtitle">
              {isSetup
                ? "Create the local administrator account using your bootstrap token."
                : "Sessions use HttpOnly cookies with CSRF protection."}
            </p>
          </div>
        </div>

        {error || contextError ? (
          <div className="state-card state-error" role="alert">
            <p>{error || contextError}</p>
          </div>
        ) : null}

        {isSetup ? (
          <FormField
            id="auth-bootstrap"
            label="One-Time Bootstrap Token"
            hint="Printed once on FastAPI startup when zero users exist."
          >
            <input
              id="auth-bootstrap"
              type="password"
              autoComplete="off"
              className="input mono"
              value={bootstrapToken}
              onChange={(e) => setBootstrapToken(e.target.value)}
            />
          </FormField>
        ) : null}

        <FormField id="auth-username" label="Username">
          <input
            id="auth-username"
            type="text"
            autoComplete="username"
            className="input"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </FormField>

        <FormField
          id="auth-password"
          label="Password"
          hint={isSetup ? "Minimum 10 characters." : undefined}
        >
          <input
            id="auth-password"
            type="password"
            autoComplete={isSetup ? "new-password" : "current-password"}
            className="input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </FormField>

        <button type="submit" className="btn btn-primary" disabled={submitting}>
          <ShieldIcon />
          <span>{submitting ? "Authenticating…" : isSetup ? "Create Admin & Sign In" : "Sign In"}</span>
        </button>
      </form>
    </div>
  );
}
