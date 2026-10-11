// One answer to "what is the state of the open repository?", combining the backend health, the
// selected repository's runtime status, the running analysis and the loaded graph. The sidebar,
// the top bar status pill and the screens all read it, so they always agree.

import { useEffect, useState } from "react";
import type { RepoModel } from "../model/repoModel";
import type { Repository } from "../types/workspace";
import type { FriendlyError } from "../utils/errors";
import { formatDuration, relativeTime } from "../utils/format";
import { useHealth } from "./health";
import { useModel } from "./model";
import { useWorkspace, type AnalysisJob } from "./workspace";

export type RepoPhase = "none" | "analyzing" | "checking" | "loading" | "ready" | "missing" | "error" | "offline";

export interface Pill {
  label: string;
  dot: string;
  bg: string;
  border: string;
  ring: boolean;
  progress: boolean;
  tip: string;
}

export interface RepoState {
  phase: RepoPhase;
  repository: Repository | null;
  model: RepoModel | null;
  job: AnalysisJob | null;
  /** The graph can be read (screens that need a repository are enabled). */
  ready: boolean;
  error: FriendlyError | null;
  pill: Pill;
}

/** Re-render every `ms` while active (elapsed timers, "2 min ago"). */
export function useTicker(active: boolean, ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(timer);
  }, [active, ms]);
  return now;
}

export function elapsed(ms: number): string {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

export function useRepoState(): RepoState {
  const { health } = useHealth();
  const { selected, runtime, job } = useWorkspace();
  const { status: modelStatus, model, error: modelError } = useModel();
  const now = useTicker(!!job || !!selected, job ? 1000 : 30_000);
  const run = selected ? runtime(selected.repository_id) : null;
  const usable = !!model && !!selected && model.repositoryId === selected.repository_id;

  let phase: RepoPhase;
  if (job && (!selected || job.repository_id === selected.repository_id || job.repository_id === null)) phase = "analyzing";
  else if (!selected) phase = "none";
  else if (health.api === "offline") phase = "offline";
  else if (run?.status === "missing") phase = "missing";
  else if (run?.status === "error") phase = "error";
  else if (run?.status === "ready" && usable && modelStatus !== "error") phase = "ready";
  else if (run?.status === "ready" && modelStatus === "error") phase = "error";
  else if (run?.status === "ready") phase = "loading";
  else phase = "checking";

  const analysis = selected?.analysis;
  const duration = analysis ? formatDuration(analysis.analysis_ms + analysis.build_ms) : null;
  const pills: Record<RepoPhase, Pill> = {
    none: { label: "No repository open", dot: "var(--t7)", bg: "var(--t45)", border: "var(--t29)", ring: false, progress: false,
            tip: "Open a repository to start an analysis" },
    analyzing: { label: `${job?.trigger === "reanalyze" ? "Re-analyzing" : "Analyzing"} · ${job ? elapsed(now - job.started_at) : ""}`,
                 dot: "var(--t5)", bg: "var(--t123)", border: "var(--t50)", ring: true, progress: true,
                 tip: "TRACE is analyzing on the backend. It reports results when the analysis finishes." },
    checking: { label: "Checking…", dot: "var(--t7)", bg: "var(--t45)", border: "var(--t29)", ring: true, progress: false,
                tip: "Asking the backend whether it still holds this repository's graph" },
    loading: { label: "Loading graph…", dot: "var(--t5)", bg: "var(--t123)", border: "var(--t50)", ring: true, progress: false,
               tip: "Reading the analyzed graph from the backend" },
    ready: { label: `Indexed · ${relativeTime(selected?.analyzed_at, now)}`, dot: "var(--t97)", bg: "var(--t195)", border: "var(--t196)",
             ring: true, progress: false,
             tip: analysis ? `Analysis ${analysis.analysis_id} · ${duration} · ${analysis.warnings.length} ${analysis.warnings.length === 1 ? "warning" : "warnings"}`
               : "Analyzed by the TRACE backend" },
    missing: { label: "Not loaded", dot: "var(--t24)", bg: "var(--t139)", border: "var(--t135)", ring: false, progress: false,
               tip: "The backend no longer holds this repository's graph (it restarted). Analyze it again." },
    error: { label: "Unavailable", dot: "var(--t105)", bg: "var(--t103)", border: "var(--t107)", ring: false, progress: false,
             tip: run?.error?.reason ?? modelError?.reason ?? "The backend could not load this repository" },
    offline: { label: "Backend offline", dot: "var(--t105)", bg: "var(--t103)", border: "var(--t107)", ring: false, progress: false,
               tip: "The TRACE backend could not be reached" },
  };

  return {
    phase, repository: selected, model: usable ? model : null, job,
    ready: usable && (phase === "ready" || phase === "analyzing" || phase === "loading"),
    error: run?.error ?? modelError ?? null,
    pill: pills[phase],
  };
}
