import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api } from "./api/client";
import type { AgentActivity, AgentDefinition, Chat, Message, Project } from "./api/types";
import { AppShell } from "./components/AppShell";
import { AgentPicker, TEAM_ID } from "./components/chat/AgentPicker";
import { Dashboard } from "./components/dashboard/Dashboard";
import { ActivityView } from "./activity/ActivityView";
import { ViewBoundary } from "./components/ViewBoundary";
import { VoiceControl } from "./components/VoiceControl";
import { useThemeMode } from "./theme";
import { HELP_TEXT, matchByName, parseCommand } from "./voice/commands";
import { speak, stopSpeaking, useSpeechRecognition } from "./voice/useSpeechRecognition";
import { ErrorBanner } from "./components/ErrorBanner";
import { ProjectChat } from "./components/ProjectChat";
import { ProjectHome } from "./components/ProjectHome";
import { ProjectSidebar } from "./components/ProjectSidebar";

function routeProjectId() {
  const match = window.location.pathname.match(/^\/projects\/([^/]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

function setProjectRoute(projectId: string | null) {
  window.history.pushState(
    {},
    "",
    projectId ? `/projects/${encodeURIComponent(projectId)}` : "/",
  );
}

function errorMessage(reason: unknown, fallback: string) {
  return reason instanceof Error ? reason.message : fallback;
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(routeProjectId);
  const [chats, setChats] = useState<Chat[]>([]);
  const [selectedChatId, setSelectedChatId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [loadingProjects, setLoadingProjects] = useState(true);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [sending, setSending] = useState(false);
  const [agentMode, setAgentMode] = useState(false);
  const [agentLibrary, setAgentLibrary] = useState<AgentDefinition[]>([]);
  const [agentId, setAgentId] = useState("");
  const [view, setView] = useState<"projects" | "dashboard" | "activity">("projects");
  const [speakReplies, setSpeakReplies] = useState(false);
  const [voiceFeedback, setVoiceFeedback] = useState<string | null>(null);
  const [voiceHelp, setVoiceHelp] = useState(false);
  const feedbackTimer = useRef<number | undefined>(undefined);
  const voiceHandler = useRef<(text: string) => void>(() => undefined);
  const voice = useSpeechRecognition((text) => voiceHandler.current(text));
  const theme = useThemeMode();
  const [activity, setActivity] = useState<AgentActivity[]>([]);
  const [liveText, setLiveText] = useState("");
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const autoIndexRequests = useRef(new Set<string>());
  const messageListRef = useRef<HTMLDivElement>(null);

  const selectedProject = useMemo(
    () => projects.find((project) => project.id === selectedId) ?? null,
    [projects, selectedId],
  );

  const refreshProjects = useCallback(async () => {
    try {
      setProjects(await api.projects());
    } catch (reason) {
      setError(errorMessage(reason, "Could not load registered projects."));
    } finally {
      setLoadingProjects(false);
    }
  }, []);

  useEffect(() => {
    api.agents().then(setAgentLibrary).catch(() => setAgentLibrary([]));
    void api.warmAgents().catch(() => undefined);
  }, []);

  useEffect(() => {
    void refreshProjects();
    const onPopState = () => setSelectedId(routeProjectId());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [refreshProjects]);

  useEffect(() => {
    if (!projects.some((project) => project.indexStatus === "indexing")) return;
    const timer = window.setInterval(() => void refreshProjects(), 1800);
    return () => window.clearInterval(timer);
  }, [projects, refreshProjects]);

  useEffect(() => {
    if (
      !loadingProjects
      && selectedId
      && !projects.some((project) => project.id === selectedId)
    ) {
      setSelectedId(null);
      setProjectRoute(null);
    }
  }, [loadingProjects, projects, selectedId]);

  useEffect(() => {
    if (
      (selectedProject?.indexStatus !== "needs_indexing" && selectedProject?.indexStatus !== "interrupted")
      || autoIndexRequests.current.has(selectedProject.id)
    ) return;
    autoIndexRequests.current.add(selectedProject.id);
    void indexProject(selectedProject);
  }, [selectedProject]);

  useEffect(() => {
    if (messageListRef.current) {
      messageListRef.current.scrollTop = messageListRef.current.scrollHeight;
    }
  }, [messages, sending]);

  useEffect(() => {
    if (!selectedId) {
      setChats([]);
      setSelectedChatId(null);
      setMessages([]);
      return;
    }

    let active = true;
    setChats([]);
    setSelectedChatId(null);
    setMessages([]);
    setLoadingMessages(true);
    api.chats(selectedId)
      .then(async (existingChats) => {
        if (!active) return;
        const availableChats = existingChats.length > 0
          ? existingChats
          : [await api.createChat(selectedId)];
        if (!active) return;
        setChats(availableChats);
        setSelectedChatId(availableChats[0]?.id ?? null);
      })
      .catch((reason: unknown) => setError(errorMessage(reason, "Could not load chats.")))
      .finally(() => {
        if (active) setLoadingMessages(false);
      });

    return () => {
      active = false;
    };
  }, [selectedId]);

  useEffect(() => {
    if (!selectedId || !selectedChatId) {
      setMessages([]);
      return;
    }

    let active = true;
    setLoadingMessages(true);
    api.messages(selectedId, selectedChatId)
      .then((result) => {
        if (active) setMessages(result);
      })
      .catch((reason: unknown) => setError(errorMessage(reason, "Could not load conversation.")))
      .finally(() => {
        if (active) setLoadingMessages(false);
      });

    return () => {
      active = false;
    };
  }, [selectedId, selectedChatId]);

  function selectProject(project: Project) {
    try {
      // Only recorded if a Teach-mode session is running; never allowed to get in the way of navigation.
      void api.activity.event("project_opened", project.name, project.id).catch(() => undefined);
    } catch {
      // ignore
    }
    setView("projects");
    setSelectedId(project.id);
    setProjectRoute(project.id);
  }

  async function addProject() {
    setAdding(true);
    setError(null);
    try {
      const path = await api.pickFolder();
      if (!path) return;
      const name = path.split(/[\\/]/).filter(Boolean).pop() ?? "Local project";
      const project = await api.registerProject(name, path);
      setProjects((current) => [...current, project]);
      autoIndexRequests.current.add(project.id);
      selectProject(project);
      await api.startIndex(project.id);
      await refreshProjects();
    } catch (reason) {
      setError(errorMessage(reason, "Could not add that folder."));
    } finally {
      setAdding(false);
    }
  }

  async function indexProject(project: Project) {
    autoIndexRequests.current.add(project.id);
    try {
      setError(null);
      await api.startIndex(project.id);
      await refreshProjects();
    } catch (reason) {
      setError(errorMessage(reason, "Could not start indexing."));
    }
  }

  async function createChat() {
    if (!selectedId) return;
    try {
      const chat = await api.createChat(selectedId);
      setChats((current) => [chat, ...current]);
      setSelectedChatId(chat.id);
      setMessages([]);
      setError(null);
    } catch (reason) {
      setError(errorMessage(reason, "Could not create a chat."));
    }
  }

  async function sendQuestion(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (
      !selectedId
      || !selectedChatId
      || !question.trim()
      || sending
    ) return;

    const content = question.trim();
    const chatId = selectedChatId;
    const projectId = selectedId;
    const optimistic: Message = {
      id: `pending-${Date.now()}`,
      role: "user",
      content,
      sources: [],
      createdAt: new Date().toISOString(),
    };
    setQuestion("");
    setSending(true);
    setError(null);
    setMessages((current) => [...current, optimistic]);

    if (agentId === TEAM_ID) {
      try {
        const result = await api.teamMessage(projectId, chatId, content);
        setMessages(await api.messages(projectId, chatId));
        setChats(await api.chats(projectId));
        if (speakReplies) speak(result.answer);
      } catch (reason) {
        setMessages((current) => current.filter((message) => message.id !== optimistic.id));
        setQuestion(content);
        setError(errorMessage(reason, "The agent team could not answer."));
      } finally {
        setSending(false);
      }
      return;
    }

    if (agentMode && (selectedProject?.mode ?? "read") !== "read") {
      setActivity([]);
      setLiveText("");
      try {
        let failure: string | null = null;
        await api.agentMessage(projectId, chatId, content, (agentEvent) => {
          if (agentEvent.kind === "tool") {
            setActivity((current) => [...current, { tool: agentEvent.tool, target: agentEvent.target }]);
          } else if (agentEvent.kind === "text") {
            setLiveText((current) => current + agentEvent.text);
          } else if (agentEvent.kind === "error") {
            failure = agentEvent.message;
          }
        }, agentId);
        if (failure) throw new Error(failure);
        const refreshed = await api.messages(projectId, chatId);
        setMessages(refreshed);
        setChats(await api.chats(projectId));
        const reply = refreshed[refreshed.length - 1];
        if (speakReplies && reply?.role === "assistant") speak(reply.content);
      } catch (reason) {
        setError(errorMessage(reason, "The agent run failed."));
        setMessages(await api.messages(projectId, chatId).catch(() => []));
      } finally {
        setSending(false);
        setLiveText("");
      }
      return;
    }

    try {
      const result = await api.sendMessage(projectId, chatId, content, agentId);
      setMessages((current) => [
        ...current.filter((message) => message.id !== optimistic.id),
        optimistic,
        result.message,
      ]);
      setChats((current) => current.map((chat) => (
        chat.id === chatId && chat.title === "New chat"
          ? { ...chat, title: content.slice(0, 57) + (content.length > 57 ? "…" : "") }
          : chat
      )));
      if (speakReplies) speak(result.answer);
      await refreshProjects();
    } catch (reason) {
      setMessages((current) => current.filter((message) => message.id !== optimistic.id));
      setQuestion(content);
      setError(errorMessage(reason, "Could not generate an answer."));
    } finally {
      setSending(false);
    }
  }

  function flash(text: string, ms = 4000) {
    setVoiceFeedback(text);
    if (feedbackTimer.current) window.clearTimeout(feedbackTimer.current);
    feedbackTimer.current = window.setTimeout(() => setVoiceFeedback(null), ms);
  }

  function runVoice(transcript: string) {
    const command = parseCommand(transcript);
    if (!command) {
      if (!selectedId || !selectedChatId) {
        flash(`Heard “${transcript}” — open a chat to dictate`);
      } else if (!sending) {
        setQuestion((current) => (current ? `${current} ${transcript}` : transcript));
      }
      return;
    }
    switch (command.type) {
      case "send":
        if (question.trim() && selectedChatId) void sendQuestion();
        else flash("Nothing to send");
        break;
      case "clear":
        setQuestion("");
        flash("Cleared");
        break;
      case "newChat":
        if (selectedId) void createChat();
        else flash("Open a project first");
        break;
      case "dashboard":
        setView("dashboard");
        break;
      case "back":
        setView("projects");
        setSelectedId(null);
        setProjectRoute(null);
        break;
      case "index":
        if (selectedProject) void indexProject(selectedProject);
        else flash("Open a project first");
        break;
      case "openProject": {
        const match = matchByName(projects, (p) => p.name, command.query);
        if (match) {
          selectProject(match);
          flash(`Opened ${match.name}`);
        } else flash(`No project matches “${command.query}”`);
        break;
      }
      case "agentMode":
        setAgentMode(command.on);
        flash(`Agent mode ${command.on ? "on" : "off"}`);
        break;
      case "useAgent": {
        const match = matchByName(agentLibrary, (a) => a.name, command.query);
        if (match) {
          setAgentId(match.id);
          flash(`Agent: ${match.name}`);
        } else flash(`No agent matches “${command.query}”`);
        break;
      }
      case "defaultAgent":
        setAgentId("");
        flash("Default Coworker");
        break;
      case "readLast": {
        const last = [...messages].reverse().find((m) => m.role === "assistant");
        if (last) speak(last.content);
        else flash("No reply to read yet");
        break;
      }
      case "stopReading":
        stopSpeaking();
        break;
      case "stopListening":
        voice.stop();
        break;
      case "theme":
        if (command.mode === "toggle") theme.toggle();
        else theme.setMode(command.mode);
        break;
      case "help":
        setVoiceHelp(true);
        break;
    }
  }
  voiceHandler.current = runVoice;

  return (
    <AppShell
      topbarRight={
        <VoiceControl
          supported={voice.supported}
          listening={voice.listening}
          interim={voice.interim}
          error={voice.error}
          feedback={voiceFeedback}
          speakReplies={speakReplies}
          themeMode={theme.mode}
          onToggleListening={() => (voice.listening ? voice.stop() : voice.start())}
          onToggleSpeak={() => {
            if (speakReplies) stopSpeaking();
            setSpeakReplies((value) => !value);
          }}
          onToggleTheme={theme.toggle}
        />
      }
      sidebar={
        <ProjectSidebar
          projects={projects}
          selectedId={selectedId}
          loading={loadingProjects}
          adding={adding}
          onSelect={selectProject}
          onAdd={() => void addProject()}
          dashboardActive={view === "dashboard"}
          onOpenDashboard={() => setView("dashboard")}
          activityActive={view === "activity"}
          onOpenActivity={() => setView("activity")}
        />
      }
    >
      {error && <ErrorBanner message={error} onDismiss={() => setError(null)} />}
      {voiceHelp && (
        <div className="mx-5 mt-3 flex items-start justify-between gap-3.5 rounded-xl border border-accent-line bg-accent-soft px-3.5 py-2.5 text-[13px] leading-relaxed" role="note">
          <span>{HELP_TEXT}</span>
          <button type="button" className="shrink-0 cursor-pointer border-0 bg-transparent p-0 text-xs text-accent-strong underline" onClick={() => setVoiceHelp(false)}>Dismiss</button>
        </div>
      )}
      <ViewBoundary label={view === "dashboard" ? "dashboard" : view === "activity" ? "activity" : "project view"} resetKey={`${view}:${selectedId}`}>
      {view === "dashboard" ? (
        <Dashboard />
      ) : view === "activity" ? (
        <ActivityView />
      ) : !selectedProject ? (
        <ProjectHome
          projects={projects}
          loading={loadingProjects}
          adding={adding}
          onAdd={() => void addProject()}
          onOpen={selectProject}
          onIndex={(project) => void indexProject(project)}
        />
      ) : (
        <ProjectChat
          project={selectedProject}
          chats={chats}
          selectedChatId={selectedChatId}
          messages={messages}
          question={question}
          loadingMessages={loadingMessages}
          sending={sending}
          agentMode={agentMode}
          onAgentModeChange={setAgentMode}
          onProjectChanged={() => void refreshProjects()}
          activity={activity}
          liveText={liveText}
          listRef={messageListRef}
          onBack={() => {
            setSelectedId(null);
            setProjectRoute(null);
          }}
          onIndex={() => void indexProject(selectedProject)}
          onSelectChat={setSelectedChatId}
          onCreateChat={() => void createChat()}
          onQuestionChange={setQuestion}
          onSend={(event) => void sendQuestion(event)}
          agentPicker={
            <AgentPicker
              agents={agentLibrary}
              selectedId={agentId}
              disabled={sending}
              onSelect={setAgentId}
              onCreate={async (input) => {
                try {
                  const created = await api.createAgent(input);
                  setAgentLibrary(await api.agents());
                  setAgentId(created.id);
                } catch (reason) {
                  setError(errorMessage(reason, "Could not create the agent."));
                  throw reason;
                }
              }}
              onDelete={async (id) => {
                try {
                  await api.deleteAgent(id);
                  setAgentLibrary(await api.agents());
                  setAgentId("");
                } catch (reason) {
                  setError(errorMessage(reason, "Could not delete the agent."));
                }
              }}
            />
          }
        />
      )}
      </ViewBoundary>
    </AppShell>
  );
}
