import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FluentProvider, webLightTheme } from "@fluentui/react-components";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { DashboardData } from "../../api/types";
import { Dashboard } from "./Dashboard";

vi.mock("../../api/client", () => ({
  api: {
    dashboard: vi.fn(),
    dashboardRemote: vi.fn(),
    checkRepo: vi.fn(),
    createJob: vi.fn(),
    patchJob: vi.fn(),
    deleteJob: vi.fn(),
    runJob: vi.fn(),
    generateReport: vi.fn(),
    reportHtml: vi.fn(),
    saveSettings: vi.fn(),
  },
}));

const data: DashboardData = {
  scheduler: { mode: "background-service" },
  repos: [{
    id: "p1", name: "ezlinq-backend", path: "D:/projects/ezlinq-backend", indexStatus: "indexed",
    indexed: 1, skipped: 0, removed: 0, indexError: null,
    git: { isRepo: true, branch: "main", head: "abc1234", dirty: true, behind: 2, ahead: 0,
      lastCommit: { hash: "abc1234", subject: "Fix login", author: "Sam", date: "2026-01-01T00:00:00Z" } },
  }],
  jobs: [{ id: "j1", projectId: "p1", kind: "audit", schedule: "daily 09:00", enabled: true, email: true,
    lastRunAt: null, lastStatus: "ok", lastDetail: "sync: updated; email: sent", nextRun: null }],
  reports: [{ id: "r1", projectId: "p1", kind: "audit", createdAt: "2026-01-01T09:00:00Z", summary: "12 files · 3 findings (1 high)", emailStatus: "sent" }],
  settings: { adminEmail: "admin@example.com", smtpHost: "mail.test", smtpPort: 587, smtpUser: "", smtpFrom: "",
    smtpStarttls: true, smtpPasswordSet: false, emailConfigured: true },
};

const renderDashboard = () => render(<FluentProvider theme={webLightTheme}><Dashboard /></FluentProvider>);

describe("Dashboard", () => {
  beforeEach(() => {
    vi.mocked(api.dashboard).mockResolvedValue(data);
    vi.mocked(api.dashboardRemote).mockResolvedValue({
      p1: {
        remote: { provider: "github", host: "github.com", owner: "acme", repo: "ezlinq", webUrl: "https://github.com/acme/ezlinq" },
        hosting: { provider: "github", api: true, openPrs: 4, openIssues: 7, ci: { name: "CI", status: "completed", conclusion: "success" } },
      },
    });
  });

  it("shows repo git state, schedules, reports and mail status", async () => {
    renderDashboard();
    expect(await screen.findByText("Fix login · Sam")).toBeInTheDocument();
    expect(screen.getByText("local changes")).toBeInTheDocument();
    expect(screen.getByText("2 new upstream")).toBeInTheDocument();
    expect(screen.getByText("daily 09:00")).toBeInTheDocument();
    expect(screen.getByText("12 files · 3 findings (1 high)")).toBeInTheDocument();
    expect(screen.getByText("emailed")).toBeInTheDocument();
    expect(screen.getByText(/SMTP password: not set/)).toBeInTheDocument();
    expect(screen.getByText("scheduler running in background")).toBeInTheDocument();
  });

  it("shows GitHub details and checks for upstream updates on demand", async () => {
    vi.mocked(api.checkRepo).mockResolvedValue({
      updates: { status: "updates", behind: 3, incoming: ["a1b2c3d Add login (Sam)"] },
      remote: null,
      hosting: null,
    });
    const user = userEvent.setup();
    renderDashboard();
    expect(await screen.findByText("acme/ezlinq")).toBeInTheDocument();
    expect(screen.getByText("4 open PRs")).toBeInTheDocument();
    expect(screen.getByText("CI success")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Check updates" }));
    expect(await screen.findByText("3 new upstream")).toBeInTheDocument();
    expect(screen.getByText(/a1b2c3d Add login/)).toBeInTheDocument();
  });

  it("warns that schedules only run while the app is open when the service is not installed", async () => {
    vi.mocked(api.dashboard).mockResolvedValue({ ...data, scheduler: { mode: "running" } });
    renderDashboard();
    expect(await screen.findByText(/install-background-service/)).toBeInTheDocument();
  });

  it("creates a schedule and starts an on-demand audit", async () => {
    vi.mocked(api.createJob).mockResolvedValue(data.jobs[0]);
    vi.mocked(api.generateReport).mockResolvedValue({ status: "running" });
    const user = userEvent.setup();
    renderDashboard();
    await screen.findByText("Fix login · Sam");

    await user.click(screen.getByRole("button", { name: "Add schedule" }));
    await waitFor(() => expect(api.createJob).toHaveBeenCalledWith(
      { projectId: "p1", kind: "report", schedule: "daily 09:00", email: true },
    ));

    await user.click(screen.getByRole("button", { name: "Audit now" }));
    expect(api.generateReport).toHaveBeenCalledWith("p1", "audit");
  });
});
