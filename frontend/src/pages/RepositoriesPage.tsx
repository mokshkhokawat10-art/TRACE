// Repositories: the repositories this workspace analyzed, with what the backend currently reports
// about each (GET /api/graph/statistics), and the file inventory of the open one (the analysis's file
// nodes: language, lines, size, symbols, source/parse status). Nothing here is estimated.

import { useEffect, useMemo, useRef, useState } from "react";
import { Button, EmptyState, ErrorPanel, SearchField, Spinner } from "../components/controls";
import { Icon } from "../components/Icon";
import { FILE_STATUS, fileStatus, languageColor, type FileStatus } from "../components/kinds";
import type { FileEntry, RepoModel } from "../model/repoModel";
import { useActions } from "../state/actions";
import { useAnalysisActions } from "../state/analysisActions";
import { elapsed, useRepoState, useTicker } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi } from "../state/ui";
import { useWorkspace, type RepositoryRuntime } from "../state/workspace";
import type { Repository } from "../types/workspace";
import { formatBytes, formatNumber, relativeTime } from "../utils/format";

const STATUS: Record<string, { label: string; dot: string }> = {
  ready: { label: "Ready", dot: "var(--t97)" },
  analyzing: { label: "Analyzing", dot: "var(--t5)" },
  checking: { label: "Checking", dot: "var(--t7)" },
  unknown: { label: "Not checked", dot: "var(--t7)" },
  missing: { label: "Not loaded", dot: "var(--t24)" },
  error: { label: "Unavailable", dot: "var(--t105)" },
};

function parentName(path: string): string {
  const parts = path.replace(/[\\/]+$/, "").split(/[\\/]/).filter(Boolean);
  return parts.length > 1 ? parts[parts.length - 2]! : "";
}

export function RepositoriesPage() {
  const workspace = useWorkspace();
  const repo = useRepoState();
  const ui = useUi();
  const actions = useActions();
  const analysis = useAnalysisActions();
  const [query, setQuery] = useState("");
  const now = useTicker(true, 30_000);
  const q = query.trim().toLowerCase();
  const cards = workspace.repositories.filter((item) => !q || item.name.toLowerCase().includes(q) || item.path.toLowerCase().includes(q))
    .sort((a, b) => (b.analyzed_at ?? b.added_at).localeCompare(a.analyzed_at ?? a.added_at));
  const selected = workspace.selected;

  const statusOf = (repository: Repository): RepositoryRuntime["status"] => {
    if (workspace.job && workspace.job.repository_id === repository.repository_id) return "analyzing";
    return workspace.runtime(repository.repository_id).status;
  };

  const menu = (repository: Repository, x: number, y: number) => ui.openContext({ x, y, title: repository.path, items: [
    { label: "Open", icon: "folder-open", run: () => workspace.select(repository.repository_id) },
    { label: "Analyze again", icon: "refresh", run: () => { workspace.select(repository.repository_id); void analysis.reanalyze(repository.repository_id); } },
    { label: "Copy path", icon: "copy", run: () => actions.copy(repository.path) },
    { sep: true },
    { label: "Remove from workspace", icon: "x", run: () => ui.setDialog({
      kind: "confirm", title: `Remove ${repository.name}?`, confirm: "Remove", icon: "x",
      body: "TRACE forgets it in this browser. The backend and the repository on disk are not changed, and the analysis history is kept.",
      run: () => workspace.remove(repository.repository_id),
    }) },
  ] });

  return (
    <div className="page" data-screen-label="Repositories">
      <div className="page__inner page__inner--wide">
        <div className="page-head">
          <div>
            <div className="eyebrow">WORKSPACE</div>
            <h1 className="page-head__title">Repositories</h1>
          </div>
          {workspace.repositories.length > 0 && (
            <SearchField value={query} onChange={setQuery} placeholder="Filter repositories" aria-label="Filter repositories" data-search="1" className="page-head__search" />
          )}
        </div>

        {workspace.repositories.length === 0 && !workspace.job && (
          <div className="dashed-box">
            <EmptyState icon="repo" tone="blue" title="No repositories yet"
                        action={<Button variant="primary" icon="folder-plus" onClick={() => ui.setDialog({ kind: "openRepo" })}>Open repository</Button>}>
              Repositories you analyze appear here with their status and file inventory.
            </EmptyState>
          </div>
        )}
        {workspace.repositories.length > 0 && cards.length === 0 && (
          <div className="dashed-box dashed-box--sm">No repositories match “{query}”. <button type="button" className="link-btn" onClick={() => setQuery("")}>Clear filter</button></div>
        )}

        <div className="repo-grid">
          {workspace.job && !workspace.job.repository_id && (
            <div className="repo-card is-analyzing">
              <span className="repo-card__top">
                <Icon name="repo" size={16} style={{ flex: "none", color: "var(--t60)" }} />
                <span className="repo-card__name">{workspace.job.name}</span>
                <span className="repo-card__status"><span className="dot dot--7" style={{ background: "var(--t5)" }} />Analyzing</span>
              </span>
              <span className="repo-card__path mono">{workspace.job.path}</span>
              <span className="repo-card__stats">Analyzing · {elapsed(now - workspace.job.started_at)}</span>
              <span className="repo-card__bar"><span /></span>
            </div>
          )}
          {cards.map((repository) => {
            const status = statusOf(repository);
            const runtime = workspace.runtime(repository.repository_id);
            const statistics = runtime.info?.statistics;
            const languages = runtime.info?.metadata.languages;
            const language = languages ? Object.entries(languages).sort((a, b) => b[1] - a[1])[0]?.[0] : null;
            const active = selected?.repository_id === repository.repository_id;
            const org = parentName(repository.path);
            const look = STATUS[status] ?? STATUS.unknown!;
            return (
              <button key={repository.repository_id} type="button" className={`repo-card ${active ? "is-active" : ""} ${status === "analyzing" ? "is-analyzing" : ""}`}
                      aria-pressed={active} onClick={() => workspace.select(repository.repository_id)}
                      onContextMenu={(event) => { event.preventDefault(); menu(repository, event.clientX, event.clientY); }}>
                <span className="repo-card__top">
                  <Icon name="repo" size={16} style={{ flex: "none", color: "var(--t60)" }} />
                  <span className="repo-card__name">{org && <span className="dim">{org}/</span>}{repository.name}</span>
                  <span className="repo-card__status"><span className="dot dot--7" style={{ background: look.dot }} />{look.label}</span>
                </span>
                <span className="repo-card__path mono" title={repository.path}>{repository.path}</span>
                <span className="repo-card__meta mono">
                  {repository.analysis && <span data-tip="Backend analysis id">{repository.analysis.analysis_id}</span>}
                  {language && <span>{language}</span>}
                  {repository.analysis && <span>TRACE {repository.analysis.trace_version}</span>}
                </span>
                <span className="repo-card__stats">
                  {statistics ? `${formatNumber(statistics.files)} files · ${formatNumber(statistics.symbols)} symbols · ${formatNumber(statistics.total_edges)} links`
                    : status === "missing" ? "The backend no longer holds this graph" : status === "error" ? runtime.error?.reason ?? "Unavailable"
                      : status === "analyzing" ? `Analyzing · ${workspace.job ? elapsed(now - workspace.job.started_at) : ""}` : "Select to load"}
                </span>
                <span className="repo-card__when">{repository.analyzed_at ? `Analyzed ${relativeTime(repository.analyzed_at, now)}` : `Added ${relativeTime(repository.added_at, now)}`}</span>
                {status === "analyzing" && <span className="repo-card__bar"><span /></span>}
              </button>
            );
          })}
        </div>

        {selected && <SelectedDetail repository={selected} model={repo.model} />}
      </div>
    </div>
  );
}

function SelectedDetail({ repository, model }: { repository: Repository; model: RepoModel | null }) {
  const workspace = useWorkspace();
  const repo = useRepoState();
  const analysis = useAnalysisActions();
  const actions = useActions();
  const { navigate } = useRouter();
  const now = useTicker(repo.phase === "analyzing", 1000);
  const runtime = workspace.runtime(repository.repository_id);

  if (repo.phase === "analyzing" && repo.job) {
    return (
      <div className="detail-box detail-box--cyan">
        <span className="spin-ring" aria-hidden="true" />
        <div style={{ flex: "1 1 260px" }}>
          <div className="detail-box__title">Analyzing {repo.job.name} · {elapsed(now - repo.job.started_at)}</div>
          <div className="detail-box__text">The backend analyzes in one request and reports no progress; results appear here when it finishes.{model ? " The current graph stays available meanwhile." : ""}</div>
          <div className="indeterminate"><span /></div>
        </div>
        <Button onClick={() => navigate("overview")}>View progress</Button>
      </div>
    );
  }
  if (runtime.status === "missing") {
    return (
      <div className="detail-box">
        <span className="detail-box__tile"><Icon name="layers" size={18} /></span>
        <div style={{ flex: "1 1 300px" }}>
          <div className="detail-box__title">{repository.name} is not loaded on the backend</div>
          <div className="detail-box__text">The backend keeps graphs in memory, so a restart clears them. Analyze it again to load its files, graph and history.</div>
        </div>
        <Button variant="primary" icon="refresh" disabled={!!workspace.job} onClick={() => void analysis.reanalyze(repository.repository_id)}>Analyze again</Button>
      </div>
    );
  }
  if (runtime.status === "error" && runtime.error) {
    return (
      <div className="detail-box detail-box--red">
        <ErrorPanel error={runtime.error} onRetry={() => void workspace.refresh(repository.repository_id)} />
        <Button onClick={() => actions.copy(`${runtime.error!.code}: ${runtime.error!.reason}`)}>Copy error</Button>
      </div>
    );
  }
  if (!model || model.repositoryId !== repository.repository_id) {
    return <div className="card detail-loading"><Spinner size={14} />Loading the file inventory…</div>;
  }
  return <Inventory model={model} />;
}

type StatusFilter = "all" | FileStatus;
const ROW = 36;

function Inventory({ model }: { model: RepoModel }) {
  const actions = useActions();
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("all");
  const [status, setStatus] = useState<StatusFilter>("all");
  const scroller = useRef<HTMLDivElement | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(560);

  const languages = useMemo(() => {
    const counts = new Map<string, number>();
    for (const file of model.files) counts.set(file.language, (counts.get(file.language) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [model]);
  const counts = useMemo(() => {
    const result: Record<StatusFilter, number> = { all: model.files.length, analyzed: 0, indexed: 0, partial: 0, error: 0 };
    for (const file of model.files) result[fileStatus(file)] += 1;
    return result;
  }, [model]);
  const q = query.trim().toLowerCase();
  const files = useMemo(() => model.files.filter((file) => (language === "all" || file.language === language)
    && (status === "all" || fileStatus(file) === status) && (!q || file.path.toLowerCase().includes(q))), [model, language, status, q]);

  useEffect(() => {
    const element = scroller.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setHeight(element.clientHeight));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  useEffect(() => { if (scroller.current) scroller.current.scrollTop = 0; setScrollTop(0); }, [language, status, q]);

  const first = Math.max(0, Math.floor(scrollTop / ROW) - 10);
  const last = Math.min(files.length, Math.ceil((scrollTop + height) / ROW) + 10);
  const skipped = typeof model.metadata.skipped_count === "number" ? model.metadata.skipped_count : null;
  const chips: Array<{ key: StatusFilter; label: string; dot: string | null }> = [
    { key: "all", label: "All files", dot: null },
    { key: "analyzed", label: FILE_STATUS.analyzed.label, dot: FILE_STATUS.analyzed.color },
    { key: "indexed", label: FILE_STATUS.indexed.label, dot: FILE_STATUS.indexed.color },
    { key: "partial", label: FILE_STATUS.partial.label, dot: FILE_STATUS.partial.color },
    { key: "error", label: "Parse errors", dot: FILE_STATUS.error.color },
  ];
  const open = (file: FileEntry) => actions.openFile(file.path);

  return (
    <section className="inventory">
      <div className="inventory__head">
        <div style={{ flex: "1 1 200px", minWidth: 0 }}>
          <div className="inventory__title">File inventory</div>
          <div className="inventory__sub">{formatNumber(files.length)} of {formatNumber(model.files.length)} files · double-click to open, right-click for more</div>
        </div>
        <SearchField value={query} onChange={setQuery} placeholder="Filter by path" aria-label="Filter files by path" mono size="sm" className="inventory__search" />
        <select className="select" value={language} onChange={(event) => setLanguage(event.target.value)} aria-label="Language">
          <option value="all">All languages</option>
          {languages.map(([name, n]) => <option key={name} value={name}>{name} · {n}</option>)}
        </select>
      </div>
      <div className="inventory__chips">
        {chips.filter((chip) => chip.key === "all" || chip.key === "analyzed" || chip.key === "indexed" || counts[chip.key] > 0).map((chip) => (
          <button key={chip.key} type="button" className="chip chip--status" aria-pressed={status === chip.key} onClick={() => setStatus(chip.key)}>
            {chip.dot && <span className="dot dot--6" style={{ background: chip.dot }} />}{chip.label}<span className="chip__n">{formatNumber(counts[chip.key])}</span>
          </button>
        ))}
        {skipped !== null && skipped > 0 && (
          <span className="chip chip--static" data-tip="Files TRACE skipped while scanning (binary, too large or ignored). They are not in the index, so they are not listed.">
            <span className="dot dot--6" style={{ background: FILE_STATUS.skipped.color }} />Skipped<span className="chip__n">{formatNumber(skipped)}</span>
          </span>
        )}
      </div>
      <div className="inventory__table" role="table" aria-label="Files" aria-rowcount={files.length}>
        <div role="row" className="file-row file-row--head">
          <span role="columnheader">Path</span><span role="columnheader">Language</span><span role="columnheader" className="num">Lines</span>
          <span role="columnheader" className="num">Size</span><span role="columnheader" className="num">Symbols</span><span role="columnheader">Status</span>
          <span role="columnheader">Category</span>
        </div>
        <div ref={scroller} className="inventory__rows" onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}>
          <div style={{ height: files.length * ROW, position: "relative" }}>
            {files.slice(first, last).map((file, offset) => {
              const st = FILE_STATUS[fileStatus(file)];
              return (
                <div key={file.id} role="row" tabIndex={0} className="file-row" style={{ position: "absolute", top: (first + offset) * ROW, left: 0, right: 0 }}
                     onDoubleClick={() => open(file)} onKeyDown={(event) => { if (event.key === "Enter") open(file); }}
                     onContextMenu={(event) => { event.preventDefault(); actions.fileMenu(file.path, event.clientX, event.clientY); }}>
                  <span role="cell" className="file-row__path mono">
                    <Icon name="file" size={14} style={{ flex: "none", color: languageColor(file.language) }} />
                    <span className="truncate">{file.dir && <span className="dim">{file.dir}/</span>}{file.name}</span>
                    {fileStatus(file) === "error" || fileStatus(file) === "partial"
                      ? <Icon name="alert" size={13} style={{ flex: "none", color: st.color }} /> : null}
                  </span>
                  <span role="cell" className="file-row__lang"><span className="dot dot--sq" style={{ background: languageColor(file.language) }} />{file.language}</span>
                  <span role="cell" className="num mono">{formatNumber(file.lines)}</span>
                  <span role="cell" className="num mono">{formatBytes(file.size)}</span>
                  <span role="cell" className="num mono">{file.isSource ? formatNumber(file.symbols) : "—"}</span>
                  <span role="cell" className="file-row__status"><span className="dot dot--6" style={{ background: st.color }} />{st.label}</span>
                  <span role="cell" className="dim">{file.category}</span>
                </div>
              );
            })}
          </div>
          {files.length === 0 && (
            <div className="inventory__none">No files match these filters. <button type="button" className="link-btn" onClick={() => { setQuery(""); setLanguage("all"); setStatus("all"); }}>Reset filters</button></div>
          )}
        </div>
      </div>
    </section>
  );
}

