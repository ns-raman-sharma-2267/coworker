import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { ActivitySession } from "../api/types";
import { speak } from "../voice/useSpeechRecognition";

const POLL_MS = 3000;

/** Shared by the widget and the main window: both poll the same server-side session, so
 *  either one can start or stop a recording and the other follows. */
export function useActivity() {
  const [session, setSession] = useState<ActivitySession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ttsOn, setTtsOn] = useState(false);
  const ttsRef = useRef(false);
  const [now, setNow] = useState(() => Date.now());
  const syncedAt = useRef(Date.now());

  const refresh = useCallback(async () => {
    try {
      const [current, flags] = await Promise.all([api.activity.current(), api.activity.flags()]);
      setSession(current);
      syncedAt.current = Date.now();
      const tts = flags.find((flag) => flag.key === "voice.tts")?.enabled ?? false;
      ttsRef.current = tts;
      setTtsOn(tts);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Coworker is unavailable.");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const poll = window.setInterval(() => void refresh(), POLL_MS);
    const tick = window.setInterval(() => setNow(Date.now()), 1000);
    const onVisible = () => document.visibilityState === "visible" && void refresh();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(poll);
      window.clearInterval(tick);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [refresh]);

  const say = (text: string) => {
    if (ttsRef.current) speak(text);
  };

  const run = useCallback(
    async (action: () => Promise<ActivitySession | void>, announce?: string) => {
      try {
        const next = await action();
        if (next) {
          setSession(next.status === "saved" ? null : next);
          syncedAt.current = Date.now();
        } else {
          setSession(null);
        }
        setError(null);
        if (announce) say(announce);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "That did not work.");
      }
      void refresh();
    },
    [refresh],
  );

  // Live timer: server duration at last sync, plus time elapsed since while recording.
  const liveSeconds = session
    ? session.durationSeconds + (session.status === "recording" ? Math.floor((now - syncedAt.current) / 1000) : 0)
    : 0;

  return {
    session,
    liveSeconds,
    error,
    ttsOn,
    refresh,
    start: (label = "") => run(() => api.activity.start(label), "Recording started"),
    pause: () => session && run(() => api.activity.pause(session.id)),
    resume: () => session && run(() => api.activity.resume(session.id)),
    stop: () => session && run(() => api.activity.stop(session.id), "Recording stopped"),
    save: (label?: string) => session && run(() => api.activity.save(session.id, label), "Session saved"),
    discard: () => session && run(async () => { await api.activity.deleteSession(session.id); }, "Session discarded"),
    note: (text: string) => session && run(() => api.activity.note(session.id, text)),
    toggleTts: async () => {
      await api.activity.setFlags({ "voice.tts": !ttsRef.current });
      await refresh();
    },
  };
}
