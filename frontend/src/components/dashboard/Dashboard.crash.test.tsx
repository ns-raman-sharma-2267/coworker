import { render, screen } from "@testing-library/react";
import { FluentProvider, webLightTheme } from "@fluentui/react-components";
import { describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { ViewBoundary } from "../ViewBoundary";
import { Dashboard, normalizeDashboard } from "./Dashboard";

vi.mock("../../api/client", () => ({
  api: { dashboard: vi.fn(), dashboardRemote: vi.fn(async () => ({})) },
}));

const wrap = (node: React.ReactNode) => render(<FluentProvider theme={webLightTheme}>{node}</FluentProvider>);

// What the API returned before the scheduler/mode work: no `scheduler`, `schedulerRunning` instead, repos without `git`.
const OLD_PAYLOAD = {
  repos: [{ id: "p", name: "legacy", path: "/legacy", indexStatus: "indexed", indexed: 1, skipped: 0, removed: 0, indexError: null }],
  jobs: [],
  reports: [],
  settings: { adminEmail: "" },
  schedulerRunning: true,
};

describe("dashboard resilience", () => {
  it("normalizes a payload from an older backend instead of throwing", () => {
    const { data, stale } = normalizeDashboard(OLD_PAYLOAD as never);
    expect(stale).toBe(true);
    expect(data.scheduler.mode).toBe("running");
    expect(data.repos[0].git).toEqual({ isRepo: false });
    expect(data.settings.smtpPort).toBe(587);
    expect(normalizeDashboard({} as never).data.repos).toEqual([]);
  });

  it("renders an old backend's payload and tells the user to restart", async () => {
    vi.mocked(api.dashboard).mockResolvedValue(OLD_PAYLOAD as never);
    wrap(<Dashboard />);
    expect((await screen.findAllByText("legacy")).length).toBeGreaterThan(0);
    expect(screen.getByText(/older than this screen/)).toBeInTheDocument();
  });

  it("contains a crashing view instead of blanking the app", () => {
    const Boom = () => {
      throw new Error("kaboom detail");
    };
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    wrap(<ViewBoundary label="dashboard"><Boom /></ViewBoundary>);
    expect(screen.getByText("The dashboard hit a problem")).toBeInTheDocument();
    expect(screen.getByText("kaboom detail")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
