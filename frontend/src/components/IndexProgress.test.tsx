import { render, screen } from "@testing-library/react";
import { FluentProvider, webLightTheme } from "@fluentui/react-components";
import { describe, expect, it, vi } from "vitest";
import type { Project } from "../api/types";
import { IndexingNotice } from "./chat/IndexingNotice";
import { formatEta, IndexProgress, percent } from "./IndexProgress";

const started = "2026-01-01T00:00:00Z";
const at = (seconds: number) => new Date(started).getTime() + seconds * 1000;

describe("indexing progress", () => {
  it("computes percent and a sensible ETA from throughput", () => {
    const progress = { done: 100, total: 400, file: "D:/p/src/a.ts", startedAt: started };
    expect(percent(progress)).toBe(25);
    expect(formatEta(progress, at(100))).toBe("about 5 min left"); // 1 file/s, 300 files to go
    expect(formatEta({ ...progress, done: 390 }, at(390))).toBe("under a minute left");
    expect(formatEta({ ...progress, done: 1 }, at(1))).toBeNull(); // too early to guess
    expect(formatEta({ ...progress, done: 400 }, at(400))).toBeNull();
    expect(percent(undefined)).toBe(0);
  });

  it("renders a determinate bar with file counts, and an indeterminate one while scanning", () => {
    const { rerender } = render(<IndexProgress progress={{ done: 50, total: 200, file: "C:\\p\\main.py", startedAt: null }} />);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
    expect(screen.getByText("50 / 200 files · 25%")).toBeInTheDocument();
    expect(screen.getByText("main.py")).toBeInTheDocument();

    rerender(<IndexProgress progress={{ done: 0, total: 0, file: null, startedAt: null }} />);
    expect(screen.getByText("Scanning folder…")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  });
});

describe("IndexingNotice", () => {
  const base: Project = {
    id: "p", name: "n", path: "/n", indexStatus: "indexing", indexed: 0, skipped: 0, removed: 0, indexError: null,
    progress: { done: 10, total: 40, file: null, startedAt: null },
  };
  const renderNotice = (project: Project, onIndex = vi.fn()) =>
    render(<FluentProvider theme={webLightTheme}><IndexingNotice project={project} onIndex={onIndex} /></FluentProvider>);

  it("shows live progress while indexing", () => {
    renderNotice(base);
    expect(screen.getByText("10 / 40 files · 25%")).toBeInTheDocument();
  });

  it("offers Resume for an interrupted run and says nothing is re-read", () => {
    const onIndex = vi.fn();
    renderNotice({ ...base, indexStatus: "interrupted" }, onIndex);
    expect(screen.getByText(/nothing is re-read/)).toBeInTheDocument();
    screen.getByRole("button", { name: "Resume indexing" }).click();
    expect(onIndex).toHaveBeenCalled();
  });

  it("renders nothing once indexed", () => {
    renderNotice({ ...base, indexStatus: "indexed" });
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText(/project ready|paused|attention/i)).toBeNull();
  });
});
