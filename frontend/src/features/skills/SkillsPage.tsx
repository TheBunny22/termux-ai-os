import { useCallback, useState } from "react";
import { skillsApi, type Skill, type SkillDetail } from "../../api/modules/skills";
import { EmptyState } from "../../components/states/EmptyState";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { RefreshIcon, ShieldIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";
import { StatusBadge } from "../../components/ui/StatusBadge";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";

const isEmpty = (list: Skill[]) => list.length === 0;

function errorText(error: unknown, fallback: string): string {
  return error instanceof Error ? error.message : fallback;
}

export function SkillsPage() {
  const { state, reload, setData } = useAsyncResource(skillsApi.list, isEmpty);
  const { notify } = useToast();
  const [busyId, setBusyId] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [review, setReview] = useState<SkillDetail | null>(null);
  const closeReview = useCallback(() => setReview(null), []);

  const replaceSkill = (updated: Skill) =>
    setData((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));

  const handleScan = async () => {
    setScanning(true);
    try {
      const next = await skillsApi.discover();
      setData(next);
      notify(`Skill scan complete (${next.length} found).`);
    } catch (error) {
      notify(errorText(error, "Scan failed."), "error");
    } finally {
      setScanning(false);
    }
  };

  const withBusy = async (id: string, action: () => Promise<void>) => {
    setBusyId(id);
    try {
      await action();
    } catch (error) {
      notify(errorText(error, "Action failed."), "error");
    } finally {
      setBusyId(null);
    }
  };

  const handleReview = (skill: Skill) =>
    withBusy(skill.id, async () => setReview(await skillsApi.get(skill.id)));

  const handleApprove = (skill: SkillDetail) =>
    withBusy(skill.id, async () => {
      replaceSkill(await skillsApi.enable(skill.id, skill.content_hash));
      setReview(null);
      notify(`${skill.id}: approved.`);
    });

  const handleDisable = (skill: Skill) =>
    withBusy(skill.id, async () => {
      replaceSkill(await skillsApi.disable(skill.id));
      notify(`${skill.id}: disabled.`);
    });

  return (
    <div className="page-stack">
      <div className="trust-notice" role="note">
        <ShieldIcon />
        <span>
          Skills are instructions your agents will follow. Read a skill before approving it. If its
          files change later, it is disabled until you review it again.
        </span>
      </div>

      <div className="toolbar-row">
        <p className="text-muted-sm">Assign approved skills to an agent on its details page.</p>
        <button
          type="button"
          className="btn btn-primary"
          disabled={scanning}
          onClick={handleScan}
        >
          <RefreshIcon />
          <span>{scanning ? "Scanning…" : "Scan for Skills"}</span>
        </button>
      </div>

      {state.status === "loading" ? (
        <div className="grouped-card">
          <LoadingState label="Loading skills…" />
        </div>
      ) : null}

      {state.status === "error" ? (
        <div className="grouped-card">
          <ErrorState message={state.message} onRetry={reload} />
        </div>
      ) : null}

      {state.status === "empty" ? (
        <div className="grouped-card">
          <EmptyState
            title="No skills found"
            description="Add a folder containing SKILL.md under TERMUX_AI_OS_DATA_DIR/skills/, then scan."
            actionLabel="Scan for Skills"
            onAction={handleScan}
          />
        </div>
      ) : null}

      {state.status === "success" ? (
        <div className="grouped-card">
          <ul className="grouped-list">
            {state.data.map((skill) => (
              <li key={skill.id} className="agent-row">
                <div className="agent-row-info">
                  <div className="agent-row-title-line">
                    <span className="row-title">{skill.id}</span>
                    <StatusBadge
                      label={skill.last_error ? "error" : skill.enabled ? "approved" : "not approved"}
                      tone={skill.last_error ? "error" : skill.enabled ? "ok" : "muted"}
                    />
                  </div>
                  <p className="agent-row-desc">{skill.description}</p>
                  <div className="agent-row-meta">
                    <span>{skill.source === "bundled" ? "Included with app" : "Added by you"}</span>
                    <span>·</span>
                    <span className="mono">{skill.content_hash.slice(0, 16)}…</span>
                  </div>
                  {skill.last_error ? (
                    <p className="field-error" role="alert">
                      {skill.last_error}
                    </p>
                  ) : null}
                </div>
                <div className="action-group">
                  <button
                    type="button"
                    className="btn btn-secondary btn-compact"
                    disabled={busyId === skill.id}
                    aria-label={`Review ${skill.id}`}
                    onClick={() => handleReview(skill)}
                  >
                    Review
                  </button>
                  {skill.enabled ? (
                    <button
                      type="button"
                      className="btn btn-secondary btn-compact"
                      disabled={busyId === skill.id}
                      aria-label={`Disable ${skill.id}`}
                      onClick={() => handleDisable(skill)}
                    >
                      Disable
                    </button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <Modal
        open={review !== null}
        title={review?.id ?? ""}
        description={review ? `${review.files.length} file(s) in this skill` : undefined}
        onClose={closeReview}
        footer={
          review && !review.enabled ? (
            <button
              type="button"
              className="btn btn-primary"
              disabled={busyId === review.id}
              onClick={() => handleApprove(review)}
            >
              Approve &amp; Enable
            </button>
          ) : null
        }
      >
        {review ? (
          <>
            <p className="text-muted-sm mono">{review.files.join(", ")}</p>
            <pre className="skill-instructions">{review.instructions}</pre>
          </>
        ) : null}
      </Modal>
    </div>
  );
}
