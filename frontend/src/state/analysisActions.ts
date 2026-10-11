// Starting analyses from anywhere (first run, the open dialog, re-analyze, retry, "Run again") with
// the design's toasts. Results and errors are the backend's; a cancelled request says so plainly.

import { useCallback } from "react";
import { isApiError } from "../services/api";
import { describeError } from "../utils/errors";
import { formatNumber } from "../utils/format";
import { useChat } from "./chat";
import { useRouter } from "./router";
import { useUi } from "./ui";
import { useWorkspace } from "./workspace";

/** Absolute paths only (POSIX, Windows drive, UNC): the backend analyzes paths on its own machine. */
export function pathError(value: string): string {
  const path = value.trim();
  if (!path) return "Enter the path to a repository on the machine running TRACE.";
  if (!/^(\/|[A-Za-z]:[\\/]|\\\\)/.test(path)) return "Use an absolute path, for example C:\\Projects\\app or /Users/you/code/project.";
  if (/(^|[\\/])\.\.([\\/]|$)/.test(path)) return "Use a path without '..' segments.";
  return "";
}

export function useAnalysisActions() {
  const workspace = useWorkspace();
  const { toast } = useUi();
  const { navigate } = useRouter();
  const chat = useChat();

  const open = useCallback(async (path: string) => {
    navigate("overview");
    try {
      const { repository, statistics } = await workspace.addRepository(path);
      toast("success", "Analysis complete", `${repository.name} · ${formatNumber(statistics.files)} files · ${formatNumber(statistics.symbols)} symbols · ${formatNumber(statistics.total_edges)} relationships`);
      return true;
    } catch (error) {
      if (isApiError(error) && error.code === "aborted") {
        toast("warn", "Analysis cancelled", "TRACE stopped waiting. The backend may still finish this analysis; open the repository again to use it.");
      } else if (error instanceof Error && error.message === "analysis_running") {
        toast("info", "An analysis is already running", "Wait for it to finish, or cancel it first.");
      } else {
        const friendly = describeError(error);
        toast("error", friendly.title, friendly.reason, 7000);
      }
      return false;
    }
  }, [navigate, toast, workspace]);

  const reanalyze = useCallback(async (repositoryId: string) => {
    const repository = workspace.repositories.find((item) => item.repository_id === repositoryId);
    if (!repository) return false;
    toast("info", "Re-analysis started", "The current graph stays available until the new analysis finishes.");
    try {
      const statistics = await workspace.analyze(repositoryId);
      toast("success", "Analysis complete", `${repository.name}${statistics ? ` · ${formatNumber(statistics.files)} files · ${formatNumber(statistics.symbols)} symbols · ${formatNumber(statistics.total_edges)} relationships` : ""}`);
      return true;
    } catch (error) {
      if (isApiError(error) && error.code === "aborted") {
        toast("warn", "Analysis cancelled", "The previous analysis is still in use. The backend may still finish the new one.");
      } else if (error instanceof Error && error.message === "analysis_running") {
        toast("info", "An analysis is already running", "Wait for it to finish, or cancel it first.");
      } else if (error instanceof Error && error.message === "repository_changed") {
        toast("error", "Repository changed", "That path now resolves to a different repository. Open it as a new repository.");
      } else {
        const friendly = describeError(error);
        toast("error", friendly.title, friendly.reason, 7000);
      }
      return false;
    }
  }, [toast, workspace]);

  /** Close the repository in this workspace (the backend keeps its graph; history keeps the runs). */
  const close = useCallback(() => {
    if (workspace.selected) chat.setActive(workspace.selected.repository_id, null);
    workspace.select(null);
    navigate("overview");
    toast("info", "Repository closed", "Its analyses stay in history. Reopen it from Repositories.");
  }, [chat, navigate, toast, workspace]);

  return { open, reanalyze, close, cancel: workspace.cancelAnalysis };
}
