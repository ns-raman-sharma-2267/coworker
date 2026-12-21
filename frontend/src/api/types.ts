export type IndexStatus =
  | "needs_indexing"
  | "indexing"
  | "indexed"
  | "interrupted"
  | "failed";

export interface Project {
  id: string;
  name: string;
  path: string;
  indexStatus: IndexStatus;
  indexed: number;
  skipped: number;
  removed: number;
  indexError: string | null;
  progress?: IndexProgress;
  mode?: ProjectMode;
}

export type ProjectMode = "read" | "edit" | "supervised" | "trusted";

export interface ModeInfo {
  id: ProjectMode;
  label: string;
  description: string;
}

export interface ProjectSettings {
  mode: ProjectMode;
  defaultAgentId: string;
  instructions: string;
  allowedCommands: string[];
  extraExcludeDirs: string[];
  commandTimeoutSec: number;
  autoReindexOnPull: boolean;
}

export interface Approval {
  id: string;
  projectId: string;
  command: string;
  reason: string;
}

export type TerminalEvent =
  | { kind: "output"; text: string }
  | { kind: "exit"; exitCode: number; timedOut: boolean; truncated: boolean; durationMs: number };

export interface IndexProgress {
  done: number;
  total: number;
  file: string | null;
  startedAt: string | null;
}

export interface Chat {
  id: string;
  project_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface Source {
  path: string;
  citation: number;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources: Source[];
  createdAt: string | null;
}

export interface ProjectContext {
  id: string;
  name: string;
  registeredPath: string;
  indexStatus: IndexStatus;
}

export interface AgentDefinition {
  id: string;
  name: string;
  description: string;
  category: "agent" | "skill" | "prompt" | "doc" | "custom";
  source: "library" | "custom";
}

export interface AgentFinding {
  severity: "high" | "medium" | "low" | "info";
  title: string;
  detail: string;
  path?: string;
  line?: number;
}

export interface ProjectAgent {
  id: string;
  name: string;
  summary: string;
  findings: AgentFinding[];
}

export interface AgentReport {
  projectName: string;
  scope: string;
  filesScanned: number;
  fileTypes: Record<string, number>;
  scanWarnings: string[];
  agents: ProjectAgent[];
  agentReviews: {
    id: string;
    name: string;
    content: string;
  }[];
}

export type AgentEvent =
  | { kind: "text"; text: string }
  | { kind: "tool"; tool: string; target?: string | null }
  | { kind: "approval"; id: string; command: string; reason: string }
  | { kind: "done"; messageId: string; answer: string }
  | { kind: "error"; message: string };

export interface AgentActivity {
  tool: string;
  target?: string | null;
}

export interface GitInfo {
  isRepo: boolean;
  branch?: string | null;
  head?: string | null;
  dirty?: boolean;
  ahead?: number | null;
  behind?: number | null;
  lastCommit?: { hash: string; subject: string; author: string; date: string } | null;
}

export interface DashboardRepo extends Project {
  git: GitInfo;
}

export type JobKind = "sync" | "report" | "audit" | "watch";

export interface Job {
  id: string;
  projectId: string;
  kind: JobKind;
  schedule: string;
  enabled: boolean;
  email: boolean;
  lastRunAt: string | null;
  lastStatus: string | null;
  lastDetail: string | null;
  nextRun: string | null;
}

export interface ReportRow {
  id: string;
  projectId: string;
  kind: string;
  createdAt: string;
  summary: string;
  emailStatus: string;
}

export interface MailSettings {
  adminEmail: string;
  smtpHost: string;
  smtpPort: number;
  smtpUser: string;
  smtpFrom: string;
  smtpStarttls: boolean;
  smtpPasswordSet: boolean;
  emailConfigured: boolean;
}

export interface DashboardData {
  repos: DashboardRepo[];
  jobs: Job[];
  reports: ReportRow[];
  settings: MailSettings;
  scheduler: { mode: "running" | "background-service" | "stopped" };
}

export interface RemoteInfo {
  provider: "github" | "gitlab" | "bitbucket" | "azure" | "git";
  host: string;
  owner: string;
  repo: string;
  webUrl: string;
}

export interface HostingSummary {
  provider: string;
  api: boolean;
  error?: string;
  defaultBranch?: string;
  openPrs?: number | null;
  openIssues?: number | null;
  latestCommit?: { sha: string; message: string; date: string | null } | null;
  ci?: { name: string | null; status: string | null; conclusion: string | null } | null;
}

export interface RepoRemote {
  remote: RemoteInfo | null;
  hosting: HostingSummary | null;
}

export interface UpdateCheck {
  status: "current" | "updates" | "no-upstream" | "not-a-repo" | "failed";
  behind: number;
  incoming: string[];
  detail?: string;
}

export type ActivityStatus = "recording" | "paused" | "review" | "saved";

export interface ActivityEvent {
  id: string;
  ts: string;
  source: string;
  kind: string;
  projectId: string | null;
  payload: Record<string, string | number | boolean | null>;
}

export interface ActivitySession {
  id: string;
  label: string;
  status: ActivityStatus;
  projectId: string | null;
  startedAt: string;
  endedAt: string | null;
  durationSeconds: number;
  eventCount: number;
  autoStopped: boolean;
  events?: ActivityEvent[];
}

export interface ActivityFlag {
  key: string;
  label: string;
  description: string;
  enabled: boolean;
  available: boolean;
}

export interface ConsentEntry {
  id: string;
  ts: string;
  action: string;
  detail: string;
}

export interface ReplayStep {
  eventId: string;
  ts: string;
  kind: "command" | "ask" | "note" | "skip";
  text: string;
  projectId: string | null;
  projectName: string | null;
  verdict: "allow" | "ask" | "deny" | null;
  reason: string;
}

export interface ReplayPlan {
  sessionId: string;
  label: string;
  steps: ReplayStep[];
  runnable: number;
}
