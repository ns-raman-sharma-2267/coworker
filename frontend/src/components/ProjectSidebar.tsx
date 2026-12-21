import { Button, Spinner, Text, Tooltip } from "@fluentui/react-components";
import { AddRegular, DataBarVerticalRegular, FolderRegular, RecordRegular } from "@fluentui/react-icons";
import type { Project } from "../api/types";
import { percent } from "./IndexProgress";
import { statusLabel } from "./ProjectStatus";

interface ProjectSidebarProps {
  projects: Project[];
  selectedId: string | null;
  loading: boolean;
  adding: boolean;
  onSelect: (project: Project) => void;
  onAdd: () => void;
  dashboardActive?: boolean;
  onOpenDashboard?: () => void;
  activityActive?: boolean;
  onOpenActivity?: () => void;
}

export function ProjectSidebar({
  projects,
  selectedId,
  loading,
  adding,
  onSelect,
  onAdd,
  dashboardActive = false,
  onOpenDashboard,
  activityActive = false,
  onOpenActivity,
}: ProjectSidebarProps) {
  return (
    <aside className="flex w-64 shrink-0 flex-col border-r border-line bg-surface-2 max-[1100px]:w-[220px] max-[860px]:w-16">
      <div className="flex items-center justify-between px-4 pt-5 pb-3.5 max-[860px]:justify-center max-[860px]:p-3">
        <div className="max-[860px]:hidden">
          <Text weight="semibold">Projects</Text>
          <Text className="text-muted!" size={200} block>Registered local folders</Text>
        </div>
        <Tooltip content="Choose a local folder" relationship="label">
          <Button
            appearance="primary"
            icon={<AddRegular />}
            aria-label="Add project folder"
            onClick={onAdd}
            disabled={adding}
          />
        </Tooltip>
      </div>
      {onOpenDashboard && (
        <div className="px-2.5 pb-2">
          <button
            type="button"
            onClick={onOpenDashboard}
            aria-current={dashboardActive ? "page" : undefined}
            className={`flex w-full cursor-pointer items-center gap-2.5 rounded-xl border-0 p-2.5 text-left text-[13px] font-semibold text-ink transition-colors hover:bg-hover max-[860px]:justify-center max-[860px]:px-0.5 ${dashboardActive ? "bg-accent-soft" : "bg-transparent"}`}
          >
            <DataBarVerticalRegular fontSize={20} className="shrink-0 text-accent" />
            <span className="max-[860px]:hidden">Dashboard</span>
          </button>
        </div>
      )}
      {onOpenActivity && (
        <div className="px-2.5 pb-2">
          <button
            type="button"
            onClick={onOpenActivity}
            aria-current={activityActive ? "page" : undefined}
            className={`flex w-full cursor-pointer items-center gap-2.5 rounded-xl border-0 p-2.5 text-left text-[13px] font-semibold text-ink transition-colors hover:bg-hover max-[860px]:justify-center max-[860px]:px-0.5 ${activityActive ? "bg-accent-soft" : "bg-transparent"}`}
          >
            <RecordRegular fontSize={20} className="shrink-0 text-accent" />
            <span className="max-[860px]:hidden">Activity</span>
          </button>
        </div>
      )}
      <div className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto px-2.5 pb-2.5">
        {loading && projects.length === 0 ? (
          <div className="py-6 text-center"><Spinner size="small" label="Loading projects" /></div>
        ) : projects.length === 0 ? (
          <div className="flex flex-col items-center gap-2.5 px-2 py-6 text-center text-muted max-[860px]:hidden">
            <FolderRegular fontSize={22} />
            <Text size={200}>No folders registered yet.</Text>
          </div>
        ) : projects.map((project) => (
          <button
            type="button"
            className={`flex w-full cursor-pointer items-center gap-2.5 rounded-xl border-0 p-2.5 text-left text-ink transition-colors hover:bg-hover max-[860px]:justify-center max-[860px]:px-0.5 max-[860px]:py-2 ${selectedId === project.id && !dashboardActive && !activityActive ? "bg-accent-soft" : "bg-transparent"}`}
            key={project.id}
            onClick={() => onSelect(project)}
          >
            <span className="grid size-[34px] shrink-0 place-items-center rounded-[11px] border border-accent-line bg-accent-soft font-bold text-accent-strong">{project.name.slice(0, 1).toUpperCase()}</span>
            <span className="flex min-w-0 flex-1 flex-col gap-[3px] max-[860px]:hidden">
              <span className="truncate text-[13px] font-semibold">{project.name}</span>
              <span className="text-[11px] text-muted">{statusLabel(project.indexStatus)}{project.indexStatus === "indexing" && project.progress?.total ? ` · ${percent(project.progress)}%` : ""}</span>
            </span>
            {project.indexStatus === "indexing" && <span className="size-3.5 shrink-0 animate-spin rounded-full border-2 border-accent-line border-t-accent max-[860px]:hidden" />}
          </button>
        ))}
      </div>
      <div className="border-t border-line px-4 py-3 text-muted max-[860px]:hidden">
        <Text size={200}>Project folders stay on your device.</Text>
      </div>
    </aside>
  );
}
