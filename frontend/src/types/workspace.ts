// Frontend-only state: what the workspace remembers about repositories and conversations, and the
// view models it builds from backend responses. Backend facts are never computed here, only kept.

import type { AIHealthResponse, GraphBuildMetadata, GraphStatistics, RepositoryNodeMetadata } from "./api";

/** A repository the user added. `repository_id` is the backend's (POST /api/graph). */
export interface Repository {
  repository_id: string;
  path: string;
  name: string;
  added_at: string;
  /** When this workspace last built the graph, and the build's metadata (both from the backend reply). */
  analyzed_at: string | null;
  analysis: GraphBuildMetadata | null;
}

export type RepositoryStatus = "unknown" | "checking" | "ready" | "missing" | "analyzing" | "error";

/** What the backend currently reports about a loaded repository. */
export interface RepositoryInfo {
  statistics: GraphStatistics;
  metadata: RepositoryNodeMetadata;
}

/**
 * A conversation this workspace created. The backend has no "list conversations" endpoint, so the
 * workspace keeps the ids it created (per repository) and reads each one back with GET.
 */
export interface ConversationRecord {
  conversation_id: string;
  repository_id: string;
  title: string | null;
  preview: string | null;
  created_at: string;
  updated_at: string;
  message_count: number | null;
  /** Questions answered or clarified (the backend's metadata.turns). */
  turns?: number | null;
  /** The backend no longer has it (restarted, or dropped it from memory). */
  expired?: boolean;
}

export type ApiState = "checking" | "online" | "offline";
export type AIState = "unknown" | "ready" | "not_configured" | "unavailable";

export interface HealthStatus {
  api: ApiState;
  ai: AIState;
  version: string | null;
  aiHealth: AIHealthResponse | null;
  checkedAt: number | null;
}

export type ThemeName = "obsidian" | "midnight" | "light";
export type MotionPreference = "system" | "reduced" | "full";

export interface WorkspaceSettings {
  /** Show TRACE's claim-by-claim verification under each answer. */
  showClaims: boolean;
  /** Show provider, model and token usage of each answer. */
  showUsage: boolean;
  /** Lines shown around a citation in evidence previews. */
  sourceContextLines: number;
  /** Seconds to wait for an AI answer before giving up on the request. */
  aiTimeoutSeconds: number;
  /** Appearance (the design's Settings · Appearance). */
  theme: ThemeName;
  motion: MotionPreference;
  /** Graph rendering (the design's Settings · Graph). */
  graphLabels: "smart" | "all" | "none";
  graphEdges: "curved" | "straight";
  graphSizing: "degree" | "uniform";
  graphFlow: boolean;
  graphHulls: boolean;
  graphMinimap: boolean;
  /** Sidebar: auto (expanded on wide screens), or pinned expanded/collapsed. */
  sidebar: "auto" | "expanded" | "collapsed";
}

/**
 * One analysis this workspace ran (POST /api/graph), for Analysis History. Everything except the
 * timestamps the browser took comes from the backend's reply or error; nothing is estimated.
 */
export interface AnalysisRun {
  run_id: string;
  repository_id: string | null;
  path: string;
  name: string;
  trigger: "open" | "reanalyze";
  started_at: string;
  finished_at: string | null;
  status: "completed" | "failed" | "cancelled";
  /** Backend analysis id and timings (completed runs). */
  analysis_id: string | null;
  analysis_ms: number | null;
  build_ms: number | null;
  warnings: string[];
  truncated: boolean;
  files: number | null;
  source_files: number | null;
  symbols: number | null;
  relationships: number | null;
  error_code: string | null;
  error_message: string | null;
}
