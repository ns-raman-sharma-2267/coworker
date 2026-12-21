import { Badge, Button, Spinner, Text } from "@fluentui/react-components";
import { ArrowSyncRegular, DismissRegular, PeopleTeamRegular } from "@fluentui/react-icons";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useState } from "react";
import { api } from "../api/client";
import type { AgentReport } from "../api/types";

interface ProjectAgentsProps {
  projectId: string;
}

const CARD = "flex min-w-0 flex-col gap-2 rounded-xl border border-line bg-surface p-3";

export function ProjectAgents({ projectId }: ProjectAgentsProps) {
  const [report, setReport] = useState<AgentReport | null>(null);
  const [visible, setVisible] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function runReview() {
    setVisible(true);
    setRunning(true);
    setError(null);
    try {
      setReport(await api.reviewProject(projectId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The local project review failed.");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="shrink-0 border-b border-line bg-surface px-5 py-2">
      <Button
        appearance="secondary"
        icon={running ? <Spinner size="tiny" /> : <PeopleTeamRegular />}
        disabled={running}
        onClick={() => void runReview()}
      >
        {running ? "Agents are reviewing…" : "Review with agents"}
      </Button>
      {visible && (
        <section className="mt-2.5 max-h-[55vh] overflow-y-auto rounded-card border border-line bg-surface-2 p-3.5" aria-label="Project agent review">
          <div className="flex items-center justify-between gap-3">
            <div>
              <Text as="h2" size={400} weight="semibold">Project review agents</Text>
              <Text size={200} className="text-muted!">
                Architecture, anomalies, and tests · read-only access to the selected project
              </Text>
            </div>
            <Button
              appearance="subtle"
              icon={<DismissRegular />}
              aria-label="Close project review"
              onClick={() => setVisible(false)}
            />
          </div>
          {running && <Spinner label="Scanning supported project files" />}
          {error && <Text role="alert" className="my-2.5 block rounded-[10px] bg-err-bg p-2.5 text-err-text">{error}</Text>}
          {report && (
            <>
              <div className="my-2.5 flex flex-wrap items-center gap-2">
                <Badge appearance="tint" color="informative">
                  {report.filesScanned} files reviewed
                </Badge>
                <Text size={200} className="text-muted!">{report.scope}</Text>
              </div>
              {report.scanWarnings.length > 0 && (
                <div className="my-2.5 block rounded-[10px] bg-warn-bg p-2.5 text-warn-text" role="status">
                  Could not read {report.scanWarnings.length} supported file(s):{" "}
                  {report.scanWarnings.slice(0, 5).join(", ")}
                  {report.scanWarnings.length > 5 ? ", …" : ""}
                </div>
              )}
              <div className="my-2.5 grid grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-2.5">
                {report.agentReviews.map((agent) => (
                  <article className={CARD} key={agent.id}>
                    <Text as="h3" weight="semibold">{agent.name}</Text>
                    <div className="markdown-body text-sm">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{agent.content}</ReactMarkdown>
                    </div>
                  </article>
                ))}
                {report.agents.map((agent) => (
                  <article className={CARD} key={agent.id}>
                    <Text as="h3" weight="semibold">{agent.name}</Text>
                    <Text size={200} className="text-muted!">{agent.summary}</Text>
                    {agent.findings.length > 0 ? (
                      <ul className="m-0 flex list-none flex-col gap-2.5 p-0">
                        {agent.findings.map((finding, index) => (
                          <li className="flex flex-col gap-1 [overflow-wrap:anywhere]" key={`${finding.path ?? finding.title}:${finding.line ?? index}:${finding.title}`}>
                            <div className="flex items-center gap-1.5">
                              <Badge
                                size="small"
                                color={finding.severity === "high" ? "danger" : finding.severity === "medium" ? "warning" : "subtle"}
                              >
                                {finding.severity}
                              </Badge>
                              <Text weight="semibold">{finding.title}</Text>
                            </div>
                            <Text size={200}>{finding.detail}</Text>
                            {finding.path && (
                              <Text size={100} className="font-mono text-muted! [overflow-wrap:anywhere]">
                                {finding.path}{finding.line ? `:${finding.line}` : ""}
                              </Text>
                            )}
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <Text size={200} className="text-muted!">No findings from this agent.</Text>
                    )}
                  </article>
                ))}
              </div>
              <Button
                appearance="subtle"
                icon={<ArrowSyncRegular />}
                disabled={running}
                onClick={() => void runReview()}
              >
                Run review again
              </Button>
            </>
          )}
        </section>
      )}
    </div>
  );
}
