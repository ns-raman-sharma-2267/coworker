import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FluentProvider, webLightTheme } from "@fluentui/react-components";
import type { ActivitySession } from "../api/types";
import { api } from "../api/client";
import { describeEvent, formatDuration } from "./format";
import { Widget } from "./Widget";

vi.mock("../api/client", () => ({
  api: {
    activity: {
      current: vi.fn(),
      flags: vi.fn(),
      start: vi.fn(),
      pause: vi.fn(),
      resume: vi.fn(),
      stop: vi.fn(),
      save: vi.fn(),
      deleteSession: vi.fn(),
      note: vi.fn(),
      setFlags: vi.fn(),
    },
  },
}));

const base: ActivitySession = {
  id: "s1", label: "morning", status: "recording", projectId: null,
  startedAt: new Date().toISOString(), endedAt: null, durationSeconds: 65, eventCount: 3, autoStopped: false,
};
const activity = api.activity as unknown as Record<string, ReturnType<typeof vi.fn>>;

function renderWidget() {
  return render(<FluentProvider theme={webLightTheme}><Widget /></FluentProvider>);
}

describe("format", () => {
  it("formats durations", () => {
    expect(formatDuration(65)).toBe("1:05");
    expect(formatDuration(3725)).toBe("1:02:05");
    expect(formatDuration(-4)).toBe("0:00");
  });

  it("describes events and hides blocked ones", () => {
    expect(describeEvent("terminal_command", { command: "npm test" })).toBe("Ran command: npm test");
    expect(describeEvent("anything", { blocked: true })).toMatch(/not recorded/);
  });
});

describe("Widget", () => {
  beforeEach(() => {
    Object.values(activity).forEach((fn) => fn.mockReset());
    activity.flags.mockResolvedValue([{ key: "voice.tts", label: "", description: "", enabled: false, available: true }]);
  });

  it("starts a recording with the typed name", async () => {
    activity.current.mockResolvedValue(null);
    activity.start.mockResolvedValue(base);
    renderWidget();
    await userEvent.type(await screen.findByLabelText("Work name"), "morning");
    await userEvent.click(screen.getByLabelText("Start recording"));
    await waitFor(() => expect(activity.start).toHaveBeenCalledWith("morning"));
  });

  it("shows that it is recording, with a pause control", async () => {
    activity.current.mockResolvedValue(base);
    renderWidget();
    expect(await screen.findByText(/Recording/)).toBeInTheDocument();
    expect(screen.getByLabelText("Pause recording")).toBeInTheDocument();
  });

  it("offers save and discard after stop, with the auto-stop notice", async () => {
    activity.current.mockResolvedValue({ ...base, status: "review", autoStopped: true });
    activity.save.mockResolvedValue({ ...base, status: "saved" });
    renderWidget();
    expect(await screen.findByText(/long idle gap/)).toBeInTheDocument();
    await userEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(activity.save).toHaveBeenCalledWith("s1", "morning"));
  });

  it("discard deletes the session", async () => {
    activity.current.mockResolvedValue({ ...base, status: "review" });
    activity.deleteSession.mockResolvedValue({ ok: true });
    renderWidget();
    await userEvent.click(await screen.findByText("Discard"));
    await waitFor(() => expect(activity.deleteSession).toHaveBeenCalledWith("s1"));
  });
});
