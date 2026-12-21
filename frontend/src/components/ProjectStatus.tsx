import { Badge } from "@fluentui/react-components";
import type { Project } from "../api/types";

export function statusLabel(status: Project["indexStatus"]) {
  if (status === "indexed") return "Indexed";
  if (status === "indexing") return "Indexing";
  if (status === "interrupted") return "Paused";
  if (status === "failed") return "Needs attention";
  return "Needs indexing";
}

export function StatusBadge({ status }: { status: Project["indexStatus"] }) {
  const color = status === "indexed"
    ? "success"
    : status === "indexing"
      ? "informative"
      : status === "interrupted"
        ? "warning"
        : status === "failed"
        ? "danger"
        : "subtle";
  return <Badge appearance="tint" color={color}>{statusLabel(status)}</Badge>;
}
