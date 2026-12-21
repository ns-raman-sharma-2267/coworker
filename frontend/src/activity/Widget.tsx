import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { invoke, isTauri } from "@tauri-apps/api/core";
import { Button, Text, Tooltip } from "@fluentui/react-components";
import {
  Record24Filled,
  Pause24Filled,
  Play24Filled,
  Stop24Filled,
  Speaker224Filled,
  SpeakerOff24Regular,
  NoteAdd24Regular,
} from "@fluentui/react-icons";
import { formatDuration } from "./format";
import { useActivity } from "./useActivity";

/** Ask the shell to make the window exactly as tall as the card, so there is never an empty box. */
async function fitWindow(height: number) {
  if (!isTauri()) return;
  try {
    await invoke("set_widget_height", { height });
  } catch (reason) {
    console.warn("Could not resize the recorder window", reason);
  }
}

/** The floating always-on-top controller. It shows plainly whenever anything is being captured. */
export function Widget() {
  const activity = useActivity();
  const { session, liveSeconds } = activity;
  const [label, setLabel] = useState("");
  const [name, setName] = useState("");
  const [noting, setNoting] = useState(false);
  const [noteText, setNoteText] = useState("");
  const toggleRef = useRef<() => void>(() => undefined);
  const cardRef = useRef<HTMLDivElement>(null);
  const sentHeight = useRef(0);

  const status = session?.status;

  // Follow the card's own height (review card, note box and error line all change it).
  useLayoutEffect(() => {
    const card = cardRef.current;
    if (!card || typeof ResizeObserver === "undefined") return;
    // Only the card's HEIGHT matters. Width changes (e.g. from resizing the window) must never
    // trigger another resize, or the two chase each other.
    const sync = () => {
      const height = Math.ceil(card.getBoundingClientRect().height);
      if (height === sentHeight.current) return;
      sentHeight.current = height;
      void fitWindow(height);
    };
    sync();
    const observer = new ResizeObserver(sync);
    observer.observe(card);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (status === "review") setName(session?.label ?? "");
  }, [status, session?.id, session?.label]);

  // Tray menu / global hotkey ask the widget to start or stop.
  toggleRef.current = () => {
    if (!session) void activity.start(label);
    else if (status === "recording" || status === "paused") void activity.stop();
  };
  useEffect(() => {
    if (!isTauri()) return;
    let unlisten: (() => void) | undefined;
    void import("@tauri-apps/api/event").then(({ listen }) =>
      listen("activity-toggle", () => toggleRef.current()).then((off) => {
        unlisten = off;
      }),
    );
    return () => unlisten?.();
  }, []);

  const submitNote = (event: FormEvent) => {
    event.preventDefault();
    if (!noteText.trim()) return;
    void activity.note(noteText.trim());
    setNoteText("");
    setNoting(false);
  };

  const shell =
    "flex w-full flex-col gap-2 overflow-hidden bg-surface px-3 py-2.5 text-ink select-none";

  return (
    <div ref={cardRef} className={shell} data-tauri-drag-region role="region" aria-label="Coworker recorder">
      <div className="flex items-center gap-2" data-tauri-drag-region>
        {status === "recording" || status === "paused" ? (
          <>
            <span
              className={`size-3 shrink-0 rounded-full ${status === "recording" ? "animate-[voice-pulse_1.4s_ease-in-out_infinite] bg-err-text" : "bg-muted"}`}
              aria-hidden="true"
              data-tauri-drag-region
            />
            <div className="flex min-w-0 flex-1 flex-col leading-tight" data-tauri-drag-region>
              <Text weight="semibold" size={300} data-tauri-drag-region>
                {status === "recording" ? "Recording" : "Paused"} · {formatDuration(liveSeconds)}
              </Text>
              <Text size={100} className="truncate text-muted!" data-tauri-drag-region>
                {session?.label || "Untitled"} · {session?.eventCount ?? 0} steps
              </Text>
            </div>
            {status === "recording" ? (
              <Tooltip relationship="label" content="Pause (private moment)">
                <Button size="small" shape="circular" icon={<Pause24Filled />} onClick={() => void activity.pause()} aria-label="Pause recording" />
              </Tooltip>
            ) : (
              <Tooltip relationship="label" content="Resume">
                <Button size="small" shape="circular" icon={<Play24Filled />} onClick={() => void activity.resume()} aria-label="Resume recording" />
              </Tooltip>
            )}
            <Tooltip relationship="label" content="Add a note step">
              <Button size="small" shape="circular" icon={<NoteAdd24Regular />} onClick={() => setNoting((value) => !value)} aria-label="Add note" />
            </Tooltip>
            <Tooltip relationship="label" content="Stop and review">
              <Button size="small" shape="circular" appearance="primary" icon={<Stop24Filled />} onClick={() => void activity.stop()} aria-label="Stop recording" />
            </Tooltip>
          </>
        ) : status === "review" ? (
          <div className="flex min-w-0 flex-1 flex-col leading-tight" data-tauri-drag-region>
            <Text weight="semibold" size={300} data-tauri-drag-region>
              {session?.eventCount ?? 0} steps · {formatDuration(session?.durationSeconds ?? 0)}
            </Text>
            <Text size={100} className="text-muted!" data-tauri-drag-region>
              {session?.autoStopped
                ? "Stopped after a long idle gap. Is this still right?"
                : session?.eventCount === 0
                  ? "Nothing was captured. Discard it, or save it as a named reminder."
                  : "Review before keeping this."}
            </Text>
          </div>
        ) : (
          <>
            <input
              className="min-w-0 flex-1 rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent"
              placeholder="Name this work (optional)"
              value={label}
              maxLength={120}
              onChange={(event) => setLabel(event.target.value)}
              onKeyDown={(event) => event.key === "Enter" && (void activity.start(label), setLabel(""))}
              aria-label="Work name"
            />
            <Tooltip relationship="label" content="Start recording this work">
              <Button
                appearance="primary"
                shape="circular"
                icon={<Record24Filled />}
                onClick={() => {
                  void activity.start(label);
                  setLabel("");
                }}
                aria-label="Start recording"
              />
            </Tooltip>
          </>
        )}
        <Tooltip relationship="label" content={activity.ttsOn ? "Spoken feedback on (click to mute)" : "Spoken feedback off"}>
          <Button
            size="small"
            appearance="subtle"
            shape="circular"
            icon={activity.ttsOn ? <Speaker224Filled /> : <SpeakerOff24Regular />}
            onClick={() => void activity.toggleTts()}
            aria-pressed={activity.ttsOn}
            aria-label="Toggle spoken feedback"
          />
        </Tooltip>
      </div>

      {noting && status === "recording" && (
        <form className="flex gap-2" onSubmit={submitNote}>
          <input
            autoFocus
            className="min-w-0 flex-1 rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent"
            placeholder="What did you just do?"
            value={noteText}
            maxLength={500}
            onChange={(event) => setNoteText(event.target.value)}
            aria-label="Note"
          />
          <Button size="small" type="submit" appearance="primary">Add</Button>
        </form>
      )}

      {status === "review" && (
        <div className="flex flex-col gap-2">
          <input
            className="rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent"
            placeholder="Name this work"
            value={name}
            maxLength={120}
            onChange={(event) => setName(event.target.value)}
            aria-label="Session name"
          />
          <div className="flex justify-end gap-2">
            <Button size="small" onClick={() => void activity.discard()}>Discard</Button>
            <Button size="small" appearance="primary" onClick={() => void activity.save(name.trim() || session?.label || "Untitled work")}>
              Save
            </Button>
          </div>
        </div>
      )}

      {activity.error && (
        <Text size={100} className="truncate text-err-text!" role="alert" title={activity.error}>
          {activity.error}
        </Text>
      )}
    </div>
  );
}
