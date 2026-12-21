export function formatDuration(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(2, "0");
  const ss = String(sec).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${m}:${ss}`;
}

const FILE_VERB: Record<string, string> = { created: "Created", modified: "Edited", deleted: "Deleted", moved: "Moved" };

export function describeEvent(kind: string, payload: Record<string, unknown>): string {
  if (payload.blocked) return "Sensitive file (not recorded)";
  const text = typeof payload.text === "string" ? payload.text : "";
  const command = typeof payload.command === "string" ? payload.command : "";
  switch (kind) {
    case "chat_message":
      return `Asked Coworker: ${text}`;
    case "terminal_command":
      return `Ran command: ${command}`;
    case "note":
      return `Note: ${text}`;
    case "file_changed":
      return `${FILE_VERB[String(payload.change)] ?? "Changed"} ${payload.path}${payload.project ? ` (${payload.project})` : ""}`;
    case "git_commit":
      return `Git commit: ${payload.detail || "(no message)"}${payload.project ? ` (${payload.project})` : ""}`;
    case "git_checkout":
      return `Git checkout: ${payload.detail || ""}`;
    case "git_pull":
      return `Git pull/merge: ${payload.detail || ""}`;
    case "git_rebase":
    case "git_reset":
    case "git_clone":
    case "git_other":
      return `Git ${payload.action}: ${payload.detail || ""}`;
    case "app_switch":
      return `Switched to ${payload.app} (${payload.category})`;
    case "went_idle":
      return "Stepped away (idle)";
    case "back_from_idle":
      return "Came back";
    case "project_opened":
      return `Opened project ${payload.name}`;
    case "view_opened":
      return `Opened ${payload.name}`;
    default:
      return text || command || kind;
  }
}
