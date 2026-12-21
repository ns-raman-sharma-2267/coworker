import { describe, expect, it } from "vitest";
import { matchByName, parseCommand } from "./commands";

describe("parseCommand", () => {
  it("recognises whole-utterance commands", () => {
    expect(parseCommand("Send.")).toEqual({ type: "send" });
    expect(parseCommand("Hey Coworker, new chat")).toEqual({ type: "newChat" });
    expect(parseCommand("agent mode on")).toEqual({ type: "agentMode", on: true });
    expect(parseCommand("Turn off agent mode")).toEqual({ type: "agentMode", on: false });
    expect(parseCommand("dark mode")).toEqual({ type: "theme", mode: "dark" });
  });

  it("extracts names from commands with arguments", () => {
    expect(parseCommand("open project ai workspace")).toEqual({ type: "openProject", query: "ai workspace" });
    expect(parseCommand("use agent code review")).toEqual({ type: "useAgent", query: "code review" });
  });

  it("leaves ordinary dictation alone", () => {
    expect(parseCommand("please send the report to the team")).toBeNull();
    expect(parseCommand("how does indexing work")).toBeNull();
  });
});

describe("matchByName", () => {
  const items = [{ name: "ai-workspace" }, { name: "ezlinq-backend" }];
  it("matches spoken names loosely", () => {
    expect(matchByName(items, (i) => i.name, "ai workspace")?.name).toBe("ai-workspace");
    expect(matchByName(items, (i) => i.name, "easy")).toBeNull();
    expect(matchByName(items, (i) => i.name, "ezlinq")?.name).toBe("ezlinq-backend");
  });
});
