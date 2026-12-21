import { useCallback, useEffect, useState } from "react";
import { Button, Switch, Text } from "@fluentui/react-components";
import { api } from "../api/client";
import type { ActivityFlag, ActivitySession, ConsentEntry } from "../api/types";
import { describeEvent, formatDuration } from "./format";
import { ReplayPanel } from "./ReplayPanel";
import { useActivity } from "./useActivity";

function when(iso: string) {
  return new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

const card = "rounded-2xl border border-line bg-surface p-4 shadow-card";

export function ActivityView() {
  const activity = useActivity();
  const [sessions, setSessions] = useState<ActivitySession[]>([]);
  const [flags, setFlags] = useState<ActivityFlag[]>([]);
  const [consent, setConsent] = useState<ConsentEntry[]>([]);
  const [open, setOpen] = useState<ActivitySession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmForget, setConfirmForget] = useState(false);
  const [replaying, setReplaying] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [list, flagList, log] = await Promise.all([api.activity.sessions(), api.activity.flags(), api.activity.consent()]);
      setSessions(list);
      setFlags(flagList);
      setConsent(log);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not load activity.");
    }
  }, []);

  // Reload when the recording state changes (e.g. the widget saved a session).
  useEffect(() => {
    void load();
  }, [load, activity.session?.id, activity.session?.status]);

  const guard = async (action: () => Promise<unknown>) => {
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "That did not work.");
    }
    await load();
  };

  const openSession = (id: string) => guard(async () => setOpen(await api.activity.session(id)));

  const removeSession = (id: string) =>
    guard(async () => {
      await api.activity.deleteSession(id);
      setOpen((current) => (current?.id === id ? null : current));
    });

  const removeEvent = (sessionId: string, eventId: string) =>
    guard(async () => {
      await api.activity.deleteEvent(sessionId, eventId);
      setOpen(await api.activity.session(sessionId));
    });

  const forgetAll = () =>
    guard(async () => {
      await api.activity.forgetAll();
      setOpen(null);
      setConfirmForget(false);
    });

  const recording = activity.session && activity.session.status !== "review";

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto flex max-w-[1000px] flex-col gap-5">
        <header className="flex flex-wrap items-center gap-3">
          <div className="flex flex-col">
            <Text as="h1" size={600} weight="semibold">Activity</Text>
            <Text className="text-muted!" size={200}>
              Work you record with the widget. Stored on this device only; secrets are masked before saving.
            </Text>
          </div>
          <div className="ml-auto">
            {recording ? (
              <Button onClick={() => void activity.stop()}>Stop recording ({formatDuration(activity.liveSeconds)})</Button>
            ) : (
              <Button appearance="primary" disabled={activity.session?.status === "review"} onClick={() => void activity.start()}>
                Start recording
              </Button>
            )}
          </div>
        </header>

        {error && <div className="rounded-xl border border-err-line bg-err-bg px-3.5 py-2.5 text-[13px] text-err-text" role="alert">{error}</div>}

        <div className="grid gap-5 lg:grid-cols-[1fr_1fr]">
          <section className={card} aria-label="Saved sessions">
            <Text weight="semibold">Sessions</Text>
            {sessions.length === 0 ? (
              <Text block className="mt-2 text-muted!" size={200}>
                Nothing recorded yet. Press Start on the widget, do some work, then Stop and save it.
              </Text>
            ) : (
              <ul className="mt-2 flex flex-col gap-1">
                {sessions.map((item) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={() => void openSession(item.id)}
                      className={`flex w-full cursor-pointer flex-col gap-0.5 rounded-xl border-0 p-2.5 text-left text-ink transition-colors hover:bg-hover ${open?.id === item.id ? "bg-accent-soft" : "bg-transparent"}`}
                    >
                      <span className="truncate text-[13px] font-semibold">{item.label || "Untitled work"}</span>
                      <span className="text-[11px] text-muted">
                        {when(item.startedAt)} · {formatDuration(item.durationSeconds)} · {item.eventCount} steps
                        {item.status === "review" ? " · waiting for review" : ""}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className={card} aria-label="Session detail">
            {open ? (
              <>
                <div className="flex items-start gap-2">
                  <div className="flex min-w-0 flex-1 flex-col">
                    <Text weight="semibold" className="truncate">{open.label || "Untitled work"}</Text>
                    <Text size={200} className="text-muted!">{when(open.startedAt)} · {formatDuration(open.durationSeconds)}</Text>
                  </div>
                  <Button size="small" appearance="primary" disabled={open.status !== "saved" || recording === true} onClick={() => setReplaying(open.id)}>
                    Replay
                  </Button>
                  <Button size="small" onClick={() => void removeSession(open.id)}>Delete session</Button>
                </div>
                {replaying === open.id && <ReplayPanel sessionId={open.id} onClose={() => setReplaying(null)} />}
                {(open.events ?? []).length === 0 ? (
                  <Text block size={200} className="mt-3 text-muted!">
                    No steps were captured. Steps appear when you edit files in a registered project, use git, switch apps (if App tracking is on), or use Coworker.
                  </Text>
                ) : (
                  <ol className="mt-3 flex flex-col gap-1.5">
                    {open.events!.map((event) => (
                      <li key={event.id} className="flex items-start gap-2 rounded-lg bg-surface-2 px-2.5 py-1.5">
                        <span className="min-w-0 flex-1 break-words text-[12.5px]">{describeEvent(event.kind, event.payload)}</span>
                        <button
                          type="button"
                          className="shrink-0 cursor-pointer border-0 bg-transparent p-0 text-[11px] text-accent-strong underline"
                          onClick={() => void removeEvent(open.id, event.id)}
                          aria-label="Delete this step"
                        >
                          Remove
                        </button>
                      </li>
                    ))}
                  </ol>
                )}
              </>
            ) : (
              <Text size={200} className="text-muted!">Select a session to see exactly what was recorded. You can remove any step.</Text>
            )}
          </section>
        </div>

        <section className={card} aria-label="Settings">
          <Text weight="semibold">Settings</Text>
          <Text block size={200} className="text-muted!">
            Features marked “later” are planned and cannot be switched on yet.
          </Text>
          <ul className="mt-2 flex flex-col">
            {flags.map((flag) => (
              <li key={flag.key} className="flex items-center gap-3 border-t border-line py-2 first:border-t-0">
                <div className="flex min-w-0 flex-1 flex-col">
                  <Text size={300} weight="semibold">
                    {flag.label}
                    {!flag.available && <span className="ml-2 text-[11px] font-normal text-muted">later</span>}
                  </Text>
                  <Text size={200} className="text-muted!">{flag.description}</Text>
                </div>
                <Switch
                  checked={flag.enabled}
                  disabled={!flag.available}
                  aria-label={flag.label}
                  onChange={(_, data) => void guard(() => api.activity.setFlags({ [flag.key]: data.checked }))}
                />
              </li>
            ))}
          </ul>
        </section>

        <section className={card} aria-label="Privacy">
          <div className="flex items-center gap-3">
            <div className="flex flex-1 flex-col">
              <Text weight="semibold">Privacy</Text>
              <Text size={200} className="text-muted!">Everything stays on this device. Deleting is permanent.</Text>
            </div>
            {confirmForget ? (
              <div className="flex gap-2">
                <Button size="small" onClick={() => setConfirmForget(false)}>Cancel</Button>
                <Button size="small" appearance="primary" onClick={() => void forgetAll()}>Yes, delete everything</Button>
              </div>
            ) : (
              <Button size="small" onClick={() => setConfirmForget(true)}>Forget all sessions</Button>
            )}
          </div>
          {consent.length > 0 && (
            <ul className="mt-3 flex flex-col gap-1">
              {consent.slice(0, 8).map((entry) => (
                <li key={entry.id} className="text-[12px] text-muted">
                  {when(entry.ts)} · {entry.action.replace(/_/g, " ")}{entry.detail ? ` · ${entry.detail}` : ""}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
