import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Text } from "@fluentui/react-components";
import { api } from "../api/client";
import type { ReplayPlan, ReplayStep } from "../api/types";

type Status = "pending" | "running" | "waiting" | "done" | "failed" | "skipped";
interface StepState {
  status: Status;
  detail?: string;
}

const TAIL = 1500;

const KIND_LABEL: Record<ReplayStep["kind"], string> = {
  command: "Command",
  ask: "Ask Coworker",
  note: "Your note",
  skip: "Skipped",
};

function plannedLabel(step: ReplayStep): string {
  if (step.kind === "skip") return step.reason;
  if (step.kind === "note") return "Reminder only. Nothing runs.";
  if (step.kind === "ask") return "Asks Coworker the same question in a new chat.";
  if (step.verdict === "deny") return `Blocked: ${step.reason}`;
  if (step.verdict === "ask") return "Will ask you to approve first.";
  return "Runs without asking (allow-listed).";
}

const STATUS_TEXT: Record<Status, string> = {
  pending: "",
  running: "Running…",
  waiting: "Waiting for your approval",
  done: "Done",
  failed: "Failed",
  skipped: "Skipped",
};

/** Re-runs a recorded session step by step through the normal endpoints, so project modes, the
 *  command policy and approvals apply exactly as if you had typed each command yourself. */
export function ReplayPanel({ sessionId, onClose }: { sessionId: string; onClose: () => void }) {
  const [plan, setPlan] = useState<ReplayPlan | null>(null);
  const [states, setStates] = useState<Record<string, StepState>>({});
  const [running, setRunning] = useState(false);
  const [finished, setFinished] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [approval, setApproval] = useState<ReplayStep | null>(null);
  const stopRef = useRef(false);
  const decide = useRef<((approved: boolean) => void) | null>(null);

  useEffect(() => {
    let alive = true;
    setPlan(null);
    setStates({});
    setFinished(null);
    setError(null);
    api.activity
      .replayPlan(sessionId)
      .then((value) => alive && setPlan(value))
      .catch((reason) => alive && setError(reason instanceof Error ? reason.message : "Could not prepare the replay."));
    return () => {
      alive = false;
      stopRef.current = true;
      decide.current?.(false);
    };
  }, [sessionId]);

  const set = useCallback((id: string, state: StepState) => setStates((all) => ({ ...all, [id]: state })), []);

  const runCommand = async (step: ReplayStep): Promise<StepState> => {
    let output = "";
    let exit: { exitCode: number; timedOut: boolean } | null = null;
    const onEvent = (event: { kind: string; text?: string; exitCode?: number; timedOut?: boolean }) => {
      if (event.kind === "output" && event.text) output = (output + event.text).slice(-TAIL);
      if (event.kind === "exit") exit = { exitCode: event.exitCode ?? -1, timedOut: Boolean(event.timedOut) };
    };
    let outcome = await api.runCommand(step.projectId!, step.text, false, onEvent);
    if (outcome === "confirm") {
      set(step.eventId, { status: "waiting" });
      setApproval(step);
      const approved = await new Promise<boolean>((resolve) => {
        decide.current = resolve;
      });
      decide.current = null;
      setApproval(null);
      if (!approved) return { status: "skipped", detail: "You chose not to run it." };
      set(step.eventId, { status: "running" });
      outcome = await api.runCommand(step.projectId!, step.text, true, onEvent);
    }
    const result = exit as { exitCode: number; timedOut: boolean } | null;
    if (outcome !== "ran" || result === null) return { status: "failed", detail: output || "No result came back." };
    if (result.timedOut) return { status: "failed", detail: `Timed out.\n${output}` };
    if (result.exitCode !== 0) return { status: "failed", detail: `Exit code ${result.exitCode}.\n${output}` };
    return { status: "done", detail: output };
  };

  const runAsk = async (step: ReplayStep): Promise<StepState> => {
    const chat = await api.createChat(step.projectId!, `Replay: ${plan?.label || "session"}`);
    const reply = await api.sendMessage(step.projectId!, chat.id, step.text);
    return { status: "done", detail: reply.answer.slice(0, 400) };
  };

  const start = async () => {
    if (!plan) return;
    stopRef.current = false;
    setRunning(true);
    setFinished(null);
    setStates({});
    let ran = 0;
    let failed = 0;
    let skipped = 0;
    let stoppedEarly = false;
    for (const step of plan.steps) {
      if (stopRef.current) {
        stoppedEarly = true;
        break;
      }
      const runnable = (step.kind === "command" && step.verdict !== "deny") || step.kind === "ask";
      if (!runnable) {
        set(step.eventId, { status: "skipped", detail: step.kind === "note" ? "Reminder" : undefined });
        skipped += 1;
        continue;
      }
      set(step.eventId, { status: "running" });
      let result: StepState;
      try {
        result = step.kind === "command" ? await runCommand(step) : await runAsk(step);
      } catch (reason) {
        result = { status: "failed", detail: reason instanceof Error ? reason.message : "That step could not run." };
      }
      set(step.eventId, result);
      if (result.status === "done") ran += 1;
      else if (result.status === "skipped") skipped += 1;
      else {
        failed += 1;
        stoppedEarly = true;
        break; // never carry on after a failure: later steps may depend on it
      }
    }
    setRunning(false);
    setFinished(
      stoppedEarly
        ? `Stopped. ${ran} ran, ${failed} failed, ${skipped} skipped.`
        : `Finished. ${ran} ran, ${failed} failed, ${skipped} skipped.`,
    );
    void api.activity.replayLog(sessionId, { ran, failed, skipped, stopped: stoppedEarly }).catch(() => undefined);
  };

  const stop = () => {
    stopRef.current = true;
    decide.current?.(false);
  };

  return (
    <div className="mt-4 rounded-xl border border-accent-line bg-accent-soft/40 p-3" role="region" aria-label="Replay session">
      <div className="flex items-center gap-2">
        <Text weight="semibold">Replay</Text>
        <div className="ml-auto flex gap-2">
          {running ? (
            <Button size="small" onClick={stop}>Stop</Button>
          ) : (
            <Button size="small" appearance="primary" disabled={!plan || plan.runnable === 0} onClick={() => void start()}>
              {finished ? "Run again" : "Run replay"}
            </Button>
          )}
          <Button size="small" disabled={running} onClick={onClose}>Close</Button>
        </div>
      </div>
      <Text block size={200} className="mt-1 text-muted!">
        Re-runs the commands and questions in order. Commands follow each project's mode, and ones that need approval ask you first. It stops if a command fails.
      </Text>

      {error && <div className="mt-2 text-[12px] text-err-text" role="alert">{error}</div>}
      {!plan && !error && <Text block size={200} className="mt-2 text-muted!">Preparing…</Text>}
      {plan && plan.runnable === 0 && (
        <Text block size={200} className="mt-2 text-muted!">
          Nothing in this session can be repeated automatically. Only commands and questions you ran through Coworker can be replayed.
        </Text>
      )}

      {plan && (
        <ol className="mt-2 flex flex-col gap-1.5">
          {plan.steps.map((step) => {
            const state = states[step.eventId];
            return (
              <li key={step.eventId} className="rounded-lg bg-surface px-2.5 py-1.5">
                <div className="flex items-start gap-2">
                  <span className="mt-px shrink-0 rounded-full border border-line px-1.5 text-[10px] text-muted">{KIND_LABEL[step.kind]}</span>
                  <span className="min-w-0 flex-1 break-words font-mono text-[12px]">
                    {step.text}
                    {step.projectName ? <span className="ml-1 font-sans text-muted">({step.projectName})</span> : null}
                  </span>
                  {state && state.status !== "pending" && (
                    <span className={`shrink-0 text-[11px] font-semibold ${state.status === "failed" ? "text-err-text" : state.status === "done" ? "text-ok" : "text-muted"}`}>
                      {STATUS_TEXT[state.status]}
                    </span>
                  )}
                </div>
                <Text block size={100} className="ml-1 text-muted!">{plannedLabel(step)}</Text>
                {state?.detail && (
                  <pre className="mt-1 max-h-28 overflow-auto whitespace-pre-wrap rounded bg-[var(--code-bg)] p-2 text-[11px] text-[var(--code-text)]">{state.detail}</pre>
                )}
              </li>
            );
          })}
        </ol>
      )}

      {approval && (
        <div className="mt-3 rounded-lg border border-warn-line bg-warn-bg p-2.5 text-warn-text" role="alertdialog" aria-label="Approve command">
          <Text block size={200} weight="semibold">Approve this command?</Text>
          <code className="my-1 block break-words text-[12px]">{approval.text}</code>
          <div className="flex gap-2">
            <Button size="small" appearance="primary" onClick={() => decide.current?.(true)}>Run it</Button>
            <Button size="small" onClick={() => decide.current?.(false)}>Skip</Button>
          </div>
        </div>
      )}

      {finished && (
        <Text block size={200} className="mt-2" role="status">{finished}</Text>
      )}
    </div>
  );
}
