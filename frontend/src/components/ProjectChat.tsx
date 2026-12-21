import { Button, Text } from "@fluentui/react-components";
import { ArrowLeftRegular, AddRegular } from "@fluentui/react-icons";
import type { FormEvent, ReactNode, RefObject } from "react";
import type { AgentActivity, Chat, Message, Project } from "../api/types";
import { StatusBadge } from "./ProjectStatus";
import { ChatComposer } from "./chat/ChatComposer";
import { ChatList } from "./chat/ChatList";
import { IndexingNotice } from "./chat/IndexingNotice";
import { MessageList } from "./chat/MessageList";
import { ProjectAgents } from "./ProjectAgents";
import { ProjectControls } from "./ProjectControls";

interface ProjectChatProps {
  project: Project;
  chats: Chat[];
  selectedChatId: string | null;
  messages: Message[];
  question: string;
  loadingMessages: boolean;
  sending: boolean;
  agentMode: boolean;
  onAgentModeChange: (value: boolean) => void;
  activity: AgentActivity[];
  liveText: string;
  listRef: RefObject<HTMLDivElement | null>;
  onBack: () => void;
  onIndex: () => void;
  onSelectChat: (chatId: string) => void;
  onCreateChat: () => void;
  onQuestionChange: (value: string) => void;
  onSend: (event: FormEvent<HTMLFormElement>) => void;
  agentPicker?: ReactNode;
  onProjectChanged?: () => void;
}

export function ProjectChat({
  project,
  chats,
  selectedChatId,
  messages,
  question,
  loadingMessages,
  sending,
  agentMode,
  onAgentModeChange,
  activity,
  liveText,
  listRef,
  onBack,
  onIndex,
  onSelectChat,
  onCreateChat,
  onQuestionChange,
  onSend,
  agentPicker,
  onProjectChanged,
}: ProjectChatProps) {
  const agentAllowed = (project.mode ?? "read") !== "read";
  return (
    <section className="flex h-full min-h-0 flex-col">
      <header className="flex min-h-[68px] shrink-0 items-center gap-4 border-b border-line bg-surface px-5 py-2.5 max-[860px]:gap-2 max-[860px]:px-3">
        <Button appearance="subtle" icon={<ArrowLeftRegular />} onClick={onBack}>Projects</Button>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <Text as="h1" size={500} weight="semibold" className="tracking-tight">{project.name}</Text>
          <Text size={200} className="truncate text-muted! max-[860px]:hidden" title={project.path}>{project.path}</Text>
        </div>
        <StatusBadge status={project.indexStatus} />
      </header>
      <ProjectControls project={project} onChanged={onProjectChanged ?? (() => undefined)} />
      <ProjectAgents projectId={project.id} />
      <IndexingNotice project={project} onIndex={onIndex} />
      <div className="flex min-h-0 flex-1">
        <ChatList
          chats={chats}
          selectedChatId={selectedChatId}
          onSelect={onSelectChat}
          onCreate={onCreateChat}
        />
        <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-surface">
          {!selectedChatId ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3.5 p-7 text-center">
              <div className="grid size-[50px] place-items-center rounded-[17px] bg-linear-to-br from-accent to-accent-strong text-[22px] font-bold text-on-accent shadow-pop">C</div>
              <Text as="h2" size={600} weight="semibold">A new chat, focused on {project.name}</Text>
              <Text className="text-muted!">Your conversations stay on this device and are scoped to this project.</Text>
              <Button appearance="primary" icon={<AddRegular />} onClick={onCreateChat}>Start chatting</Button>
            </div>
          ) : (
            <>
              <MessageList
                messages={messages}
                loading={loadingMessages}
                sending={sending}
                projectId={project.id}
                activity={activity}
                liveText={liveText}
                projectName={project.name}
                listRef={listRef}
                onSuggestion={onQuestionChange}
              />
              <ChatComposer
                value={question}
                disabled={false}
                sending={sending}
                agentMode={agentMode}
                onAgentModeChange={onAgentModeChange}
                onChange={onQuestionChange}
                onSubmit={onSend}
                agentPicker={agentPicker}
                agentAllowed={agentAllowed}
              />
            </>
          )}
        </div>
      </div>
    </section>
  );
}
