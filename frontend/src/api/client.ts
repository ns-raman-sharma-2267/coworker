import { invoke, isTauri } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-dialog";
import type { ActivityFlag, ActivitySession, ConsentEntry, ReplayPlan, DashboardData, RepoRemote, UpdateCheck, Job, JobKind, MailSettings, AgentDefinition, AgentEvent, AgentReport, Approval, ModeInfo, ProjectSettings, TerminalEvent, Chat, Message, Project, ProjectContext, Source } from "./types";

let resolvedBase: Promise<string> | undefined;

async function baseUrl(): Promise<string> {
  if (!resolvedBase) {
    resolvedBase = (async () => {
      if (isTauri()) return invoke<string>("api_base_url");
      return import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";
    })();
  }
  return resolvedBase;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = await baseUrl();
  let response: Response;
  try {
    response = await fetch(`${url}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
  } catch {
    throw new Error("Coworker API is unavailable. Check that the local service is running.");
  }
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload?.error?.message ?? "The request could not be completed.");
  }
  return payload as T;
}

async function readSse(response: Response, onEvent: (event: { kind: string }) => void) {
  const reader = response.body!.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let split: number;
    while ((split = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, split);
      buffer = buffer.slice(split + 2);
      const kind = /^event: (.+)$/m.exec(block)?.[1];
      const data = /^data: (.+)$/m.exec(block)?.[1];
      if (kind && data) onEvent({ kind, ...JSON.parse(data) });
    }
  }
}

export const api = {
  projects: async () => (await request<{ projects: Project[] }>("/api/projects")).projects,
  pickFolder: async () => {
    if (isTauri()) {
      const selected = await open({ directory: true, multiple: false, title: "Add a local project folder" });
      return typeof selected === "string" ? selected : null;
    }
    return (await request<{ path: string | null }>("/api/folder-picker")).path;
  },
  registerProject: async (name: string, path: string) =>
    (await request<{ project: Project }>("/api/projects", {
      method: "POST",
      body: JSON.stringify({ name, path }),
    })).project,
  startIndex: (projectId: string) =>
    request<{ jobId: string; status: string }>(
      `/api/projects/${encodeURIComponent(projectId)}/index`,
      { method: "POST" },
    ),
  indexStatus: (projectId: string) =>
    request<{ status: string; indexed: number; skipped: number; removed: number; error: string | null }>(
      `/api/projects/${encodeURIComponent(projectId)}/index-status`,
    ),
  reviewProject: async (projectId: string) =>
    (await request<{ report: AgentReport }>(
      `/api/projects/${encodeURIComponent(projectId)}/agents/review`,
      { method: "POST" },
    )).report,
  chats: async (projectId: string) =>
    (await request<{ chats: Chat[] }>(
      `/api/projects/${encodeURIComponent(projectId)}/chats`,
    )).chats,
  createChat: async (projectId: string, title?: string) =>
    (await request<{ chat: Chat }>(
      `/api/projects/${encodeURIComponent(projectId)}/chats`,
      { method: "POST", body: JSON.stringify({ title }) },
    )).chat,
  messages: async (projectId: string, chatId: string) =>
    (await request<{ messages: Message[] }>(
      `/api/projects/${encodeURIComponent(projectId)}/chats/${encodeURIComponent(chatId)}/messages`,
    )).messages,
  agents: async () => (await request<{ agents: AgentDefinition[] }>("/api/agents")).agents,
  createAgent: async (input: { name: string; description: string; prompt: string }) =>
    (await request<{ agent: AgentDefinition }>("/api/agents", {
      method: "POST",
      body: JSON.stringify(input),
    })).agent,
  dashboard: () => request<DashboardData>("/api/dashboard"),
  createJob: async (input: { projectId: string; kind: JobKind; schedule: string; email: boolean }) =>
    (await request<{ job: Job }>("/api/jobs", { method: "POST", body: JSON.stringify(input) })).job,
  patchJob: async (id: string, patch: { enabled?: boolean; schedule?: string; email?: boolean }) =>
    (await request<{ job: Job }>(`/api/jobs/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(patch) })).job,
  deleteJob: (id: string) => request<{ deleted: string }>(`/api/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }),
  runJob: (id: string) => request<{ status: string }>(`/api/jobs/${encodeURIComponent(id)}/run`, { method: "POST" }),
  generateReport: (projectId: string, kind: "report" | "audit") =>
    request<{ status: string }>("/api/reports", { method: "POST", body: JSON.stringify({ projectId, kind }) }),
  reportHtml: async (id: string) => {
    const response = await fetch(`${await baseUrl()}/api/reports/${encodeURIComponent(id)}/html`);
    if (!response.ok) throw new Error("The report could not be loaded.");
    return response.text();
  },
  /** Returns the saved path in the desktop app (saved into Downloads), or null after a browser download. */
  downloadReport: async (id: string, filename: string): Promise<string | null> => {
    if (isTauri()) {
      return (await request<{ path: string }>(`/api/reports/${encodeURIComponent(id)}/download`, { method: "POST" })).path;
    }
    const html = await api.reportHtml(id);
    const url = URL.createObjectURL(new Blob([html], { type: "text/html;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
    return null;
  },
  saveSettings: async (values: Partial<{ admin_email: string; smtp_host: string; smtp_port: number; smtp_user: string; smtp_from: string; smtp_starttls: boolean }>) =>
    (await request<{ settings: MailSettings }>("/api/settings", { method: "PUT", body: JSON.stringify(values) })).settings,
  dashboardRemote: async () =>
    (await request<{ remotes: Record<string, RepoRemote> }>("/api/dashboard/remote")).remotes,
  checkRepo: (id: string) =>
    request<{ updates: UpdateCheck } & RepoRemote>(`/api/repos/${encodeURIComponent(id)}/check`, { method: "POST" }),
  warmAgents: () => request<{ status: string }>("/api/agents/warmup", { method: "POST" }),
  teamMessage: (projectId: string, chatId: string, content: string) =>
    request<{ answer: string; message: Message; agents: { id: string; name: string }[] }>(
      `/api/projects/${encodeURIComponent(projectId)}/chats/${encodeURIComponent(chatId)}/team`,
      { method: "POST", body: JSON.stringify({ content }) },
    ),
  deleteAgent: (id: string) => request<{ deleted: string }>(`/api/agents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  sendMessage: (projectId: string, chatId: string, content: string, agentId?: string) =>
    request<{
      answer: string;
      sources: Source[];
      message: Message;
      projectContext: ProjectContext;
    }>(
      `/api/projects/${encodeURIComponent(projectId)}/chats/${encodeURIComponent(chatId)}/messages`,
      { method: "POST", body: JSON.stringify({ content, agentId: agentId || undefined }) },
    ),
  openFile: (projectId: string, path: string, line?: number) =>
    request<{ opened: string }>(
      `/api/projects/${encodeURIComponent(projectId)}/open`,
      { method: "POST", body: JSON.stringify({ path, line }) },
    ),
  agentMessage: async (
    projectId: string,
    chatId: string,
    content: string,
    onEvent: (event: AgentEvent) => void,
    agentId?: string,
  ) => {
    const url = await baseUrl();
    const response = await fetch(
      `${url}/api/projects/${encodeURIComponent(projectId)}/chats/${encodeURIComponent(chatId)}/agent`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content, agentId: agentId || undefined }) },
    ).catch(() => {
      throw new Error("Coworker API is unavailable. Check that the local service is running.");
    });
    if (!response.ok || !response.body) {
      const payload = await response.json().catch(() => null);
      throw new Error(payload?.error?.message ?? "The agent could not be started.");
    }
    await readSse(response, (event) => onEvent(event as AgentEvent));
  },
  activity: {
    flags: async () => (await request<{ flags: ActivityFlag[] }>("/api/activity/flags")).flags,
    setFlags: async (flags: Record<string, boolean>) =>
      (await request<{ flags: ActivityFlag[] }>("/api/activity/flags", { method: "PUT", body: JSON.stringify({ flags }) })).flags,
    current: async () => (await request<{ session: ActivitySession | null }>("/api/activity/current")).session,
    start: async (label = "") =>
      (await request<{ session: ActivitySession }>("/api/activity/sessions/start", { method: "POST", body: JSON.stringify({ label }) })).session,
    pause: async (id: string) =>
      (await request<{ session: ActivitySession }>(`/api/activity/sessions/${encodeURIComponent(id)}/pause`, { method: "POST" })).session,
    resume: async (id: string) =>
      (await request<{ session: ActivitySession }>(`/api/activity/sessions/${encodeURIComponent(id)}/resume`, { method: "POST" })).session,
    stop: async (id: string) =>
      (await request<{ session: ActivitySession }>(`/api/activity/sessions/${encodeURIComponent(id)}/stop`, { method: "POST" })).session,
    save: async (id: string, label?: string) =>
      (await request<{ session: ActivitySession }>(`/api/activity/sessions/${encodeURIComponent(id)}/save`, {
        method: "POST",
        body: JSON.stringify({ label }),
      })).session,
    note: async (id: string, text: string) =>
      (await request<{ session: ActivitySession }>(`/api/activity/sessions/${encodeURIComponent(id)}/note`, {
        method: "POST",
        body: JSON.stringify({ text }),
      })).session,
    sessions: async () => (await request<{ sessions: ActivitySession[] }>("/api/activity/sessions")).sessions,
    session: async (id: string) =>
      (await request<{ session: ActivitySession }>(`/api/activity/sessions/${encodeURIComponent(id)}`)).session,
    deleteSession: (id: string) =>
      request<{ ok: boolean }>(`/api/activity/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }),
    deleteEvent: (id: string, eventId: string) =>
      request<{ ok: boolean }>(`/api/activity/sessions/${encodeURIComponent(id)}/events/${encodeURIComponent(eventId)}`, {
        method: "DELETE",
      }),
    forgetAll: () => request<{ deleted: number }>("/api/activity/sessions?confirm=true", { method: "DELETE" }),
    event: (kind: "project_opened" | "view_opened", name: string, projectId?: string) =>
      request<{ recorded: boolean }>("/api/activity/events", { method: "POST", body: JSON.stringify({ kind, name, projectId }) }),
    replayPlan: async (id: string) =>
      (await request<{ plan: ReplayPlan }>(`/api/activity/sessions/${encodeURIComponent(id)}/replay-plan`)).plan,
    replayLog: (id: string, result: { ran: number; failed: number; skipped: number; stopped: boolean }) =>
      request<{ ok: boolean }>(`/api/activity/sessions/${encodeURIComponent(id)}/replay-log`, {
        method: "POST",
        body: JSON.stringify(result),
      }),
    consent: async () => (await request<{ entries: ConsentEntry[] }>("/api/activity/consent")).entries,
  },
  modes: async () => (await request<{ modes: ModeInfo[] }>("/api/modes")).modes,
  projectSettings: async (projectId: string) =>
    (await request<{ settings: ProjectSettings }>(`/api/projects/${encodeURIComponent(projectId)}/settings`)).settings,
  saveProjectSettings: async (projectId: string, values: Partial<ProjectSettings>) =>
    (await request<{ settings: ProjectSettings }>(`/api/projects/${encodeURIComponent(projectId)}/settings`, {
      method: "PUT",
      body: JSON.stringify(values),
    })).settings,
  approvals: async (projectId: string) =>
    (await request<{ approvals: Approval[] }>(`/api/projects/${encodeURIComponent(projectId)}/approvals`)).approvals,
  decideApproval: (id: string, decision: "allow" | "deny", remember = false) =>
    request<{ decision: string }>(`/api/approvals/${encodeURIComponent(id)}`, {
      method: "POST",
      body: JSON.stringify({ decision, remember }),
    }),
  /** Resolves "confirm" when the server wants the user's approval first, else streams the run. */
  runCommand: async (
    projectId: string,
    command: string,
    confirmed: boolean,
    onEvent: (event: TerminalEvent) => void,
  ): Promise<"ran" | "confirm"> => {
    const url = await baseUrl();
    const response = await fetch(`${url}/api/projects/${encodeURIComponent(projectId)}/terminal/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ command, confirmed }),
    }).catch(() => {
      throw new Error("Coworker API is unavailable. Check that the local service is running.");
    });
    if (response.status === 409) return "confirm";
    if (!response.ok || !response.body) {
      const payload = await response.json().catch(() => null);
      throw new Error(payload?.error?.message ?? "The command could not be run.");
    }
    await readSse(response, (event) => onEvent(event as TerminalEvent));
    return "ran";
  },
};
