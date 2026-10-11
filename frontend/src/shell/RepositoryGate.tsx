// Screens that read the analyzed graph render through this gate: the real reason they cannot show
// anything yet (no repository, analysis running, graph not loaded, backend offline, error) and the
// action that fixes it.

import type { ReactNode } from "react";
import { Button, EmptyState, ErrorPanel, Loading } from "../components/controls";
import { useAnalysisActions } from "../state/analysisActions";
import { useHealth } from "../state/health";
import { useModel } from "../state/model";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi } from "../state/ui";
import { useWorkspace } from "../state/workspace";

export function RepositoryGate({ children }: { children: ReactNode }) {
  const repo = useRepoState();
  const { navigate } = useRouter();
  const { setDialog } = useUi();
  const { refresh } = useWorkspace();
  const { reload } = useModel();
  const analysis = useAnalysisActions();
  const health = useHealth();
  if (repo.ready && repo.model) return <>{children}</>;

  let body: ReactNode;
  switch (repo.phase) {
    case "none":
      body = (
        <EmptyState icon="repo" tone="blue" title="Open a repository first"
                    action={<Button variant="primary" icon="folder-plus" onClick={() => setDialog({ kind: "openRepo" })}>Open repository</Button>}>
          This view becomes available once TRACE has analyzed a repository.
        </EmptyState>
      );
      break;
    case "analyzing":
      body = (
        <EmptyState icon="refresh" tone="cyan" title="Analysis in progress"
                    action={<Button onClick={() => navigate("overview")}>View progress</Button>}>
          This view opens when the backend finishes analyzing {repo.job?.name ?? "the repository"}.
        </EmptyState>
      );
      break;
    case "missing":
      body = (
        <EmptyState icon="layers" title="Repository not loaded"
                    action={repo.repository && <Button variant="primary" icon="refresh" onClick={() => void analysis.reanalyze(repo.repository!.repository_id)}>Analyze again</Button>}>
          The backend no longer holds the graph of {repo.repository?.name}: it restarted, or dropped the graph from memory. Analyze it again to continue.
        </EmptyState>
      );
      break;
    case "offline":
      body = (
        <EmptyState icon="plug" title="The TRACE backend is offline"
                    action={<Button icon="refresh" onClick={() => { void health.refresh(); }}>Check again</Button>}>
          This view reads the analyzed graph from the backend. Start it (<span className="mono">python -m app serve</span>); TRACE checks again every 15 seconds.
        </EmptyState>
      );
      break;
    case "error":
      body = repo.error ? (
        <ErrorPanel error={repo.error} onRetry={() => { if (repo.repository) void refresh(repo.repository.repository_id); reload(); }} />
      ) : <Loading label="Waiting for the backend…" />;
      break;
    default:
      body = <Loading label={repo.phase === "loading" ? "Loading the analyzed graph…" : "Checking the repository…"} />;
  }
  return <div className="page"><div className="page__inner page__inner--center">{body}</div></div>;
}
