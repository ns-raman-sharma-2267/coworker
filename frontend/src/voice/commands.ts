export type VoiceCommand =
  | { type: "send" }
  | { type: "clear" }
  | { type: "newChat" }
  | { type: "back" }
  | { type: "dashboard" }
  | { type: "index" }
  | { type: "openProject"; query: string }
  | { type: "agentMode"; on: boolean }
  | { type: "useAgent"; query: string }
  | { type: "defaultAgent" }
  | { type: "readLast" }
  | { type: "stopReading" }
  | { type: "stopListening" }
  | { type: "theme"; mode: "dark" | "light" | "toggle" }
  | { type: "help" };

export function normalize(text: string) {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

const SIMPLE: [RegExp, VoiceCommand][] = [
  [/^(send|send it|send message|submit|send question)$/, { type: "send" }],
  [/^(clear|clear message|clear text|clear input|scratch that|start over)$/, { type: "clear" }],
  [/^(new chat|start new chat|start a new chat|create chat|create a new chat)$/, { type: "newChat" }],
  [/^(open dashboard|dashboard|show dashboard|go to dashboard|show the dashboard)$/, { type: "dashboard" }],
  [/^(go back|back|go home|home|projects|show projects|show my projects)$/, { type: "back" }],
  [/^(index project|index this project|refresh index|reindex|re index)$/, { type: "index" }],
  [/^(default agent|no agent|use default agent|use no agent|plain coworker)$/, { type: "defaultAgent" }],
  [/^(read last reply|read that|read it|read aloud|read the reply|read last message)$/, { type: "readLast" }],
  [/^(stop reading|stop speaking|be quiet|quiet|silence|stop talking)$/, { type: "stopReading" }],
  [/^(stop listening|mute|stop voice|voice off|turn off voice)$/, { type: "stopListening" }],
  [/^(enable|turn on|switch on|start) agent mode$|^agent mode on$/, { type: "agentMode", on: true }],
  [/^(disable|turn off|switch off|stop) agent mode$|^agent mode off$/, { type: "agentMode", on: false }],
  [/^(dark mode|switch to dark mode|go dark|dark theme)$/, { type: "theme", mode: "dark" }],
  [/^(light mode|switch to light mode|go light|light theme)$/, { type: "theme", mode: "light" }],
  [/^(toggle theme|change theme|switch theme)$/, { type: "theme", mode: "toggle" }],
  [/^(help|voice help|what can i say|voice commands)$/, { type: "help" }],
];

const WITH_ARG: [RegExp, (arg: string) => VoiceCommand][] = [
  [/^(?:open|select|switch to|go to) project (.+)$/, (query) => ({ type: "openProject", query })],
  [/^(?:use|select|switch to|choose) agent (.+)$/, (query) => ({ type: "useAgent", query })],
];

/** Only whole-utterance matches count, so ordinary dictation never triggers an action. */
export function parseCommand(transcript: string): VoiceCommand | null {
  const text = normalize(transcript).replace(/^(?:hey |ok |okay )?coworker /, "");
  for (const [pattern, command] of SIMPLE) {
    if (pattern.test(text)) return command;
  }
  for (const [pattern, build] of WITH_ARG) {
    const match = pattern.exec(text);
    if (match) return build(match[1]);
  }
  return null;
}

/** Best fuzzy match of a spoken name against candidate names. */
export function matchByName<T>(items: T[], getName: (item: T) => string, query: string): T | null {
  const q = normalize(query);
  if (!q) return null;
  const scored = items
    .map((item) => ({ item, name: normalize(getName(item)) }))
    .map(({ item, name }) => {
      if (name === q) return { item, score: 3 };
      if (name.startsWith(q)) return { item, score: 2 };
      if (name.includes(q) || q.includes(name)) return { item, score: 1 };
      return { item, score: 0 };
    })
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score);
  return scored[0]?.item ?? null;
}

export const HELP_TEXT =
  "Say: send · clear · new chat · go back · dashboard · open project <name> · use agent <name> · " +
  "agent mode on/off · read that · stop reading · index project · dark mode · light mode · stop listening. " +
  "Anything else is typed into the message box.";
