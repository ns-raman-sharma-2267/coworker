import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import App from "./App";
import { api } from "./api/client";

vi.mock("./api/client", () => ({
  api: {
    projects: vi.fn(),
    pickFolder: vi.fn(),
    registerProject: vi.fn(),
    startIndex: vi.fn(),
    indexStatus: vi.fn(),
    chats: vi.fn(),
    createChat: vi.fn(),
    messages: vi.fn(),
    sendMessage: vi.fn(),
    reviewProject: vi.fn(),
    agents: vi.fn().mockResolvedValue([]),
    warmAgents: vi.fn().mockResolvedValue({ status: "indexing" }),
    createAgent: vi.fn(),
    deleteAgent: vi.fn(),
  },
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  window.history.replaceState({}, "", "/");
});

describe("Coworker project workspace", () => {
  it("shows a clear empty state and does not invent a default project", async () => {
    vi.mocked(api.projects).mockResolvedValue([]);

    render(<App />);

    expect(await screen.findByText("Start with a folder you choose")).toBeInTheDocument();
    expect(screen.getByText("No folders registered yet.")).toBeInTheDocument();
    expect(api.registerProject).not.toHaveBeenCalled();
  });

  it("registers only the folder returned by the folder picker", async () => {
    const user = userEvent.setup();
    vi.mocked(api.projects)
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([{
        id: "p-1",
        name: "notes",
        path: "C:/work/notes",
        indexStatus: "needs_indexing",
        indexed: 0,
        skipped: 0,
        removed: 0,
        indexError: null,
      }]);
    vi.mocked(api.pickFolder).mockResolvedValue("C:/work/notes");
    vi.mocked(api.registerProject).mockResolvedValue({
      id: "p-1",
      name: "notes",
      path: "C:/work/notes",
      indexStatus: "needs_indexing",
      indexed: 0,
      skipped: 0,
      removed: 0,
      indexError: null,
    });
    vi.mocked(api.startIndex).mockResolvedValue({ jobId: "job-1", status: "indexing" });
    vi.mocked(api.chats).mockResolvedValue([]);
    vi.mocked(api.messages).mockResolvedValue([]);
    vi.mocked(api.createChat).mockResolvedValue({
      id: "c-1",
      project_id: "p-1",
      title: "New chat",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    });

    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Choose a folder" }));

    await waitFor(() => {
      expect(api.registerProject).toHaveBeenCalledWith("notes", "C:/work/notes");
      expect(api.startIndex).toHaveBeenCalledWith("p-1");
    });
    expect(await screen.findAllByText("C:/work/notes")).not.toHaveLength(0);
  });

  it("automatically starts indexing a previously registered project before chat", async () => {
    window.history.replaceState({}, "", "/projects/p-1");
    vi.mocked(api.projects).mockResolvedValue([{
      id: "p-1",
      name: "notes",
      path: "C:/work/notes",
      indexStatus: "needs_indexing",
      indexed: 0,
      skipped: 0,
      removed: 0,
      indexError: null,
    }]);
    vi.mocked(api.chats).mockResolvedValue([]);
    vi.mocked(api.messages).mockResolvedValue([]);
    vi.mocked(api.createChat).mockResolvedValue({
      id: "c-1",
      project_id: "p-1",
      title: "New chat",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    });
    vi.mocked(api.startIndex).mockResolvedValue({ jobId: "job-1", status: "indexing" });

    render(<App />);

    expect(await screen.findByText("Prepare this project to chat")).toBeInTheDocument();
    await waitFor(() => expect(api.startIndex).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("textbox", { name: "Question" })).toBeEnabled();
  });

  it("renders a sent answer and its citations without crashing", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/projects/p-1");
    vi.mocked(api.projects).mockResolvedValue([{
      id: "p-1",
      name: "notes",
      path: "C:/work/notes",
      indexStatus: "indexed",
      indexed: 1,
      skipped: 0,
      removed: 0,
      indexError: null,
    }]);
    vi.mocked(api.chats).mockResolvedValue([{
      id: "c-1",
      project_id: "p-1",
      title: "Notes chat",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    }]);
    vi.mocked(api.messages).mockResolvedValue([]);
    vi.mocked(api.sendMessage).mockResolvedValue({
      answer: "The project uses SQLite [1].",
      sources: [{ path: "C:/work/notes/README.md", citation: 1 }],
      message: {
        id: "m-1",
        role: "assistant",
        content: "The project uses SQLite [1].",
        sources: [{ path: "C:/work/notes/README.md", citation: 1 }],
        createdAt: "2026-01-01T00:00:00Z",
      },
      projectContext: {
        id: "p-1",
        name: "notes",
        registeredPath: "C:/work/notes",
        indexStatus: "indexed",
      },
    });

    render(<App />);
    const input = await screen.findByRole("textbox", { name: "Question" });
    await user.type(input, "Which database?");
    await user.click(screen.getByRole("button", { name: "Send" }));

    expect(await screen.findByText("The project uses SQLite [1].")).toBeInTheDocument();
    expect(screen.getByText("C:/work/notes/README.md")).toBeInTheDocument();
  });

  it("keeps chat failures visible while another project is indexing", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/projects/p-1");
    vi.mocked(api.projects).mockResolvedValue([
      {
        id: "p-1",
        name: "notes",
        path: "C:/work/notes",
        indexStatus: "indexed",
        indexed: 1,
        skipped: 0,
        removed: 0,
        indexError: null,
      },
      {
        id: "p-2",
        name: "other",
        path: "C:/work/other",
        indexStatus: "indexing",
        indexed: 0,
        skipped: 0,
        removed: 0,
        indexError: null,
      },
    ]);
    vi.mocked(api.chats).mockResolvedValue([{
      id: "c-1",
      project_id: "p-1",
      title: "Notes chat",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    }]);
    vi.mocked(api.messages).mockResolvedValue([]);
    vi.mocked(api.sendMessage).mockRejectedValue(
      new Error("Copilot CLI failed to answer."),
    );

    render(<App />);

    const input = await screen.findByRole("textbox", { name: "Question" });
    await user.type(input, "Summarize this project");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Copilot CLI failed to answer.",
    );
    expect(input).toHaveValue("Summarize this project");
    await waitFor(
      () => expect(api.projects).toHaveBeenCalledTimes(2),
      { timeout: 3500 },
    );
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Copilot CLI failed to answer.",
    );
  });

  it("runs local review agents on the selected project", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/projects/p-1");
    vi.mocked(api.projects).mockResolvedValue([{
      id: "p-1",
      name: "notes",
      path: "C:/work/notes",
      indexStatus: "indexed",
      indexed: 1,
      skipped: 0,
      removed: 0,
      indexError: null,
    }]);
    vi.mocked(api.chats).mockResolvedValue([]);
    vi.mocked(api.createChat).mockResolvedValue({
      id: "c-1",
      project_id: "p-1",
      title: "New chat",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    });
    vi.mocked(api.messages).mockResolvedValue([]);
    vi.mocked(api.reviewProject).mockResolvedValue({
      projectName: "notes",
      scope: "Read-only local scan.",
      filesScanned: 3,
      fileTypes: { ".ts": 3 },
      scanWarnings: [],
      agentReviews: [{
        id: "anomalies",
        name: "Anomaly Agent",
        content: "Check `src/a.ts:10`.",
      }],
      agents: [{
        id: "anomalies",
        name: "Anomaly Agent",
        summary: "Found a circular dependency.",
        findings: [{
          severity: "medium",
          title: "Circular module dependency",
          detail: "src/a.ts -> src/b.ts -> src/a.ts",
          path: "src/a.ts",
        }],
      }],
    });

    render(<App />);
    await user.click(await screen.findByRole("button", { name: "Review with agents" }));

    expect(await screen.findByText("3 files reviewed")).toBeInTheDocument();
    expect(screen.getAllByText("Anomaly Agent")).toHaveLength(2);
    expect(screen.getByText("src/a.ts -> src/b.ts -> src/a.ts")).toBeInTheDocument();
    expect(api.reviewProject).toHaveBeenCalledWith("p-1");
  });
});
