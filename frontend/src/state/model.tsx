// The selected repository's graph, loaded once per analysis from GET /api/graph/document and turned
// into the workspace model every screen reads. While a re-analysis runs, the previous graph stays
// visible (the backend keeps serving it until the new one replaces it).

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { architectureLayout, dependencyLayout, type ArchLayout, type DependencyLayout } from "../model/layout";
import { buildRepoModel, DOCUMENT_NODE_TYPES, type RepoModel } from "../model/repoModel";
import { api, isApiError } from "../services/api";
import type { RepositoryNodeMetadata } from "../types/api";
import { describeError, type FriendlyError } from "../utils/errors";
import { useWorkspace } from "./workspace";

export type ModelStatus = "idle" | "loading" | "ready" | "error";

interface ModelValue {
  status: ModelStatus;
  model: RepoModel | null;
  error: FriendlyError | null;
  reload: () => void;
}

const archCache = new WeakMap<RepoModel, ArchLayout>();
const depCache = new WeakMap<RepoModel, DependencyLayout>();

export function archLayoutOf(model: RepoModel): ArchLayout {
  let layout = archCache.get(model);
  if (!layout) {
    layout = architectureLayout(model);
    archCache.set(model, layout);
  }
  return layout;
}

export function depLayoutOf(model: RepoModel): DependencyLayout {
  let layout = depCache.get(model);
  if (!layout) {
    layout = dependencyLayout(model);
    depCache.set(model, layout);
  }
  return layout;
}

const ModelContext = createContext<ModelValue | null>(null);

interface State {
  key: string | null;
  status: ModelStatus;
  model: RepoModel | null;
  error: FriendlyError | null;
}

export function ModelProvider({ children }: { children: ReactNode }) {
  const { selected, runtime, refresh } = useWorkspace();
  const status = selected ? runtime(selected.repository_id).status : "unknown";
  const [nonce, setNonce] = useState(0);
  const [state, setState] = useState<State>({ key: null, status: "idle", model: null, error: null });
  const stateRef = useRef(state);
  stateRef.current = state;

  const repositoryId = selected?.repository_id ?? null;
  const analysisKey = selected ? (selected.analysis?.analysis_id ?? selected.analyzed_at ?? "") : "";
  const key = repositoryId && status === "ready" ? `${repositoryId}|${analysisKey}|${nonce}` : null;

  useEffect(() => {
    const current = stateRef.current;
    if (!key || !repositoryId) {
      const keep = repositoryId && current.model?.repositoryId === repositoryId
        && (status === "analyzing" || status === "checking" || status === "unknown");
      if (!keep && (current.model || current.status !== "idle")) setState({ key: null, status: "idle", model: null, error: null });
      return;
    }
    if (current.key === key && current.status !== "error") return;
    const abort = new AbortController();
    setState((previous) => ({ key, status: "loading", error: null,
                              model: previous.model?.repositoryId === repositoryId ? previous.model : null }));
    api.graphDocument(repositoryId, DOCUMENT_NODE_TYPES, abort.signal)
      .then((document) => {
        if (document.repository_id !== repositoryId) throw new Error("repository_mismatch");
        const repoNode = document.nodes.find((node) => node.node_type === "repository");
        const model = buildRepoModel(document, (repoNode?.metadata ?? {}) as RepositoryNodeMetadata);
        setState({ key, status: "ready", model, error: null });
      })
      .catch((error: unknown) => {
        if (abort.signal.aborted) return;
        if (isApiError(error) && error.code === "graph_not_found") void refresh(repositoryId);
        setState((previous) => ({ key, status: "error", model: previous.model, error: describeError(error) }));
      });
    return () => abort.abort();
  }, [key, repositoryId, status, refresh]);

  const reload = useCallback(() => setNonce((value) => value + 1), []);
  const value = useMemo(() => ({ status: state.status, model: state.model, error: state.error, reload }), [state, reload]);
  return <ModelContext.Provider value={value}>{children}</ModelContext.Provider>;
}

export function useModel(): ModelValue {
  const value = useContext(ModelContext);
  if (!value) throw new Error("useModel outside ModelProvider");
  return value;
}
