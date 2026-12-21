import { Button, Spinner, Text } from "@fluentui/react-components";
import { ArrowSyncRegular, FolderRegular } from "@fluentui/react-icons";
import type { Project } from "../../api/types";
import { IndexProgress } from "../IndexProgress";

interface IndexingNoticeProps {
  project: Project;
  onIndex: () => void;
}

export function IndexingNotice({ project, onIndex }: IndexingNoticeProps) {
  if (project.indexStatus === "indexed") return null;

  const indexing = project.indexStatus === "indexing";
  const interrupted = project.indexStatus === "interrupted";
  const failed = project.indexStatus === "failed";
  return (
    <div className={`mx-5 mt-3.5 flex shrink-0 items-center justify-between gap-3.5 rounded-card border p-3.5 max-[860px]:mx-3 max-[860px]:flex-col max-[860px]:items-start ${failed || interrupted ? "border-warn-line bg-warn-bg" : "border-accent-line bg-accent-soft"}`}>
      <div className={`flex min-w-0 items-center gap-3 ${failed || interrupted ? "text-warn-text" : "text-accent-strong"}`}>
        {indexing ? <Spinner size="small" /> : <FolderRegular fontSize={20} />}
        <div className="flex flex-col gap-0.5">
          <Text weight="semibold">
            {indexing ? "Getting your project ready" : interrupted ? "Indexing paused" : failed ? "Indexing needs attention" : "Prepare this project to chat"}
          </Text>
          <Text size={200} className="text-muted!" block>
            {indexing
              ? "Coworker is reading supported files locally. Progress is saved, so if it stops it resumes where it left off."
              : interrupted
                ? "It was interrupted and will pick up from the last checkpoint — nothing is re-read."
                : failed
                ? project.indexError ?? "Indexing could not finish. Retry to try again."
                : "Coworker searches the files you selected and keeps them on this device."}
          </Text>
        </div>
      </div>
      {indexing && <div className="w-full max-w-[360px] min-w-[200px] max-[860px]:max-w-none"><IndexProgress progress={project.progress} /></div>}
      {!indexing && (
        <Button appearance="primary" icon={<ArrowSyncRegular />} onClick={onIndex}>
          {interrupted ? "Resume indexing" : failed ? "Retry (resumes)" : "Start indexing"}
        </Button>
      )}
    </div>
  );
}
