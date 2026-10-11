// Repositories: the ones this workspace added (kept in browser storage), which one is selected, what
// the backend currently reports about each, the analysis running right now, and the history of the
// analyses this workspace ran. Facts come from the backend only: statistics from
// GET /api/graph/statistics, name/path/languages from the repository node, timings and warnings
// from the POST /api/graph reply. A repository whose graph the backend no longer holds is "missing"
// until it is analyzed again.
//
// POST /api/graph is synchronous: one request that returns when the analysis and graph are done.
// The backend reports no progress, so the workspace shows elapsed time, never a percentage. Cancel
// stops waiting for the reply; the backend may still finish the analysis it started.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, isApiError } from "../services/api";
import type { GraphResponse, GraphStatistics, RepositoryNodeMetadata } from "../types/api";
import type { AnalysisRun, Repository, RepositoryInfo, RepositoryStatus } from "../types/workspace";
import { describeError, type FriendlyError } from "../utils/errors";
import { readJson, writeJson } from "../utils/storage";
import { useHealth } from "./health";

export interface RepositoryRuntime {
  status: RepositoryStatus;
  info: RepositoryInfo | null;
  error: FriendlyError | null;
}

/** The analysis in flight (at most one at a time). */
export interface AnalysisJob {
  run_id: string;
  path: string;
  name: string;
  repository_id: string | null;
  trigger: AnalysisRun["trigger"];
  started_at: number;
}

interface WorkspaceValue {
  repositories: Repository[];
  selected: Repository | null;
  runtime: (repositoryId: string) => RepositoryRuntime;
  select: (repositoryId: string | null) => void;
  /** Analyze a repository by path (POST /api/graph) and select it. Rejects with the API error. */
  addRepository: (path: string) => Promise<{ repository: Repository; statistics: GraphStatistics }>;
  /** Analyze an added repository again (after a backend restart, or to pick up changes). */
  analyze: (repositoryId: string) => Promise<GraphStatistics | null>;
  /** Stop waiting for the running analysis. */
  cancelAnalysis: () => void;
  job: AnalysisJob | null;
  runs: AnalysisRun[];
  /** Forget a repository in this workspace (the backend is not changed). */
  remove: (repositoryId: string) => void;
  refresh: (repositoryId: string) => Promise<void>;
  forgetAll: () => void;
  clearHistory: () => void;
}

const UNKNOWN: RepositoryRuntime = { status: "unknown", info: null, error: null };
const MAX_RUNS = 60;

function isRepositoryList(value: unknown): value is Repository[] {
  return Array.isArray(value) && value.every((item) => typeof item === "object" && item !== null
    && typeof (item as Repository).repository_id === "string" && typeof (item as Repository).path === "string"
    && typeof (item as Repository).name === "string");
}

function isRunList(value: unknown): value is AnalysisRun[] {
  return Array.isArray(value) && value.every((item) => typeof item === "object" && item !== null
    && typeof (item as AnalysisRun).run_id === "string" && typeof (item as AnalysisRun).path === "string"
    && typeof (item as AnalysisRun).started_at === "string" && typeof (item as AnalysisRun).status === "string"
    && Array.isArray((item as AnalysisRun).warnings));
}

const isStringOrNull = (value: unknown): value is string | null => value === null || typeof value === "string";

/** The last segment of a path, for display before the backend has named the repository. */
export function pathName(path: string): string {
  const parts = path.trim().replace(/[\\/]+$/, "").split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] ?? path.trim();
}

function newRunId(): string {
  const random = Math.random().toString(16).slice(2, 8);
  return `run_${Date.now().toString(36)}${random}`;
}

function completedRun(base: AnalysisJob, built: GraphResponse, metadata: RepositoryNodeMetadata, name: string): AnalysisRun {
  return {
    run_id: base.run_id, repository_id: built.repository_id, path: typeof metadata.path === "string" ? metadata.path : base.path,
    name, trigger: base.trigger, started_at: new Date(base.started_at).toISOString(), finished_at: new Date().toISOString(),
    status: "completed", analysis_id: built.metadata.analysis_id, analysis_ms: built.metadata.analysis_ms,
    build_ms: built.metadata.build_ms, warnings: built.metadata.warnings, truncated: built.metadata.truncated,
    files: typeof metadata.total_files === "number" ? metadata.total_files : built.statistics.files,
    source_files: typeof metadata.source_files === "number" ? metadata.source_files : null,
    symbols: built.statistics.symbols, relationships: built.statistics.total_edges, error_code: null, error_message: null,
  };
}

function failedRun(base: AnalysisJob, error: unknown, cancelled: boolean): AnalysisRun {
  const friendly = describeError(error);
  return {
    run_id: base.run_id, repository_id: base.repository_id, path: base.path, name: base.name, trigger: base.trigger,
    started_at: new Date(base.started_at).toISOString(), finished_at: new Date().toISOString(),
    status: cancelled ? "cancelled" : "failed", analysis_id: null, analysis_ms: null, build_ms: null, warnings: [],
    truncated: false, files: null, source_files: null, symbols: null, relationships: null,
    error_code: cancelled ? null : friendly.code, error_message: cancelled ? null : friendly.reason,
  };
}

const WorkspaceContext = createContext<WorkspaceValue | null>(null);

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { health } = useHealth();
  const [repositories, setRepositories] = useState<Repository[]>(() => readJson("repositories", [], isRepositoryList));
  const [selectedId, setSelectedId] = useState<string | null>(() => readJson("selected_repository", null, isStringOrNull));
  const [runtimes, setRuntimes] = useState<Record<string, RepositoryRuntime>>({});
  const [runs, setRuns] = useState<AnalysisRun[]>(() => readJson("analysis_runs", [], isRunList));
  const [job, setJob] = useState<AnalysisJob | null>(null);
  const controller = useRef<AbortController | null>(null);
  const checking = useRef(new Set<string>());

  useEffect(() => writeJson("repositories", repositories), [repositories]);
  useEffect(() => writeJson("selected_repository", selectedId), [selectedId]);
  useEffect(() => writeJson("analysis_runs", runs), [runs]);

  const setRuntime = useCallback((repositoryId: string, update: Partial<RepositoryRuntime>) => {
    setRuntimes((current) => ({ ...current, [repositoryId]: { ...(current[repositoryId] ?? UNKNOWN), ...update } }));
  }, []);

  const loadInfo = useCallback(async (repositoryId: string): Promise<RepositoryInfo> => {
    const [statistics, node] = await Promise.all([api.statistics(repositoryId), api.node(repositoryId, repositoryId)]);
    return { statistics, metadata: node.metadata as RepositoryNodeMetadata };
  }, []);

  const refresh = useCallback(async (repositoryId: string) => {
    if (checking.current.has(repositoryId)) return;
    checking.current.add(repositoryId);
    setRuntime(repositoryId, { status: "checking", error: null });
    try {
      const info = await loadInfo(repositoryId);
      setRuntime(repositoryId, { status: "ready", info, error: null });
    } catch (error) {
      const missing = isApiError(error) && (error.code === "graph_not_found" || error.code === "node_not_found");
      setRuntime(repositoryId, { status: missing ? "missing" : "error", info: null, error: describeError(error) });
    } finally {
      checking.current.delete(repositoryId);
    }
  }, [loadInfo, setRuntime]);

  const record = useCallback((repositoryId: string, update: (repository: Repository | undefined) => Repository) => {
    setRepositories((current) => {
      const existing = current.find((item) => item.repository_id === repositoryId);
      const next = update(existing);
      return existing ? current.map((item) => (item.repository_id === repositoryId ? next : item)) : [...current, next];
    });
  }, []);

  const pushRun = useCallback((run: AnalysisRun) => {
    setRuns((current) => [run, ...current.filter((item) => item.run_id !== run.run_id)].slice(0, MAX_RUNS));
  }, []);

  /** Run one analysis: the request, the job state, the history entry. Resolves with the reply. */
  const runAnalysis = useCallback(async (path: string, trigger: AnalysisRun["trigger"], repositoryId: string | null,
                                         name: string) => {
    if (controller.current) throw new Error("analysis_running");
    const abort = new AbortController();
    controller.current = abort;
    const current: AnalysisJob = { run_id: newRunId(), path, name, repository_id: repositoryId, trigger, started_at: Date.now() };
    setJob(current);
    try {
      const built = await api.buildGraphAbortable(path, abort.signal);
      const node = await api.node(built.repository_id, built.repository_id);
      const metadata = node.metadata as RepositoryNodeMetadata;
      pushRun(completedRun(current, built, metadata, node.name));
      return { built, node, metadata };
    } catch (error) {
      pushRun(failedRun(current, error, abort.signal.aborted));
      throw error;
    } finally {
      controller.current = null;
      setJob(null);
    }
  }, [pushRun]);

  const addRepository = useCallback(async (rawPath: string) => {
    const path = rawPath.trim();
    const { built, node, metadata } = await runAnalysis(path, "open", null, pathName(path));
    const repositoryId = built.repository_id;
    const now = new Date().toISOString();
    const repository: Repository = {
      repository_id: repositoryId,
      path: typeof metadata.path === "string" ? metadata.path : path,
      name: node.name,
      added_at: now,
      analyzed_at: now,
      analysis: built.metadata,
    };
    record(repositoryId, (existing) => ({ ...repository, added_at: existing?.added_at ?? now }));
    setRuntime(repositoryId, { status: "ready", info: { statistics: built.statistics, metadata }, error: null });
    setSelectedId(repositoryId);
    return { repository, statistics: built.statistics };
  }, [record, runAnalysis, setRuntime]);

  const analyze = useCallback(async (repositoryId: string) => {
    const repository = repositories.find((item) => item.repository_id === repositoryId);
    if (!repository) return null;
    const previous = runtimes[repositoryId]?.status ?? "unknown";
    setRuntime(repositoryId, { status: "analyzing", error: null });
    try {
      const { built, metadata } = await runAnalysis(repository.path, "reanalyze", repositoryId, repository.name);
      if (built.repository_id !== repositoryId) {
        // The same path now resolves to another repository (moved or replaced); keep them apart.
        throw new Error("repository_changed");
      }
      const info = await loadInfo(repositoryId).catch(() => ({ statistics: built.statistics, metadata }));
      record(repositoryId, (existing) => ({ ...(existing ?? repository), analyzed_at: new Date().toISOString(),
                                            analysis: built.metadata }));
      setRuntime(repositoryId, { status: "ready", info, error: null });
      return built.statistics;
    } catch (error) {
      if (isApiError(error) && error.code === "aborted") {
        // Stopped waiting: the graph the backend had before is still the one it serves (or it finishes later).
        setRuntime(repositoryId, { status: previous === "analyzing" ? "unknown" : previous, error: null });
        void refresh(repositoryId);
      } else {
        setRuntime(repositoryId, { status: "error", error: describeError(error) });
      }
      throw error;
    }
  }, [repositories, runtimes, loadInfo, record, refresh, runAnalysis, setRuntime]);

  const cancelAnalysis = useCallback(() => controller.current?.abort(), []);

  const remove = useCallback((repositoryId: string) => {
    setRepositories((current) => current.filter((item) => item.repository_id !== repositoryId));
    setRuntimes((current) => {
      const next = { ...current };
      delete next[repositoryId];
      return next;
    });
    setSelectedId((current) => (current === repositoryId ? null : current));
  }, []);

  const select = useCallback((repositoryId: string | null) => setSelectedId(repositoryId), []);

  const forgetAll = useCallback(() => {
    setRepositories([]);
    setRuntimes({});
    setSelectedId(null);
    setRuns([]);
  }, []);
  const clearHistory = useCallback(() => setRuns([]), []);

  const selected = useMemo(
    () => repositories.find((item) => item.repository_id === selectedId) ?? null, [repositories, selectedId]);

  // Check the selected repository when it changes and whenever the backend comes back online.
  useEffect(() => {
    if (!selected || health.api !== "online") return;
    const status = runtimes[selected.repository_id]?.status ?? "unknown";
    if (status === "unknown" || status === "error") void refresh(selected.repository_id);
    // runtimes is read, not watched: a failed check is not retried in a loop.
  }, [selected?.repository_id, health.api, refresh]);

  // A backend restart loses every graph: mark loaded repositories for re-checking when it goes offline.
  useEffect(() => {
    if (health.api !== "offline") return;
    setRuntimes((current) => Object.fromEntries(Object.entries(current).map(([id, runtime]) => [
      id, runtime.status === "ready" ? { ...runtime, status: "unknown" as const } : runtime])));
  }, [health.api]);

  const runtime = useCallback((repositoryId: string) => runtimes[repositoryId] ?? UNKNOWN, [runtimes]);

  const value = useMemo(() => ({
    repositories, selected, runtime, select, addRepository, analyze, cancelAnalysis, job, runs, remove, refresh, forgetAll,
    clearHistory,
  }), [repositories, selected, runtime, select, addRepository, analyze, cancelAnalysis, job, runs, remove, refresh, forgetAll,
       clearHistory]);
  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace(): WorkspaceValue {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace outside WorkspaceProvider");
  return value;
}
