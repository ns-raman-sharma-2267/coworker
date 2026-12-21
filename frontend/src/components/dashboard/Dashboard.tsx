import { Badge, Button, Spinner, Text } from "@fluentui/react-components";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api } from "../../api/client";
import { IndexProgress } from "../IndexProgress";
import type { DashboardData, DashboardRepo, HostingSummary, Job, JobKind, MailSettings, RepoRemote, ReportRow, UpdateCheck } from "../../api/types";

const KIND_LABEL: Record<string, string> = { sync: "Sync only", report: "Daily report", audit: "Audit", watch: "Watch for updates" };
const FIELD = "h-9 rounded-[9px] border border-line bg-surface-2 px-2.5 text-ink hover:border-accent-line disabled:opacity-60";
const CARD = "rounded-card border border-line bg-surface p-5 shadow-card";

const EMPTY_SETTINGS: MailSettings = {
  adminEmail: "", smtpHost: "", smtpPort: 587, smtpUser: "", smtpFrom: "",
  smtpStarttls: true, smtpPasswordSet: false, emailConfigured: false,
};

/**
 * The API process can be older than this UI (Python code is not hot-reloaded), so never trust the
 * payload's shape: fill every field the view dereferences. Returns `stale` when the backend predates
 * the current dashboard so we can tell the user to restart instead of crashing.
 */
export function normalizeDashboard(raw: Partial<DashboardData> & { schedulerRunning?: boolean }): { data: DashboardData; stale: boolean } {
  const stale = !raw.scheduler || !Array.isArray(raw.repos);
  return {
    stale,
    data: {
      repos: (raw.repos ?? []).map((repo) => ({ ...repo, git: repo.git ?? { isRepo: false } })),
      jobs: raw.jobs ?? [],
      reports: raw.reports ?? [],
      settings: { ...EMPTY_SETTINGS, ...(raw.settings ?? {}) },
      scheduler: raw.scheduler ?? { mode: raw.schedulerRunning ? "running" : "stopped" },
    },
  };
}

function when(iso: string | null | undefined) {
  return iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—";
}

function statusColor(status: string | null) {
  if (status === "ok") return "success";
  if (status === "failed") return "danger";
  return "informative";
}

function emailColor(status: string) {
  if (status === "sent") return "success";
  if (status.startsWith("failed")) return "danger";
  return "subtle";
}

function Section({ title, hint, children }: { title: string; hint?: string; children: ReactNode }) {
  return (
    <section className={CARD}>
      <div className="mb-3.5 flex flex-col gap-0.5">
        <Text as="h2" size={500} weight="semibold">{title}</Text>
        {hint && <Text size={200} className="text-muted!">{hint}</Text>}
      </div>
      {children}
    </section>
  );
}

const PROVIDER_LABEL: Record<string, string> = { github: "GitHub", gitlab: "GitLab", bitbucket: "Bitbucket", azure: "Azure DevOps", git: "Git remote" };

function ciColor(ci: HostingSummary["ci"]) {
  const result = ci?.conclusion ?? ci?.status;
  if (result === "success" || result === "passed") return "success";
  if (result === "failure" || result === "failed" || result === "cancelled") return "danger";
  return "informative";
}

function Hosting({ remote, hosting }: RepoRemote) {
  if (!remote) return null;
  return (
    <div className="flex flex-col gap-1.5 border-t border-line pt-2.5 text-[13px]">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge size="small" appearance="outline">{PROVIDER_LABEL[remote.provider] ?? remote.provider}</Badge>
        <Text size={200} className="truncate text-muted!" title={`${remote.owner}/${remote.repo}`}>{remote.owner}/{remote.repo}</Text>
      </div>
      {hosting?.api && !hosting.error && (
        <div className="flex flex-wrap items-center gap-1.5">
          {hosting.openPrs != null && <Badge size="small" color="informative">{hosting.openPrs} open PR{hosting.openPrs === 1 ? "" : "s"}</Badge>}
          {hosting.openIssues != null && <Badge size="small" color="subtle">{hosting.openIssues} issue{hosting.openIssues === 1 ? "" : "s"}</Badge>}
          {hosting.ci && <Badge size="small" color={ciColor(hosting.ci)}>CI {hosting.ci.conclusion ?? hosting.ci.status}</Badge>}
        </div>
      )}
      {hosting?.error && <Text size={100} className="text-muted!">{hosting.error}</Text>}
      {hosting && !hosting.api && <Text size={100} className="text-muted!">Update detection uses git; no API client for this host.</Text>}
    </div>
  );
}

function RepoCard({ repo, job, remote, check, checking, onReport, onCheck }: {
  repo: DashboardRepo; job: Job | undefined; remote: RepoRemote | undefined; check: UpdateCheck | undefined;
  checking: boolean; onReport: (kind: "report" | "audit") => void; onCheck: () => void;
}) {
  const git = repo.git;
  const behind = check ? check.behind : git.behind;
  return (
    <article className="flex min-w-0 flex-col gap-2.5 rounded-xl border border-line bg-surface-2 p-4">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <Text weight="semibold" className="block truncate">{repo.name}</Text>
          <Text size={100} className="block truncate text-muted!" title={repo.path}>{repo.path}</Text>
        </div>
        <Badge appearance="tint" color={repo.indexStatus === "indexed" ? "success" : repo.indexStatus === "failed" ? "danger" : repo.indexStatus === "interrupted" ? "warning" : "informative"}>
          {repo.indexStatus === "interrupted" ? "paused" : repo.indexStatus.replace("_", " ")}
        </Badge>
      </div>
      {repo.indexStatus === "indexing" && <IndexProgress progress={repo.progress} compact />}
      {git.isRepo ? (
        <div className="flex flex-col gap-1.5 text-[13px]">
          <div className="flex flex-wrap items-center gap-1.5">
            <code className="rounded-md bg-accent-soft px-1.5 py-0.5 text-accent-strong">{git.branch}</code>
            <code className="text-muted">{git.head}</code>
            {git.dirty && <Badge size="small" color="warning">local changes</Badge>}
            {!!behind && <Badge size="small" color="danger">{behind} new upstream</Badge>}
            {behind === 0 && check?.status === "current" && <Badge size="small" color="success">up to date</Badge>}
            {!!git.ahead && <Badge size="small" color="subtle">{git.ahead} ahead</Badge>}
          </div>
          {git.lastCommit && (
            <Text size={200} className="truncate text-muted!" title={git.lastCommit.subject}>
              {git.lastCommit.subject} · {git.lastCommit.author}
            </Text>
          )}
          {check && check.incoming.length > 0 && (
            <ul className="m-0 list-none p-0 text-xs text-muted">
              {check.incoming.slice(0, 3).map((line) => <li key={line} className="truncate" title={line}>↓ {line}</li>)}
              {check.incoming.length > 3 && <li>…and {check.incoming.length - 3} more</li>}
            </ul>
          )}
          {check?.status === "failed" && <Text size={100} className="text-err-text!">{check.detail}</Text>}
          {check?.status === "no-upstream" && <Text size={100} className="text-muted!">No upstream branch to compare with.</Text>}
        </div>
      ) : (
        <Text size={200} className="text-muted!">Not a git repository — reports still work, sync is skipped.</Text>
      )}
      {remote && <Hosting {...remote} />}
      <Text size={100} className="text-muted!">
        {job ? `Last run ${when(job.lastRunAt)} · ${job.lastStatus ?? "never"}` : "No schedule yet"}
      </Text>
      <div className="mt-auto flex flex-wrap gap-2">
        {git.isRepo && <Button size="small" disabled={checking} onClick={onCheck}>{checking ? "Checking…" : "Check updates"}</Button>}
        <Button size="small" onClick={() => onReport("report")}>Report now</Button>
        <Button size="small" onClick={() => onReport("audit")}>Audit now</Button>
      </div>
    </article>
  );
}

function JobRow({ job, repoName, onChange }: { job: Job; repoName: string; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
      onChange();
    }
  }
  return (
    <tr className="border-t border-line align-top">
      <td className="py-2.5 pr-3 font-medium">{repoName}</td>
      <td className="py-2.5 pr-3">{KIND_LABEL[job.kind]}</td>
      <td className="py-2.5 pr-3"><code>{job.schedule}</code></td>
      <td className="py-2.5 pr-3 text-muted">{job.enabled ? when(job.nextRun) : "paused"}</td>
      <td className="max-w-[260px] py-2.5 pr-3">
        {job.lastStatus ? <Badge size="small" color={statusColor(job.lastStatus)}>{job.lastStatus}</Badge> : <span className="text-muted">never run</span>}
        {job.lastDetail && <div className="mt-1 text-xs text-muted [overflow-wrap:anywhere]" title={job.lastDetail}>{job.lastDetail}</div>}
      </td>
      <td className="py-2.5 pr-3">
        <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs">
          <input type="checkbox" checked={job.email} disabled={busy} onChange={(e) => void act(() => api.patchJob(job.id, { email: e.target.checked }))} />
          email
        </label>
      </td>
      <td className="py-2.5 whitespace-nowrap">
        <div className="flex gap-1.5">
          <Button size="small" disabled={busy} onClick={() => void act(() => api.runJob(job.id))}>Run now</Button>
          <Button size="small" appearance="subtle" disabled={busy} onClick={() => void act(() => api.patchJob(job.id, { enabled: !job.enabled }))}>
            {job.enabled ? "Pause" : "Resume"}
          </Button>
          <Button size="small" appearance="subtle" disabled={busy} onClick={() => void act(() => api.deleteJob(job.id))}>Delete</Button>
        </div>
      </td>
    </tr>
  );
}

function AddJob({ repos, onAdded, onError }: { repos: DashboardRepo[]; onAdded: () => void; onError: (m: string) => void }) {
  const [projectId, setProjectId] = useState("");
  const [kind, setKind] = useState<JobKind>("report");
  const [schedule, setSchedule] = useState("daily 09:00");
  const [email, setEmail] = useState(true);
  const [busy, setBusy] = useState(false);
  const chosen = projectId || repos[0]?.id || "";

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api.createJob({ projectId: chosen, kind, schedule, email });
      onAdded();
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : "Could not create the schedule.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="mt-4 flex flex-wrap items-end gap-3 border-t border-line pt-4">
      <label className="flex flex-col gap-1 text-xs text-muted">Repo
        <select className={FIELD} value={chosen} onChange={(e) => setProjectId(e.target.value)} disabled={!repos.length}>
          {repos.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted">Task
        <select className={FIELD} value={kind} onChange={(e) => setKind(e.target.value as JobKind)}>
          <option value="report">Daily report (pull + HTML)</option>
          <option value="audit">Audit (pull + scan + AI audit)</option>
          <option value="sync">Sync only (git pull)</option>
          <option value="watch">Watch for new upstream commits (notify only)</option>
        </select>
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted">When
        <input className={`${FIELD} w-40`} list="schedule-presets" value={schedule} onChange={(e) => setSchedule(e.target.value)} placeholder="daily 09:00" />
        <datalist id="schedule-presets">
          <option value="every 30m" /><option value="every 15m" /><option value="daily 09:00" /><option value="daily 18:00" /><option value="every 6h" /><option value="every 24h" /><option value="every 168h" />
        </datalist>
      </label>
      <label className="flex h-9 cursor-pointer items-center gap-1.5 text-sm">
        <input type="checkbox" checked={email} onChange={(e) => setEmail(e.target.checked)} /> Email admin
      </label>
      <Button appearance="primary" type="submit" disabled={busy || !chosen}>Add schedule</Button>
    </form>
  );
}

function Settings({ settings, onSaved, onError }: { settings: MailSettings; onSaved: () => void; onError: (m: string) => void }) {
  const [form, setForm] = useState(settings);
  const [busy, setBusy] = useState(false);
  const dirty = useRef(false);
  useEffect(() => {
    if (!dirty.current) setForm(settings);
  }, [settings]);
  const set = <K extends keyof MailSettings>(key: K, value: MailSettings[K]) => {
    dirty.current = true;
    setForm((current) => ({ ...current, [key]: value }));
  };

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api.saveSettings({
        admin_email: form.adminEmail, smtp_host: form.smtpHost, smtp_port: Number(form.smtpPort),
        smtp_user: form.smtpUser, smtp_from: form.smtpFrom, smtp_starttls: form.smtpStarttls,
      });
      dirty.current = false;
      onSaved();
    } catch (reason) {
      onError(reason instanceof Error ? reason.message : "Could not save settings.");
    } finally {
      setBusy(false);
    }
  }

  const input = (label: string, value: string | number, onChange: (v: string) => void, extra = "") => (
    <label className={`flex flex-col gap-1 text-xs text-muted ${extra}`}>{label}
      <input className={FIELD} value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );

  return (
    <form onSubmit={(e) => void save(e)} className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] items-end gap-3">
      {input("Admin email (receives reports)", form.adminEmail, (v) => set("adminEmail", v), "col-span-full sm:col-span-2")}
      {input("SMTP host", form.smtpHost, (v) => set("smtpHost", v))}
      {input("SMTP port", form.smtpPort, (v) => set("smtpPort", Number(v) || 0))}
      {input("SMTP user", form.smtpUser, (v) => set("smtpUser", v))}
      {input("From address (optional)", form.smtpFrom, (v) => set("smtpFrom", v))}
      <label className="flex h-9 cursor-pointer items-center gap-1.5 text-sm">
        <input type="checkbox" checked={form.smtpStarttls} onChange={(e) => set("smtpStarttls", e.target.checked)} /> Use STARTTLS
      </label>
      <div className="col-span-full flex flex-wrap items-center gap-3">
        <Button appearance="primary" type="submit" disabled={busy}>Save settings</Button>
        <Text size={200} className="text-muted!">
          SMTP password: {settings.smtpPasswordSet ? "set" : "not set"} — it is read from the <code>COWORKER_SMTP_PASSWORD</code> environment
          variable (.env) and is never stored or shown here. Email is {settings.emailConfigured ? "ready" : "not configured yet"}.
        </Text>
      </div>
    </form>
  );
}

function reportFilename(report: ReportRow, repoName: string): string {
  const safe = (value: string) => value.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") || "repo";
  const day = (report.createdAt || "").slice(0, 10) || "report";
  return `${safe(repoName)}-${safe(report.kind)}-${day}.html`;
}

function DownloadButton({ report, repoName, onDone, onError }: {
  report: ReportRow; repoName: string; onDone: (message: string) => void; onError: (message: string) => void;
}) {
  return (
    <Button
      size="small"
      onClick={() =>
        void api
          .downloadReport(report.id, reportFilename(report, repoName))
          .then((saved) => onDone(saved ? `Saved to ${saved}` : "Download started."))
          .catch((reason: unknown) => onError(reason instanceof Error ? reason.message : "Could not download the report."))
      }
    >
      Download
    </Button>
  );
}

function ReportViewer({ report, repoName, onClose }: { report: ReportRow; repoName: string; onClose: () => void }) {
  const [html, setHtml] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => {
    api.reportHtml(report.id).then(setHtml).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Could not load."));
  }, [report.id]);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/50 p-6" role="dialog" aria-label="Report">
      <div className="flex h-full max-h-[880px] w-full max-w-[980px] flex-col overflow-hidden rounded-card border border-line bg-surface shadow-pop">
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
          <Text weight="semibold">{repoName} · {KIND_LABEL[report.kind] ?? report.kind} · {when(report.createdAt)}</Text>
          <div className="flex gap-2">
            <DownloadButton report={report} repoName={repoName} onDone={setSaved} onError={setError} />
            <Button appearance="subtle" onClick={onClose}>Close</Button>
          </div>
        </div>
        {saved && <Text size={200} className="border-b border-line px-5 py-1.5 text-muted!" role="status">{saved}</Text>}
        {error ? <Text className="p-5 text-err-text!">{error}</Text>
          : html === null ? <div className="grid flex-1 place-items-center"><Spinner label="Loading report" /></div>
          : <iframe title="Report" sandbox="" srcDoc={html} className="w-full flex-1 border-0 bg-white" />}
      </div>
    </div>
  );
}

export function Dashboard() {
  const [data, setData] = useState<DashboardData | null>(null);
  const [stale, setStale] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [viewing, setViewing] = useState<ReportRow | null>(null);
  const [remotes, setRemotes] = useState<Record<string, RepoRemote>>({});
  const [checks, setChecks] = useState<Record<string, UpdateCheck>>({});
  const [checking, setChecking] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const normalized = normalizeDashboard(await api.dashboard());
      setData(normalized.data);
      setStale(normalized.stale);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load the dashboard.");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  // Provider data is network-bound (and cached server-side), so it loads separately and never blocks the page.
  useEffect(() => {
    let alive = true;
    const load = () => api.dashboardRemote().then((value) => alive && setRemotes(value)).catch(() => undefined);
    void load();
    const timer = window.setInterval(load, 60000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  async function checkNow(repo: DashboardRepo) {
    setChecking(repo.id);
    try {
      const result = await api.checkRepo(repo.id);
      setChecks((current) => ({ ...current, [repo.id]: result.updates }));
      setRemotes((current) => ({ ...current, [repo.id]: { remote: result.remote, hosting: result.hosting } }));
      void refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not check for updates.");
    } finally {
      setChecking(null);
    }
  }

  async function generate(repo: DashboardRepo, kind: "report" | "audit") {
    try {
      await api.generateReport(repo.id, kind);
      setNotice(`${kind === "audit" ? "Audit" : "Report"} for ${repo.name} started — it appears under Reports when finished.`);
      window.setTimeout(() => void refresh(), 1500);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not start the report.");
    }
  }

  if (!data) {
    return <div className="grid h-full place-items-center">{error ? <Text className="text-err-text!">{error}</Text> : <Spinner label="Loading dashboard" />}</div>;
  }
  const names = new Map(data.repos.map((r) => [r.id, r.name]));
  const lastJob = (id: string) => data.jobs.filter((j) => j.projectId === id).sort((a, b) => (b.lastRunAt ?? "").localeCompare(a.lastRunAt ?? ""))[0];

  return (
    <div className="mx-auto flex h-full max-w-[1180px] flex-col gap-5 overflow-y-auto p-8 max-[860px]:p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-1">
          <Text as="h1" size={700} weight="semibold" className="tracking-tight">Dashboard</Text>
          <Text className="text-muted!">Track repos, schedule pulls, reports and audits, and email the admin.</Text>
        </div>
        <Badge appearance="tint" color={data.scheduler.mode === "stopped" ? "warning" : "success"}>
          {data.scheduler.mode === "running" ? "scheduler running (in this app)"
            : data.scheduler.mode === "background-service" ? "scheduler running in background"
            : "scheduler stopped"}
        </Badge>
      </div>
      {data.scheduler.mode === "running" && (
        <div role="note" className="rounded-xl border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px] leading-relaxed text-warn-text">
          Schedules only fire while Coworker is open. To keep pulls, watches, reports and audits running when it is closed, install
          the background service once: <code>.\scripts\install-background-service.ps1</code> (Windows logon task, no admin needed).
        </div>
      )}
      {data.scheduler.mode === "stopped" && (
        <div role="alert" className="rounded-xl border border-err-line bg-err-bg px-3.5 py-2.5 text-[13px] text-err-text">
          No scheduler is running. Restart Coworker, or run <code>coworker-scheduler</code>.
        </div>
      )}

      {stale && (
        <div role="alert" className="rounded-xl border border-warn-line bg-warn-bg px-3.5 py-2.5 text-[13px] leading-relaxed text-warn-text">
          The Coworker background API is older than this screen, so some dashboard data is missing. Fully quit and restart the
          app to load the updated backend.
        </div>
      )}
      {error && <div role="alert" className="rounded-xl border border-err-line bg-err-bg px-3.5 py-2.5 text-err-text">{error}</div>}
      {notice && (
        <div role="status" className="flex items-center justify-between gap-3 rounded-xl border border-accent-line bg-accent-soft px-3.5 py-2.5 text-sm">
          {notice}<button type="button" className="cursor-pointer border-0 bg-transparent text-xs text-accent-strong underline" onClick={() => setNotice(null)}>Dismiss</button>
        </div>
      )}

      <Section title="Repositories" hint="Registered folders and their git state.">
        {data.repos.length === 0 ? (
          <Text className="text-muted!">No repositories yet — add a folder from the Projects page.</Text>
        ) : (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,300px),1fr))] gap-3.5">
            {data.repos.map((repo) => (
              <RepoCard
                key={repo.id} repo={repo} job={lastJob(repo.id)} remote={remotes[repo.id]} check={checks[repo.id]}
                checking={checking === repo.id} onReport={(k) => void generate(repo, k)} onCheck={() => void checkNow(repo)}
              />
            ))}
          </div>
        )}
      </Section>

      <Section title="Schedules" hint="Reports, audits and syncs pull new code first (fast-forward only, never over local changes), then re-index. Watch only detects and notifies — it never pulls.">
        {data.jobs.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] border-collapse text-left text-[13px]">
              <thead><tr className="text-xs text-muted">
                {["Repo", "Task", "When", "Next run", "Last run", "", ""].map((h, i) => <th key={i} className="pb-2 pr-3 font-medium">{h}</th>)}
              </tr></thead>
              <tbody>{data.jobs.map((job) => <JobRow key={job.id} job={job} repoName={names.get(job.projectId) ?? "?"} onChange={() => void refresh()} />)}</tbody>
            </table>
          </div>
        )}
        <AddJob repos={data.repos} onAdded={() => void refresh()} onError={setError} />
      </Section>

      <Section title="Reports" hint="Self-contained HTML, one per run. Open here or find the email in the admin inbox.">
        {data.reports.length === 0 ? (
          <Text className="text-muted!">No reports yet. Use “Report now” on a repo or add a schedule.</Text>
        ) : (
          <ul className="m-0 flex list-none flex-col p-0">
            {data.reports.map((report) => (
              <li key={report.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line py-2.5 first:border-t-0">
                <span className="min-w-[150px] text-[13px] text-muted">{when(report.createdAt)}</span>
                <span className="min-w-[120px] font-medium">{names.get(report.projectId) ?? "(removed repo)"}</span>
                <Badge size="small" appearance="outline">{KIND_LABEL[report.kind] ?? report.kind}</Badge>
                <span className="min-w-0 flex-1 text-[13px] text-muted">{report.summary}</span>
                <Badge size="small" color={emailColor(report.emailStatus)} title={report.emailStatus}>
                  {report.emailStatus === "sent" ? "emailed" : report.emailStatus.startsWith("failed") ? "email failed" : report.emailStatus.replace("_", " ")}
                </Badge>
                <Button size="small" onClick={() => setViewing(report)}>View</Button>
                <DownloadButton report={report} repoName={names.get(report.projectId) ?? "repo"} onDone={setNotice} onError={setError} />
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Admin email" hint="Where scheduled reports and audits are sent.">
        <Settings settings={data.settings} onSaved={() => { setNotice("Settings saved."); void refresh(); }} onError={setError} />
      </Section>

      {viewing && <ReportViewer report={viewing} repoName={names.get(viewing.projectId) ?? "Report"} onClose={() => setViewing(null)} />}
    </div>
  );
}
