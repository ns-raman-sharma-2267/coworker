import {
  Button,
  Card,
  CardHeader,
  Divider,
  Spinner,
  Text,
} from "@fluentui/react-components";
import { AddRegular, ArrowRightRegular, ArrowSyncRegular, FolderRegular } from "@fluentui/react-icons";
import type { Project } from "../api/types";
import { IndexProgress } from "./IndexProgress";
import { StatusBadge } from "./ProjectStatus";

interface ProjectHomeProps {
  projects: Project[];
  loading: boolean;
  adding: boolean;
  onAdd: () => void;
  onOpen: (project: Project) => void;
  onIndex: (project: Project) => void;
}

export function ProjectHome({
  projects,
  loading,
  adding,
  onAdd,
  onOpen,
  onIndex,
}: ProjectHomeProps) {
  return (
    <section className="mx-auto h-full max-w-[1180px] overflow-auto p-11 max-[860px]:px-4 max-[860px]:py-6">
      <div className="mb-8 flex items-center justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <Text as="h1" size={700} weight="semibold" className="tracking-tight">Your projects</Text>
          <Text className="text-muted!">Add a folder you want Coworker to index and chat with.</Text>
        </div>
        <Button appearance="primary" icon={<AddRegular />} onClick={onAdd} disabled={adding}>
          {adding ? "Opening folder picker…" : "Add folder"}
        </Button>
      </div>
      {loading ? (
        <div className="py-6 text-center"><Spinner label="Loading registered projects" /></div>
      ) : projects.length === 0 ? (
        <Card className="mx-auto mt-16 flex max-w-[560px] flex-col items-center gap-4 border border-line p-9 text-center shadow-pop">
          <div className="grid size-16 place-items-center rounded-[18px] bg-accent-soft text-accent"><FolderRegular fontSize={30} /></div>
          <Text as="h2" size={500} weight="semibold">Start with a folder you choose</Text>
          <Text className="max-w-[410px] leading-relaxed text-muted!">
            Coworker only lists folders you explicitly register. Nothing is indexed until you select a folder.
          </Text>
          <Button appearance="primary" icon={<AddRegular />} onClick={onAdd} disabled={adding}>
            Choose a folder
          </Button>
        </Card>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,360px),1fr))] gap-[18px]">
          {projects.map((project) => (
            <Card className="rounded-card border border-line p-5 shadow-card transition hover:-translate-y-px hover:shadow-pop" key={project.id}>
              <CardHeader
                image={<div className="grid size-10 shrink-0 place-items-center rounded-[11px] border border-accent-line bg-accent-soft font-bold text-accent-strong">{project.name.slice(0, 1).toUpperCase()}</div>}
                header={<Text weight="semibold">{project.name}</Text>}
                description={<Text className="text-muted! [overflow-wrap:anywhere]" size={200} title={project.path}>{project.path}</Text>}
                action={<StatusBadge status={project.indexStatus} />}
              />
              <Divider />
              <div className="flex flex-col gap-3.5 pt-3.5">
                {project.indexStatus === "indexing" ? (
                  <IndexProgress progress={project.progress} compact />
                ) : (
                  <Text size={200} className="text-muted!">
                    {project.indexStatus === "indexed"
                      ? `${project.indexed} updated · ${project.skipped} unchanged in last run`
                      : project.indexStatus === "interrupted"
                        ? "Paused — resume continues from the last checkpoint"
                        : "Local folder · app registry"}
                  </Text>
                )}
                <div className="flex flex-wrap justify-end gap-2">
                  <Button
                    appearance="secondary"
                    icon={project.indexStatus === "indexing" ? <Spinner size="tiny" /> : <ArrowSyncRegular />}
                    onClick={() => onIndex(project)}
                    disabled={project.indexStatus === "indexing"}
                  >
                    {project.indexStatus === "indexed" ? "Refresh index" : project.indexStatus === "interrupted" ? "Resume" : "Index folder"}
                  </Button>
                  <Button appearance="primary" icon={<ArrowRightRegular />} onClick={() => onOpen(project)}>
                    Open chat
                  </Button>
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}
    </section>
  );
}
