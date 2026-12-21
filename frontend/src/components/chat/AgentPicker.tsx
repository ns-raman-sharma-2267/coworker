import { Button, Input, Text, Textarea } from "@fluentui/react-components";
import { useState } from "react";
import type { AgentDefinition } from "../../api/types";

interface AgentPickerProps {
  agents: AgentDefinition[];
  selectedId: string;
  disabled: boolean;
  onSelect: (id: string) => void;
  onCreate: (input: { name: string; description: string; prompt: string }) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
}

export const TEAM_ID = "team:auto";

const GROUPS: [AgentDefinition["category"], string][] = [
  ["custom", "My agents"],
  ["agent", "Agents"],
  ["skill", "Skills"],
  ["prompt", "Prompts"],
  ["doc", "Docs & conventions"],
];

export function AgentPicker({ agents, selectedId, disabled, onSelect, onCreate, onDelete }: AgentPickerProps) {
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [prompt, setPrompt] = useState("");
  const [busy, setBusy] = useState(false);
  const selected = agents.find((agent) => agent.id === selectedId);

  async function submit() {
    setBusy(true);
    try {
      await onCreate({ name, description, prompt });
      setName("");
      setDescription("");
      setPrompt("");
      setCreating(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1.5">
      <label className="inline-flex items-center gap-1.5 text-muted">
        <Text size={200}>Agent</Text>
        <select
          className="h-[30px] max-w-[230px] cursor-pointer rounded-[9px] border border-line bg-surface-2 pr-7 pl-2.5 text-ink hover:border-accent-line disabled:cursor-not-allowed disabled:opacity-60"
          aria-label="Agent"
          value={selectedId}
          disabled={disabled}
          onChange={(event) => onSelect(event.target.value)}
        >
          <option value="">Default Coworker</option>
          <option value={TEAM_ID}>Auto team — routes to the best agents</option>
          {GROUPS.map(([category, label]) => {
            const items = agents.filter((agent) => agent.category === category);
            return items.length === 0 ? null : (
              <optgroup key={category} label={label}>
                {items.map((agent) => (
                  <option key={agent.id} value={agent.id}>{agent.name}</option>
                ))}
              </optgroup>
            );
          })}
        </select>
      </label>
      <Button size="small" appearance="subtle" disabled={disabled} onClick={() => setCreating((open) => !open)}>
        {creating ? "Cancel" : "New agent"}
      </Button>
      {selected?.source === "custom" && (
        <Button size="small" appearance="subtle" disabled={disabled} onClick={() => void onDelete(selected.id)}>
          Delete
        </Button>
      )}
      {selected?.description && (
        <Text size={100} className="max-w-[320px] truncate text-muted!" title={selected.description}>
          {selected.description.slice(0, 140)}{selected.description.length > 140 ? "…" : ""}
        </Text>
      )}
      {creating && (
        <div className="flex w-full max-w-[560px] basis-full flex-col gap-2 rounded-card border border-line bg-surface-2 p-3.5">
          <Input placeholder="Agent name" value={name} onChange={(_, data) => setName(data.value)} />
          <Input placeholder="Short description (optional)" value={description} onChange={(_, data) => setDescription(data.value)} />
          <Textarea
            placeholder="System prompt — how this agent should behave"
            value={prompt}
            resize="vertical"
            onChange={(_, data) => setPrompt(data.value)}
          />
          <Button
            appearance="primary"
            size="small"
            disabled={busy || !name.trim() || !prompt.trim()}
            onClick={() => void submit()}
          >
            Create agent
          </Button>
        </div>
      )}
    </div>
  );
}
