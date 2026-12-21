import { Button, Text } from "@fluentui/react-components";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Approval, ModeInfo, Project, ProjectMode, ProjectSettings } from "../api/types";

const FALLBACK_MODES: ModeInfo[] = [
  { id: "read", label: "Read only", description: "" },
  { id: "edit", label: "Edit files", description: "" },
  { id: "supervised", label: "Edit + ask before commands", description: "" },
  { id: "trusted", label: "Edit + allow-listed commands", description: "" },
];

const field = "w-full rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-sm text-ink";

export const canRun = (mode?: ProjectMode) => mode === "supervised" || mode === "trusted";

function ApprovalCards({ project }: { project: Project }) {
  const [items, setItems] = useState<Approval[]>([]);
  useEffect(() => {
    if (!canRun(project.mode)) return;
    let live = true;
    const tick = () => api.approvals(project.id).then((list) => live && setItems(list)).catch(() => undefined);
    void tick();
    const timer = window.setInterval(tick, 1500);
    return () => {
      live = false;
      window.clearInterval(timer);
    };
  }, [project.id, project.mode]);

  async function decide(item: Approval, decision: "allow" | "deny", remember = false) {
    setItems((current) => current.filter((i) => i.id !== item.id));
    await api.decideApproval(item.id, decision, remember).catch(() => undefined);
  }

  if (!items.length) return null;
  return (
    <div className="flex flex-col gap-2 border-b border-line bg-warn-bg px-5 py-3" role="alert">
      {items.map((item) => (
        <div key={item.id} className="flex flex-wrap items-center gap-3">
          <Text weight="semibold">The agent wants to run:</Text>
          <code className="min-w-0 flex-1 rounded-lg bg-surface px-2.5 py-1 text-xs [overflow-wrap:anywhere]">{item.command}</code>
          <Button appearance="primary" size="small" onClick={() => void decide(item, "allow")}>Approve</Button>
          <Button size="small" onClick={() => void decide(item, "allow", true)}>Always allow</Button>
          <Button size="small" onClick={() => void decide(item, "deny")}>Deny</Button>
        </div>
      ))}
    </div>
  );
}

function Terminal({ project }: { project: Project }) {
  const [command, setCommand] = useState("");
  const [output, setOutput] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [status, setStatus] = useState("");
  const box = useRef<HTMLPreElement>(null);

  useEffect(() => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [output]);

  const run = useCallback(
    async (text: string, confirmed: boolean) => {
      setRunning(true);
      setStatus("");
      setPending(null);
      if (!confirmed) setOutput((o) => `${o}$ ${text}\n`);
      try {
        const result = await api.runCommand(project.id, text, confirmed, (event) => {
          if (event.kind === "output") setOutput((o) => o + event.text);
          else setStatus(`${event.timedOut ? "Timed out" : `Exit code ${event.exitCode}`} · ${(event.durationMs / 1000).toFixed(1)}s`);
        });
        if (result === "confirm") setPending(text);
        else setCommand("");
      } catch (error) {
        setStatus(error instanceof Error ? error.message : "Command failed.");
      } finally {
        setRunning(false);
      }
    },
    [project.id],
  );

  return (
    <div className="flex flex-col gap-2 border-b border-line bg-surface-2 px-5 py-3">
      <form
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (command.trim() && !running) void run(command.trim(), false);
        }}
      >
        <input
          className={`${field} font-mono`}
          value={command}
          onChange={(event) => setCommand(event.target.value)}
          placeholder={`Run in ${project.name}…`}
          aria-label="Terminal command"
        />
        <Button type="submit" appearance="primary" disabled={running || !command.trim()}>Run</Button>
      </form>
      {pending && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg bg-warn-bg px-3 py-2" role="alert">
          <Text>Run <code>{pending}</code>?</Text>
          <Button size="small" appearance="primary" onClick={() => void run(pending, true)}>Yes, run it</Button>
          <Button size="small" onClick={() => setPending(null)}>Cancel</Button>
        </div>
      )}
      {output && (
        <pre ref={box} className="max-h-56 overflow-auto rounded-lg bg-surface p-2.5 font-mono text-xs whitespace-pre-wrap text-ink">{output}</pre>
      )}
      <div className="flex items-center gap-3">
        {status && <Text size={200} className="text-muted!">{status}</Text>}
        {output && <Button size="small" appearance="subtle" onClick={() => setOutput("")}>Clear</Button>}
      </div>
    </div>
  );
}

function SettingsPanel({ project, onSaved }: { project: Project; onSaved: () => void }) {
  const [form, setForm] = useState<ProjectSettings | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => {
    api.projectSettings(project.id).then(setForm).catch((e) => setMessage(String(e.message ?? e)));
  }, [project.id]);
  if (!form) return <div className="px-5 py-3"><Text className="text-muted!">{message || "Loading settings…"}</Text></div>;

  const set = <K extends keyof ProjectSettings>(key: K, value: ProjectSettings[K]) => setForm({ ...form, [key]: value });
  const lines = (text: string) => text.split(/[\n,]/).map((s) => s.trim()).filter(Boolean);

  async function save() {
    if (!form) return;
    try {
      const { mode: _mode, ...rest } = form;
      setForm(await api.saveProjectSettings(project.id, rest));
      setMessage("Saved.");
      onSaved();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save.");
    }
  }

  return (
    <div className="grid gap-3 border-b border-line bg-surface-2 px-5 py-4 md:grid-cols-2">
      <label className="flex flex-col gap-1 md:col-span-2">
        <Text size={200} weight="semibold">Project instructions (added to every prompt, max 4000 chars)</Text>
        <textarea className={field} rows={3} value={form.instructions} onChange={(e) => set("instructions", e.target.value)} />
      </label>
      <label className="flex flex-col gap-1">
        <Text size={200} weight="semibold">Allowed commands (one per line; used in Trusted mode)</Text>
        <textarea className={`${field} font-mono`} rows={3} value={form.allowedCommands.join("\n")} onChange={(e) => set("allowedCommands", lines(e.target.value))} />
      </label>
      <label className="flex flex-col gap-1">
        <Text size={200} weight="semibold">Extra folders to skip when indexing (comma separated)</Text>
        <textarea className={field} rows={3} value={form.extraExcludeDirs.join(", ")} onChange={(e) => set("extraExcludeDirs", lines(e.target.value))} />
      </label>
      <label className="flex flex-col gap-1">
        <Text size={200} weight="semibold">Command time limit (seconds)</Text>
        <input type="number" min={5} max={900} className={field} value={form.commandTimeoutSec} onChange={(e) => set("commandTimeoutSec", Number(e.target.value))} />
      </label>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={form.autoReindexOnPull} onChange={(e) => set("autoReindexOnPull", e.target.checked)} />
        <Text size={200}>Re-index after the scheduler pulls new code</Text>
      </label>
      <div className="flex items-center gap-3 md:col-span-2">
        <Button appearance="primary" onClick={() => void save()}>Save settings</Button>
        {message && <Text size={200} className="text-muted!">{message}</Text>}
      </div>
    </div>
  );
}

export function ProjectControls({ project, onChanged }: { project: Project; onChanged: () => void }) {
  const [modes, setModes] = useState<ModeInfo[]>(FALLBACK_MODES);
  const [panel, setPanel] = useState<"" | "terminal" | "settings">("");
  const [error, setError] = useState("");
  const mode = project.mode ?? "read";

  useEffect(() => {
    api.modes().then(setModes).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (panel === "terminal" && !canRun(mode)) setPanel("");
  }, [mode, panel]);

  async function changeMode(next: ProjectMode) {
    setError("");
    try {
      await api.saveProjectSettings(project.id, { mode: next });
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not change the mode.");
    }
  }

  const description = modes.find((m) => m.id === mode)?.description;
  return (
    <>
      <div className="flex shrink-0 flex-wrap items-center gap-3 border-b border-line bg-surface px-5 py-2 max-[860px]:px-3">
        <Text size={200} weight="semibold">Mode</Text>
        <select
          aria-label="Project mode"
          className="rounded-lg border border-line bg-surface-2 px-2 py-1 text-sm text-ink"
          value={mode}
          onChange={(e) => void changeMode(e.target.value as ProjectMode)}
        >
          {modes.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
        </select>
        {description && <Text size={200} className="min-w-0 flex-1 truncate text-muted! max-[860px]:hidden" title={description}>{description}</Text>}
        {error && <Text size={200} className="text-err-text!">{error}</Text>}
        <div className="ml-auto flex gap-2">
          {canRun(mode) && (
            <Button size="small" appearance={panel === "terminal" ? "primary" : "secondary"} onClick={() => setPanel(panel === "terminal" ? "" : "terminal")}>Terminal</Button>
          )}
          <Button size="small" appearance={panel === "settings" ? "primary" : "secondary"} onClick={() => setPanel(panel === "settings" ? "" : "settings")}>Settings</Button>
        </div>
      </div>
      <ApprovalCards project={project} />
      {panel === "terminal" && canRun(mode) && <Terminal project={project} />}
      {panel === "settings" && <SettingsPanel project={project} onSaved={onChanged} />}
    </>
  );
}
