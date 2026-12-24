import type { BackendConversation } from "../../api/modules/controlPlane";
import { PlusIcon } from "../../components/ui/Icons";

interface ChatSwitcherProps {
  chats: BackendConversation[];
  selectedChatId: string | null;
  onSelect: (chatId: string) => void;
  onNewChat: () => void;
  creating: boolean;
}

export function ChatSwitcher({
  chats,
  selectedChatId,
  onSelect,
  onNewChat,
  creating,
}: ChatSwitcherProps) {
  return (
    <div className="chat-subbar chat-switcher">
      <select
        className="input"
        aria-label="Chat"
        value={selectedChatId ?? ""}
        disabled={chats.length === 0}
        onChange={(e) => onSelect(e.target.value)}
      >
        {chats.length === 0 ? <option value="">No chats yet</option> : null}
        {chats.map((chat) => (
          <option key={chat.id} value={chat.id}>
            {chat.title || "New chat"}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="btn btn-secondary"
        onClick={onNewChat}
        disabled={creating}
        aria-busy={creating}
      >
        <PlusIcon width="14" height="14" />
        <span>New chat</span>
      </button>
    </div>
  );
}
