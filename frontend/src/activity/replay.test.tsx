import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FluentProvider, webLightTheme } from "@fluentui/react-components";
import type { ReplayPlan, ReplayStep } from "../api/types";
import { api } from "../api/client";
import { ReplayPanel } from "./ReplayPanel";

vi.mock("../api/client", () => ({
  api: {
    activity: { replayPlan: vi.fn(), replayLog: vi.fn() },
    runCommand: vi.fn(),
    createChat: vi.fn(),
    sendMessage: vi.fn(),
  },
}));

const mocked = api as unknown as {
  activity: { replayPlan: ReturnType<typeof vi.fn>; replayLog: ReturnType<typeof vi.fn> };
  runCommand: ReturnType<typeof vi.fn>;
  createChat: ReturnType<typeof vi.fn>;
  sendMessage: ReturnType<typeof vi.fn>;
};

function step(id: string, kind: ReplayStep["kind"], text: string, verdict: ReplayStep["verdict"] = null, reason = ""): ReplayStep {
  return { eventId: id, ts: "", kind, text, projectId: "p1", projectName: "proj", verdict, reason };
}

function plan(steps: ReplayStep[]): ReplayPlan {
  const runnable = steps.filter((s) => (s.kind === "command" && s.verdict !== "deny") || s.kind === "ask").length;
  return { sessionId: "s1", label: "morning", steps, runnable };
}

function renderPanel() {
  return render(<FluentProvider theme={webLightTheme}><ReplayPanel sessionId="s1" onClose={() => undefined} /></FluentProvider>);
}

const ok = async (_p: string, _c: string, _confirmed: boolean, onEvent: (e: never) => void) => {
  (onEvent as (e: unknown) => void)({ kind: "output", text: "hello\n" });
  (onEvent as (e: unknown) => void)({ kind: "exit", exitCode: 0, timedOut: false, truncated: false, durationMs: 1 });
  return "ran" as const;
};

describe("ReplayPanel", () => {
  beforeEach(() => {
    mocked.activity.replayPlan.mockReset();
    mocked.activity.replayLog.mockReset().mockResolvedValue({ ok: true });
    mocked.runCommand.mockReset();
    mocked.createChat.mockReset();
    mocked.sendMessage.mockReset();
  });

  it("runs allowed commands and a question, and skips what cannot be repeated", async () => {
    mocked.activity.replayPlan.mockResolvedValue(plan([
      step("1", "command", "echo hi", "allow"),
      step("2", "skip", "edited a.py", null, "File edits cannot be repeated automatically yet."),
      step("3", "ask", "what changed?"),
    ]));
    mocked.runCommand.mockImplementation(ok);
    mocked.createChat.mockResolvedValue({ id: "c1" });
    mocked.sendMessage.mockResolvedValue({ answer: "Two files." });
    renderPanel();
    await userEvent.click(await screen.findByText("Run replay"));
    expect(await screen.findByText(/Finished\. 2 ran, 0 failed, 1 skipped\./)).toBeInTheDocument();
    expect(mocked.runCommand).toHaveBeenCalledWith("p1", "echo hi", false, expect.any(Function));
    expect(mocked.sendMessage).toHaveBeenCalledWith("p1", "c1", "what changed?");
    expect(mocked.activity.replayLog).toHaveBeenCalledWith("s1", { ran: 2, failed: 0, skipped: 1, stopped: false });
  });

  it("asks for approval, and runs the command only after it is given", async () => {
    mocked.activity.replayPlan.mockResolvedValue(plan([step("1", "command", "npm test", "ask")]));
    mocked.runCommand.mockImplementation(async (p, c, confirmed, onEvent) => (confirmed ? ok(p, c, confirmed, onEvent) : "confirm"));
    renderPanel();
    await userEvent.click(await screen.findByText("Run replay"));
    await userEvent.click(await screen.findByText("Run it"));
    expect(await screen.findByText(/Finished\. 1 ran/)).toBeInTheDocument();
    expect(mocked.runCommand).toHaveBeenNthCalledWith(2, "p1", "npm test", true, expect.any(Function));
  });

  it("skipping an approval does not run the command", async () => {
    mocked.activity.replayPlan.mockResolvedValue(plan([step("1", "command", "npm test", "ask")]));
    mocked.runCommand.mockResolvedValue("confirm");
    renderPanel();
    await userEvent.click(await screen.findByText("Run replay"));
    await userEvent.click(await screen.findByText("Skip"));
    expect(await screen.findByText(/0 ran, 0 failed, 1 skipped/)).toBeInTheDocument();
    expect(mocked.runCommand).toHaveBeenCalledTimes(1);
  });

  it("stops at the first failing command", async () => {
    mocked.activity.replayPlan.mockResolvedValue(plan([
      step("1", "command", "false", "allow"),
      step("2", "command", "echo never", "allow"),
    ]));
    mocked.runCommand.mockImplementation(async (_p, _c, _k, onEvent) => {
      onEvent({ kind: "exit", exitCode: 1, timedOut: false, truncated: false, durationMs: 1 });
      return "ran";
    });
    renderPanel();
    await userEvent.click(await screen.findByText("Run replay"));
    expect(await screen.findByText(/Stopped\. 0 ran, 1 failed/)).toBeInTheDocument();
    expect(mocked.runCommand).toHaveBeenCalledTimes(1);
  });

  it("never runs a blocked command and says so when nothing is runnable", async () => {
    mocked.activity.replayPlan.mockResolvedValue(plan([step("1", "command", "rm -rf /", "deny", "blocked")]));
    renderPanel();
    expect(await screen.findByText(/Nothing in this session can be repeated/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Run replay").closest("button")).toBeDisabled());
    expect(mocked.runCommand).not.toHaveBeenCalled();
  });
});
