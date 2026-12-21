import { Text } from "@fluentui/react-components";
import type { IndexProgress as Progress } from "../api/types";

export function formatEta(progress: Progress | undefined, now = Date.now()): string | null {
  if (!progress?.startedAt || progress.done < 3 || progress.total <= progress.done) return null;
  const elapsed = (now - new Date(progress.startedAt).getTime()) / 1000;
  if (elapsed <= 0) return null;
  const seconds = (elapsed / progress.done) * (progress.total - progress.done);
  if (seconds < 60) return "under a minute left";
  if (seconds < 3600) return `about ${Math.round(seconds / 60)} min left`;
  return `about ${(seconds / 3600).toFixed(1)} h left`;
}

export function percent(progress: Progress | undefined) {
  if (!progress || progress.total <= 0) return 0;
  return Math.min(100, Math.round((progress.done / progress.total) * 100));
}

const baseName = (path: string | null) => (path ? path.split(/[\\/]/).filter(Boolean).pop() ?? "" : "");

/** Determinate bar once the file count is known, indeterminate while the folder is being scanned. */
export function IndexProgress({ progress, compact = false }: { progress?: Progress; compact?: boolean }) {
  const known = !!progress && progress.total > 0;
  const eta = formatEta(progress);
  const current = baseName(progress?.file ?? null);
  return (
    <div className="flex w-full min-w-0 flex-col gap-1.5">
      <div
        role="progressbar"
        aria-label="Indexing progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={known ? percent(progress) : undefined}
        className="h-1.5 w-full overflow-hidden rounded-full bg-accent-line/60"
      >
        <div
          className={`h-full rounded-full bg-accent transition-[width] duration-500 ${known ? "" : "w-1/3 animate-pulse"}`}
          style={known ? { width: `${percent(progress)}%` } : undefined}
        />
      </div>
      <div className="flex min-w-0 items-center justify-between gap-3 text-xs text-muted">
        <span className="shrink-0">
          {known ? `${progress.done.toLocaleString()} / ${progress.total.toLocaleString()} files · ${percent(progress)}%` : "Scanning folder…"}
        </span>
        {!compact && (
          <span className="min-w-0 truncate" title={current}>
            {[eta, current].filter(Boolean).join(" · ")}
          </span>
        )}
      </div>
      {compact && eta && <Text size={100} className="text-muted!">{eta}</Text>}
    </div>
  );
}
