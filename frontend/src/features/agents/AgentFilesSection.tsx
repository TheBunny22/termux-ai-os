import { useCallback, useRef, useState, type ChangeEvent } from "react";
import { agentSetupApi, type AgentFile } from "../../api/modules/agentSetup";
import { ErrorState } from "../../components/states/ErrorState";
import { LoadingState } from "../../components/states/LoadingState";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { PlusIcon, TrashIcon } from "../../components/ui/Icons";
import { useToast } from "../../components/ui/ToastProvider";
import { useAsyncResource } from "../../hooks/useAsyncResource";
import { formatBytes, formatRelativeTime } from "../../utils/format";

const MAX_BYTES = 1024 * 1024;

export function AgentFilesSection({ agentId }: { agentId: string }) {
  const loader = useCallback(() => agentSetupApi.listFiles(agentId), [agentId]);
  const isEmpty = useCallback((files: AgentFile[]) => files.length === 0, []);
  const { state, reload } = useAsyncResource(loader, isEmpty);
  const { notify } = useToast();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [busy, setBusy] = useState(false);
  const [replaceFile, setReplaceFile] = useState<File | null>(null);
  const [deletePath, setDeletePath] = useState<string | null>(null);

  const upload = async (file: File) => {
    setBusy(true);
    try {
      await agentSetupApi.uploadFile(agentId, file.name, file);
      notify(`Uploaded ${file.name}.`);
      reload();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Upload failed.", "error");
    } finally {
      setBusy(false);
      setReplaceFile(null);
    }
  };

  const handlePick = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > MAX_BYTES) {
      notify(`${file.name} is larger than 1 MB.`, "error");
      return;
    }
    if (state.status === "success" && state.data.some((f) => f.path === file.name)) {
      setReplaceFile(file);
      return;
    }
    void upload(file);
  };

  const handleDelete = async () => {
    if (!deletePath) return;
    setBusy(true);
    try {
      await agentSetupApi.deleteFile(agentId, deletePath);
      notify(`Deleted ${deletePath}.`);
      reload();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    } finally {
      setBusy(false);
      setDeletePath(null);
    }
  };

  return (
    <section className="section-block" aria-label="Files">
      <div className="section-header">
        <h2>Files</h2>
        <button
          type="button"
          className="btn btn-secondary btn-compact"
          disabled={busy}
          onClick={() => inputRef.current?.click()}
        >
          <PlusIcon />
          <span>{busy ? "Working…" : "Upload File"}</span>
        </button>
        <input ref={inputRef} type="file" hidden aria-label="File to upload" onChange={handlePick} />
      </div>
      <div className="grouped-card">
        {state.status === "loading" ? <LoadingState label="Loading files…" /> : null}
        {state.status === "error" ? <ErrorState message={state.message} onRetry={reload} /> : null}
        {state.status === "empty" ? (
          <div className="state-card">
            <h3>No files yet</h3>
            <p>
              Upload up to 1 MB per file. The agent can read them when it has the workspace tools, and
              files it writes appear here.
            </p>
          </div>
        ) : null}
        {state.status === "success" ? (
          <ul className="grouped-list">
            {state.data.map((file) => (
              <li key={file.path} className="grouped-row grouped-row-inline">
                <div className="row-main" style={{ minWidth: 0 }}>
                  <span className="row-title mono" style={{ overflowWrap: "anywhere" }}>
                    {file.path}
                  </span>
                  <span className="row-sub">
                    {formatBytes(file.size_bytes)} · {formatRelativeTime(file.modified_at)}
                  </span>
                </div>
                <div className="action-group">
                  <a
                    className="btn btn-secondary btn-compact"
                    href={agentSetupApi.downloadUrl(agentId, file.path)}
                    download
                    aria-label={`Download ${file.path}`}
                  >
                    Download
                  </a>
                  <button
                    type="button"
                    className="icon-btn"
                    disabled={busy}
                    aria-label={`Delete ${file.path}`}
                    onClick={() => setDeletePath(file.path)}
                  >
                    <TrashIcon />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      <ConfirmDialog
        open={Boolean(replaceFile)}
        title={`Replace ${replaceFile?.name ?? "file"}?`}
        description="This agent already has a file with that name. The old content is lost."
        confirmLabel="Replace"
        destructive
        busy={busy}
        onCancel={() => setReplaceFile(null)}
        onConfirm={() => replaceFile && void upload(replaceFile)}
      />
      <ConfirmDialog
        open={Boolean(deletePath)}
        title={`Delete ${deletePath ?? "file"}?`}
        description="The file is removed from the agent's workspace. This cannot be undone."
        confirmLabel="Delete File"
        destructive
        busy={busy}
        onCancel={() => setDeletePath(null)}
        onConfirm={() => void handleDelete()}
      />
    </section>
  );
}
