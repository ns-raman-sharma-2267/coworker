import { Button, Text } from "@fluentui/react-components";
import { AddRegular } from "@fluentui/react-icons";
import type { Chat } from "../../api/types";

interface ChatListProps {
  chats: Chat[];
  selectedChatId: string | null;
  onSelect: (chatId: string) => void;
  onCreate: () => void;
}

export function ChatList({ chats, selectedChatId, onSelect, onCreate }: ChatListProps) {
  return (
    <aside className="flex min-h-0 w-[232px] shrink-0 flex-col gap-0.5 overflow-y-auto border-r border-line bg-surface-2 px-2.5 py-3.5 max-[1100px]:w-[200px] max-[860px]:w-[170px] max-[860px]:px-1.5">
      <div className="flex min-h-9 items-center justify-between px-1.5 pb-2.5">
        <Text weight="semibold">Chats</Text>
        <Button
          size="small"
          appearance="subtle"
          icon={<AddRegular />}
          aria-label="New conversation"
          onClick={onCreate}
        />
      </div>
      {chats.map((chat) => (
        <button
          type="button"
          key={chat.id}
          className={`flex w-full cursor-pointer flex-col gap-1 rounded-[11px] border-0 p-2.5 text-left text-ink transition-colors hover:bg-hover ${selectedChatId === chat.id ? "bg-accent-soft" : "bg-transparent"}`}
          onClick={() => onSelect(chat.id)}
        >
          <Text size={200} weight={selectedChatId === chat.id ? "semibold" : "regular"}>{chat.title}</Text>
          <Text size={100} className="text-muted!">{new Date(chat.updated_at).toLocaleDateString()}</Text>
        </button>
      ))}
      {chats.length === 0 && (
        <Text className="px-2 py-2.5 text-muted!" size={200}>No conversations yet.</Text>
      )}
    </aside>
  );
}
