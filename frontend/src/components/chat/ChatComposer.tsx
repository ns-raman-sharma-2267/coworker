import { Button, Switch, Text, Textarea } from "@fluentui/react-components";
import { SendRegular } from "@fluentui/react-icons";
import type { FormEvent, KeyboardEvent, ReactNode } from "react";

interface ChatComposerProps {
  value: string;
  disabled: boolean;
  sending: boolean;
  agentMode: boolean;
  onAgentModeChange: (value: boolean) => void;
  onChange: (value: string) => void;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  agentPicker?: ReactNode;
  agentAllowed?: boolean;
}

export function ChatComposer({ value, disabled, sending, agentMode, onAgentModeChange, onChange, onSubmit, agentPicker, agentAllowed = true }: ChatComposerProps) {
  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  return (
    <div className="shrink-0 bg-surface px-[22px] py-3 max-[860px]:px-3 max-[860px]:py-2">
      <form className="mx-auto flex w-full max-w-[850px] items-end gap-2.5 rounded-[20px] border border-line bg-surface-2 py-2.5 pr-2.5 pl-4 shadow-card transition focus-within:border-accent-line focus-within:ring-[3px] focus-within:ring-accent/15" onSubmit={onSubmit}>
        <Textarea
          className="composer-input min-w-0 flex-1"
          value={value}
          onChange={(_, data) => onChange(data.value)}
          placeholder={disabled ? "Chat will be ready when indexing finishes…" : "Message Coworker…"}
          resize="vertical"
          maxLength={12000}
          disabled={disabled || sending}
          aria-label="Question"
          onKeyDown={handleKeyDown}
        />
        <Button
          className="shrink-0 self-end"
          type="submit"
          appearance="primary"
          icon={<SendRegular />}
          disabled={disabled || sending || !value.trim()}
        >
          Send
        </Button>
      </form>
      <div className="mx-auto mt-2 flex w-full max-w-[850px] flex-wrap items-center gap-x-3.5 gap-y-1 px-1">
        {agentPicker}
        <Switch
          checked={agentMode && agentAllowed}
          disabled={sending || !agentAllowed}
          onChange={(_, data) => onAgentModeChange(data.checked)}
          label={agentAllowed
            ? "Agent mode — Claude may edit files in this project"
            : "Agent mode is off — this project is Read only (change the mode above)"}
        />
      </div>
      <Text size={100} className="mx-auto mt-1.5 block w-full max-w-[850px] text-center text-muted!">
        {agentMode && agentAllowed ? "Agent edits are written directly to your project files" : "Answers use this project"} · Enter to send · Shift+Enter for a new line
      </Text>
    </div>
  );
}
