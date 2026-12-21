import { Spinner, Text, Badge } from "@fluentui/react-components";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api } from "../../api/client";
import type { AgentActivity, Message } from "../../api/types";

interface MessageListProps {
  messages: Message[];
  loading: boolean;
  sending: boolean;
  projectId: string;
  activity: AgentActivity[];
  liveText: string;
  projectName: string;
  listRef: React.RefObject<HTMLDivElement | null>;
  onSuggestion: (value: string) => void;
}

const LINK = "cursor-pointer border-0 bg-transparent p-0 text-xs text-accent-strong underline";

function Avatar() {
  return (
    <div
      aria-hidden="true"
      className="grid size-[30px] shrink-0 place-items-center rounded-[10px] bg-linear-to-br from-accent to-accent-strong text-sm font-bold text-on-accent"
    >
      C
    </div>
  );
}

const suggestions = [
  "Summarize this project",
  "How is this project structured?",
  "Where should I start reading?",
];

export function MessageList({
  messages,
  loading,
  sending,
  projectId,
  activity,
  liveText,
  projectName,
  listRef,
  onSuggestion,
}: MessageListProps) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto scroll-smooth px-[clamp(22px,6vw,88px)] py-[26px] max-[860px]:px-3.5 max-[860px]:py-[18px]" aria-live="polite" ref={listRef}>
      {loading && messages.length === 0 && (
        <div className="py-6 text-center"><Spinner label="Loading conversation" /></div>
      )}
      {messages.length === 0 && !loading && (
        <div className="mx-auto flex min-h-full w-full max-w-[680px] flex-col items-center justify-center gap-3 px-4 pt-12 pb-9 text-center">
          <div className="grid size-[50px] place-items-center rounded-[17px] bg-linear-to-br from-accent to-accent-strong text-[22px] font-bold text-on-accent shadow-pop">C</div>
          <Text as="h2" size={700} weight="semibold" className="tracking-tight">What would you like to know?</Text>
          <Text className="text-muted!">Ask about {projectName}. Answers use this project’s indexed files.</Text>
          <div className="mt-4 grid w-full grid-cols-3 gap-3 max-[1100px]:max-w-[440px] max-[1100px]:grid-cols-1">
            {suggestions.map((suggestion) => (
              <button
                type="button"
                className="flex min-h-[76px] cursor-pointer items-start justify-between gap-2 rounded-card border border-line bg-surface-2 p-3.5 text-left text-ink transition hover:-translate-y-px hover:border-accent-line hover:shadow-card"
                key={suggestion}
                onClick={() => onSuggestion(suggestion)}
              >
                <span>{suggestion}</span>
                <span aria-hidden="true" className="shrink-0 text-accent">→</span>
              </button>
            ))}
          </div>
        </div>
      )}
      {messages.map((message) => (
        <article className={`mx-auto mb-[26px] flex w-full max-w-[850px] items-start gap-3 ${message.role === "user" ? "justify-end" : ""}`} key={message.id}>
          {message.role === "assistant" && <Avatar />}
          <div className={`flex min-w-0 max-w-[min(88%,760px)] flex-col gap-1.5 ${message.role === "user" ? "items-end" : ""}`}>
            <Text size={100} weight="semibold" className="px-0.5 text-muted!">
              {message.role === "user" ? "You" : "Coworker"}
            </Text>
            <div className={message.role === "assistant"
              ? "markdown-body max-w-full px-0.5 py-[3px]"
              : "max-w-full rounded-[18px] rounded-br-md bg-accent px-4 py-[11px] leading-relaxed whitespace-pre-wrap text-on-accent shadow-card [overflow-wrap:anywhere]"}>
              {message.role === "assistant"
                ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
                : message.content}
            </div>
            {(message.sources ?? []).length > 0 && (
              <div className="mt-2 flex w-full max-w-[620px] flex-col gap-2 rounded-r-xl border-l-[3px] border-ok bg-source-bg px-3.5 py-2.5">
                <Text size={100} weight="semibold">Sources from this project</Text>
                {(message.sources ?? []).map((source) => (
                  <div className="flex flex-wrap items-center gap-2" key={`${message.id}-${source.citation}`}>
                    <Badge size="small" color="informative">[{source.citation}]</Badge>
                    <Text size={100} className="text-muted! [overflow-wrap:anywhere]">{source.path}</Text>
                    <button type="button" className={LINK} onClick={() => void api.openFile(projectId, source.path).catch(() => undefined)}>Open in editor</button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </article>
      ))}
      {sending && (
        <div className="mx-auto mb-[18px] flex w-full max-w-[850px] items-start gap-3">
          <Avatar />
          <div className="flex min-w-0 max-w-[min(88%,760px)] flex-col gap-1.5">
            <Spinner size="tiny" label={activity.length ? "Working" : "Thinking"} />
            {activity.length === 0 && !liveText && (
              <Text size={200} className="text-muted!">Searching this project and preparing a reply…</Text>
            )}
            {activity.map((item, index) => (
              <div className="my-1 flex flex-wrap items-center gap-2" key={index}>
                <Badge size="small" color={item.tool === "Edit" || item.tool === "Write" ? "warning" : "informative"}>{item.tool}</Badge>
                <Text size={100} className="text-muted! [overflow-wrap:anywhere]">{item.target}</Text>
                {item.target && (item.tool === "Edit" || item.tool === "Write") && (
                  <button type="button" className={LINK} onClick={() => void api.openFile(projectId, item.target as string).catch(() => undefined)}>Open</button>
                )}
              </div>
            ))}
            {liveText && <div className="markdown-body px-0.5 py-[3px]"><ReactMarkdown remarkPlugins={[remarkGfm]}>{liveText}</ReactMarkdown></div>}
          </div>
        </div>
      )}
    </div>
  );
}
