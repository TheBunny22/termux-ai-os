import { useState, type FormEvent } from "react";
import type { BackendConversation } from "../../api/modules/controlPlane";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { FormField } from "../../components/ui/FormField";
import { EditIcon, PlusIcon, TrashIcon } from "../../components/ui/Icons";
import { Modal } from "../../components/ui/Modal";

interface ChatSwitcherProps {
  chats: BackendConversation[];
  selectedChatId: string | null;
  onSelect: (chatId: string) => void;
  onNewChat: () => void;
  creating: boolean;
  /** Both resolve to false when the change failed, which keeps the dialog open. */
  onRename: (chatId: string, title: string) => Promise<boolean>;
  onDelete: (chatId: string) => Promise<boolean>;
}

export function ChatSwitcher({
  chats,
  selectedChatId,
  onSelect,
  onNewChat,
  creating,
  onRename,
  onDelete,
}: ChatSwitcherProps) {
  const [dialog, setDialog] = useState<"rename" | "delete" | null>(null);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const selected = chats.find((chat) => chat.id === selectedChatId);
  const name = selected?.title || "New chat";

  const closeWhenDone = async (change: Promise<boolean>) => {
    setBusy(true);
    if (await change) setDialog(null);
    setBusy(false);
  };
  const handleRename = (event: FormEvent) => {
    event.preventDefault();
    if (selected && title.trim()) void closeWhenDone(onRename(selected.id, title.trim()));
  };

  return (
    <div className="chat-subbar chat-switcher">
      <select
        className="input"
        aria-label="Chat"
        value={selectedChatId ?? ""}
        disabled={chats.length === 0}
        onChange={(e) => onSelect(e.target.value)}
      >
        {selected ? null : (
          <option value="">{chats.length === 0 ? "No chats yet" : "New chat"}</option>
        )}
        {chats.map((chat) => (
          <option key={chat.id} value={chat.id}>
            {chat.title || "New chat"}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="icon-btn"
        aria-label="Rename chat"
        disabled={!selected}
        onClick={() => {
          setTitle(selected?.title ?? "");
          setDialog("rename");
        }}
      >
        <EditIcon />
      </button>
      <button
        type="button"
        className="icon-btn"
        aria-label="Delete chat"
        disabled={!selected}
        onClick={() => setDialog("delete")}
      >
        <TrashIcon />
      </button>
      <button
        type="button"
        className="btn btn-secondary"
        aria-label="New chat"
        onClick={onNewChat}
        disabled={creating}
        aria-busy={creating}
      >
        <PlusIcon width="14" height="14" />
        <span>New chat</span>
      </button>

      <Modal open={dialog === "rename"} title="Rename chat" onClose={() => setDialog(null)}>
        <form className="form-stack" onSubmit={handleRename}>
          <FormField id="chat-title" label="Chat name">
            <input
              id="chat-title"
              className="input"
              value={title}
              maxLength={80}
              autoFocus
              onChange={(e) => setTitle(e.target.value)}
            />
          </FormField>
          <button type="submit" className="btn btn-primary" disabled={busy || !title.trim()}>
            {busy ? "Saving…" : "Save name"}
          </button>
        </form>
      </Modal>
      <ConfirmDialog
        open={dialog === "delete"}
        title={`Delete "${name}"?`}
        description="Permanently deletes this chat's messages and run history. Memories the agent saved from it stay."
        confirmLabel="Delete chat"
        destructive
        busy={busy}
        onCancel={() => setDialog(null)}
        onConfirm={() => {
          if (selected) void closeWhenDone(onDelete(selected.id));
        }}
      />
    </div>
  );
}
