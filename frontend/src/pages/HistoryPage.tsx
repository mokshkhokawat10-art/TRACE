// Analysis History: every analysis this workspace started (POST /api/graph), newest first, with the
// backend's own results: analysis id, timings (analysis_ms, build_ms), counts and warnings, or the
// error it returned. The run in flight is shown with its elapsed time (the backend reports no
// progress). URL: #/history?run=<run id>

import { Button, IconButton } from "../components/controls";
import { Icon } from "../components/Icon";
import { RUN_STATUS } from "../components/kinds";
import { useActions } from "../state/actions";
import { useAnalysisActions } from "../state/analysisActions";
import { elapsed, useTicker } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi } from "../state/ui";
import { useWorkspace, type AnalysisJob } from "../state/workspace";
import type { AnalysisRun } from "../types/workspace";
import { formatDuration, formatNumber, fullTime } from "../utils/format";

type Filter = "all" | "completed" | "running" | "failed" | "cancelled";

interface Row {
  id: string;
  name: string;
  path: string;
  status: "completed" | "failed" | "cancelled" | "running";
  started: number;
  run: AnalysisRun | null;
  job: AnalysisJob | null;
}

function when(time: number, now: number): string {
  const date = new Date(time);
  const today = new Date(now);
  const yesterday = new Date(now - 86_400_000);
  const clock = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === today.toDateString()) return `Today, ${clock}`;
  if (date.toDateString() === yesterday.toDateString()) return `Yesterday, ${clock}`;
  return `${date.toLocaleDateString([], { month: "short", day: "numeric" })}, ${clock}`;
}

export function HistoryPage() {
  const workspace = useWorkspace();
  const { route, navigate } = useRouter();
  const ui = useUi();
  const now = useTicker(true, workspace.job ? 1000 : 30_000);
  const filter = (route.params.get("status") as Filter | null) ?? "all";

  const rows: Row[] = [
    ...(workspace.job ? [{ id: workspace.job.run_id, name: workspace.job.name, path: workspace.job.path, status: "running" as const,
                           started: workspace.job.started_at, run: null, job: workspace.job }] : []),
    ...workspace.runs.map((run) => ({ id: run.run_id, name: run.name, path: run.path, status: run.status, started: Date.parse(run.started_at), run, job: null })),
  ];
  const counts: Record<Filter, number> = { all: rows.length, completed: 0, running: 0, failed: 0, cancelled: 0 };
  for (const row of rows) counts[row.status] += 1;
  const shown = rows.filter((row) => filter === "all" || row.status === filter);
  const selParam = route.params.get("run");
  const selected = shown.find((row) => row.id === selParam) ?? shown[0] ?? null;
  const setParams = (params: Record<string, string | null>) => navigate("history", {
    params: { status: filter === "all" ? null : filter, run: selected?.id ?? null, ...params }, replace: true });

  return (
    <div className="page" data-screen-label="Analysis History">
      <div className="page__inner page__inner--wide">
        <div className="page-head">
          <div>
            <div className="eyebrow">SYSTEM</div>
            <h1 className="page-head__title">Analysis history</h1>
          </div>
          <div className="page-head__tools">
            {rows.length > 0 && (
              <div role="group" aria-label="Status" className="seg seg--md">
                {(["all", "completed", "running", "failed", "cancelled"] as Filter[]).map((key) => (
                  <button key={key} type="button" className="seg__btn" aria-pressed={filter === key}
                          onClick={() => navigate("history", { params: { status: key === "all" ? null : key }, replace: true })}>
                    {key === "all" ? "All" : RUN_STATUS[key].label}<span className="seg__n">{counts[key]}</span>
                  </button>
                ))}
              </div>
            )}
            {workspace.runs.length > 0 && (
              <IconButton icon="x" label="Clear history" tip="Clear history" size={34} iconSize={14} className="icon-btn--boxed"
                          onClick={() => ui.setDialog({ kind: "confirm", title: "Clear analysis history?", confirm: "Clear history", danger: true, icon: "history",
                                                        body: "This removes the list of past runs from this browser. Repositories and the backend are not changed.",
                                                        run: () => workspace.clearHistory() })} />
            )}
          </div>
        </div>

        {rows.length === 0 && (
          <div className="dashed-box">
            <div className="empty">
              <span className="empty__icon empty__icon--neutral"><Icon name="history" size={20} /></span>
              <div className="empty__title">No analyses yet</div>
              <div className="empty__body">Each time TRACE analyzes a repository from this workspace, the run, its timings and any warnings are recorded here.</div>
            </div>
          </div>
        )}
        {rows.length > 0 && shown.length === 0 && <div className="dashed-box dashed-box--sm">No runs with this status.</div>}

        {shown.length > 0 && (
          <div className="history">
            <div className="history__list card">
              {shown.map((row) => {
                const look = RUN_STATUS[row.status];
                const active = selected?.id === row.id;
                const meta = row.status === "running" ? `Analyzing · ${elapsed(now - row.started)}`
                  : row.status === "completed" && row.run ? `${formatNumber(row.run.symbols)} symbols · ${formatNumber(row.run.relationships)} relationships`
                    : row.status === "failed" ? row.run?.error_message ?? "Failed" : "Cancelled by user";
                const duration = row.run?.analysis_ms !== null && row.run?.analysis_ms !== undefined
                  ? formatDuration(row.run.analysis_ms + (row.run.build_ms ?? 0))
                  : row.run?.finished_at ? formatDuration(Date.parse(row.run.finished_at) - row.started) : "—";
                return (
                  <button key={row.id} type="button" className={`history-row ${active ? "is-active" : ""}`} aria-pressed={active}
                          onClick={() => setParams({ run: row.id })}>
                    <Icon name={look.icon} size={16} className={row.status === "running" ? "spin" : undefined} style={{ flex: "none", color: look.color }} />
                    <span className="history-row__main">
                      <span className="history-row__title"><span className="mono">{row.name}</span><span className="mono dim">{row.id}</span></span>
                      <span className="history-row__meta">{meta}</span>
                    </span>
                    <span className="history-row__side">
                      <span>{when(row.started, now)}</span>
                      <span className="mono dim">{row.status === "running" ? "" : duration}</span>
                    </span>
                  </button>
                );
              })}
            </div>
            {selected && <RunDetail row={selected} now={now} />}
          </div>
        )}
      </div>
    </div>
  );
}

function RunDetail({ row, now }: { row: Row; now: number }) {
  const workspace = useWorkspace();
  const analysis = useAnalysisActions();
  const actions = useActions();
  const look = RUN_STATUS[row.status];
  const run = row.run;
  const known = run?.repository_id ? workspace.repositories.some((item) => item.repository_id === run.repository_id) : false;
  const rerun = () => {
    if (run?.repository_id && known) {
      workspace.select(run.repository_id);
      void analysis.reanalyze(run.repository_id);
    } else {
      void analysis.open(row.path);
    }
  };
  const total = run && run.analysis_ms !== null ? run.analysis_ms + (run.build_ms ?? 0) : null;
  const stages = run && run.analysis_ms !== null ? [
    { label: "Analyze repository", ms: run.analysis_ms, color: "var(--t5)", tip: "Scanning, language detection, imports, symbols and relationships (analysis_ms)" },
    { label: "Build graph", ms: run.build_ms ?? 0, color: "var(--t23)", tip: "Knowledge graph construction and indexing (build_ms)" },
  ] : [];
  const error = run?.error_code ? `${run.error_code}: ${run.error_message ?? ""}` : run?.error_message ?? "";
  const log: Array<{ level: "INFO" | "WARN" | "ERROR"; text: string }> = [];
  if (run) {
    log.push({ level: "INFO", text: `Started ${run.trigger === "reanalyze" ? "re-analysis" : "analysis"} of ${run.path}` });
    if (run.status === "completed") {
      log.push({ level: "INFO", text: `Indexed ${formatNumber(run.files)} files${run.source_files !== null ? ` · ${formatNumber(run.source_files)} source` : ""}` });
      for (const warning of run.warnings) log.push({ level: "WARN", text: warning });
      if (run.truncated) log.push({ level: "WARN", text: "The analysis hit a configured limit and is truncated" });
      log.push({ level: "INFO", text: `Built graph · ${formatNumber(run.symbols)} symbols · ${formatNumber(run.relationships)} relationships · analysis ${run.analysis_id}` });
    } else if (run.status === "failed") {
      log.push({ level: "ERROR", text: error });
    } else {
      log.push({ level: "INFO", text: "Stopped waiting for the backend (cancelled)" });
    }
  }
  return (
    <div className="run card card--grad" key={row.id}>
      <div className="run__head">
        <div style={{ flex: "1 1 240px", minWidth: 0 }}>
          <div className="run__title">
            <span>{row.name}</span>
            <span className="run__badge" style={{ color: look.color }}><Icon name={look.icon} size={11} className={row.status === "running" ? "spin" : undefined} />{look.label}</span>
          </div>
          <div className="run__meta mono">
            <span>{row.id}</span>
            <span>{fullTime(new Date(row.started).toISOString())}</span>
            <span>{run?.trigger === "reanalyze" || row.job?.trigger === "reanalyze" ? "Re-analysis" : "Opened"}</span>
            {run?.analysis_id && <span>analysis {run.analysis_id}</span>}
          </div>
          <div className="run__path mono">{row.path}</div>
        </div>
        <div className="btn-row">
          {row.status === "failed" && <Button onClick={() => actions.copy(error)}>Copy error</Button>}
          {row.status === "running" ? <Button icon="stop" onClick={() => workspace.cancelAnalysis()}>Cancel</Button>
            : <Button icon="refresh" disabled={!!workspace.job} onClick={rerun}>Run again</Button>}
        </div>
      </div>

      {row.status === "failed" && <div className="run__error mono">{error}</div>}
      {row.status === "running" && row.job && (
        <div>
          <div className="run__progress-label"><span>In progress · the backend reports no progress until it finishes</span><span className="mono">{elapsed(now - row.job.started_at)}</span></div>
          <div className="indeterminate"><span /></div>
        </div>
      )}
      {run && run.status === "completed" && (
        <div className="stat-strip">
          {[
            { v: run.files, l: "Files", c: "var(--t0)" },
            { v: run.source_files, l: "Source files", c: "var(--t0)" },
            { v: run.symbols, l: "Symbols", c: "var(--t0)" },
            { v: run.relationships, l: "Relationships", c: "var(--t0)" },
            { v: run.warnings.length, l: "Warnings", c: run.warnings.length ? "var(--t24)" : "var(--t0)" },
          ].map((stat) => (
            <div key={stat.l} className="stat-strip__cell"><div className="stat-strip__v" style={{ color: stat.c }}>{formatNumber(stat.v)}</div><div className="stat-strip__l">{stat.l}</div></div>
          ))}
        </div>
      )}
      {stages.length > 0 && total !== null && (
        <div>
          <div className="eyebrow eyebrow--xs run__section">STAGES · {formatDuration(total)}</div>
          <div className="stages">
            {stages.map((stage) => (
              <div key={stage.label} className="stages__row" data-tip={stage.tip}>
                <span>{stage.label}</span>
                <span className="stages__track"><span style={{ width: `${total ? Math.max(1.5, (stage.ms / total) * 100) : 0}%`, background: stage.color }} /></span>
                <span className="stages__t mono">{formatDuration(stage.ms)}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      {log.length > 0 && (
        <div>
          <div className="eyebrow eyebrow--xs run__section">LOG</div>
          <div className="log mono">
            {log.map((line, index) => (
              <div key={index} className="log__line">
                <span className={`log__lv log__lv--${line.level.toLowerCase()}`}>{line.level}</span>
                <span className="log__msg">{line.text}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
