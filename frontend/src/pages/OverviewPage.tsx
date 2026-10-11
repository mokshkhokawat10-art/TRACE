// Overview (the design's three states): first run, analysis in progress, and the analyzed
// repository with its metrics, architecture map, Ask TRACE, most connected symbols and recent runs.
// Every number is the backend's; the in-progress view shows elapsed time because POST /api/graph
// reports no progress.

import { useMemo, useState } from "react";
import { Button, Eyebrow, IconButton } from "../components/controls";
import { GraphCanvas } from "../components/GraphCanvas";
import { useFocusRoles, useMapSelection } from "../components/graphFocus";
import { Icon } from "../components/Icon";
import { KIND, displayName, fullLocation, kindLabel, languageColor } from "../components/kinds";
import { RUN_STATUS } from "../components/kinds";
import { SYMBOL_KINDS, type Entity, type RepoModel } from "../model/repoModel";
import { useActions } from "../state/actions";
import { pathError, useAnalysisActions } from "../state/analysisActions";
import { useChat } from "../state/chat";
import { useHealth } from "../state/health";
import { archLayoutOf } from "../state/model";
import { elapsed, useRepoState, useTicker } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi } from "../state/ui";
import { useWorkspace } from "../state/workspace";
import type { AnalysisRun } from "../types/workspace";
import { formatDuration, formatNumber, relativeTime } from "../utils/format";

export function OverviewPage() {
  const repo = useRepoState();
  if (repo.job && (repo.job.trigger === "open" || !repo.model)) return <AnalyzingView />;
  if (!repo.repository) return <FirstRun />;
  if (repo.ready && repo.model) return <RepositoryOverview model={repo.model} />;
  return <FirstRun gateRepository />;
}

// -- first run ------------------------------------------------------------------------------------

function seeded(seed: number) {
  let a = seed;
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const RADAR = (() => {
  const random = seeded(11);
  const dots: Array<{ x: number; y: number; r: number; o: number }> = [];
  for (let i = 0; i < 70; i += 1) {
    const a = random() * Math.PI * 2;
    const r = Math.sqrt(random()) * 178;
    dots.push({ x: +(200 + Math.cos(a) * r).toFixed(1), y: +(200 + Math.sin(a) * r).toFixed(1), r: +(0.8 + random() * 1.8).toFixed(2), o: +(0.16 + random() * 0.46).toFixed(2) });
  }
  const lines: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
  dots.forEach((a, i) => {
    if (i % 3) return;
    let best: (typeof dots)[number] | null = null;
    let bd = Infinity;
    for (const b of dots) {
      if (b === a) continue;
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      if (d < bd && d > 10) { bd = d; best = b; }
    }
    if (best && bd < 64) lines.push({ x1: a.x, y1: a.y, x2: best.x, y2: best.y });
  });
  return { dots, lines };
})();

function Radar({ caption }: { caption: string }) {
  return (
    <div aria-hidden="true" className="radar">
      <svg viewBox="0 0 400 400" width="100%" height="100%" style={{ display: "block", overflow: "visible" }}>
        <circle cx="200" cy="200" r="190" fill="none" style={{ stroke: "var(--t3)" }} />
        <circle cx="200" cy="200" r="140" fill="none" strokeDasharray="2 6" style={{ stroke: "var(--t4)" }} />
        <circle cx="200" cy="200" r="90" fill="none" strokeDasharray="1 5" className="radar__ring" style={{ stroke: "var(--t86)" }} />
        {RADAR.lines.map((line, index) => <line key={index} {...line} strokeWidth="0.8" style={{ stroke: "var(--t87)" }} />)}
        {RADAR.dots.map((dot, index) => <circle key={index} cx={dot.x} cy={dot.y} r={dot.r} opacity={dot.o} style={{ fill: "var(--t88)" }} />)}
        <defs>
          <linearGradient id="fr-sweep" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0" stopOpacity="0" style={{ stopColor: "var(--t5)" }} />
            <stop offset="1" stopOpacity=".22" style={{ stopColor: "var(--t5)" }} />
          </linearGradient>
        </defs>
        <g className="radar__sweep"><path d="M200 200 L200 10 A190 190 0 0 1 334 66 Z" fill="url(#fr-sweep)" opacity=".5" /></g>
        <circle cx="200" cy="200" r="5" style={{ fill: "var(--t5)" }} />
        <circle cx="200" cy="200" r="14" fill="none" strokeOpacity=".5" style={{ stroke: "var(--t5)" }} />
      </svg>
      <div className="radar__caption">{caption}</div>
    </div>
  );
}

function FirstRun({ gateRepository = false }: { gateRepository?: boolean }) {
  const [path, setPath] = useState("");
  const [error, setError] = useState("");
  const analysis = useAnalysisActions();
  const { repositories, select } = useWorkspace();
  const repo = useRepoState();
  const { layout } = useUi();
  const submit = () => {
    const problem = pathError(path);
    if (problem) { setError(problem); return; }
    void analysis.open(path.trim());
  };
  const recent = repositories.slice(-3).reverse();
  return (
    <div className="page" data-screen-label="First run">
      <div className="page__inner first-run" style={{ gridTemplateColumns: layout.vw >= 1000 ? "minmax(0,1fr) minmax(0,1.05fr)" : "minmax(0,1fr)" }}>
        <div className="first-run__copy">
          <div className="badge-cyan"><span className="badge-cyan__dot" />READY TO INVESTIGATE</div>
          <h1 className="first-run__title">Point TRACE at a repository.<br /><span>It maps how the code actually fits together.</span></h1>
          <p className="first-run__lead">TRACE parses every source file, resolves symbols and links imports, calls and inheritance into one navigable graph — then lets you question it.</p>
          {gateRepository && repo.repository && repo.phase !== "none" && (
            <div className="notice notice--warn">
              <Icon name="alert" size={14} style={{ flex: "none", marginTop: 1 }} />
              <div>{repo.phase === "missing" ? `The backend no longer holds ${repo.repository.name}. Analyze it again below or from Repositories.`
                : repo.phase === "offline" ? "The TRACE backend is offline. Start it, then analyze a repository."
                  : repo.error ? `${repo.error.title}: ${repo.error.reason}` : `Loading ${repo.repository.name}…`}
                {repo.phase === "missing" && <> <button type="button" className="link-btn" onClick={() => void analysis.reanalyze(repo.repository!.repository_id)}>Analyze {repo.repository.name} again</button></>}
              </div>
            </div>
          )}
          <div className="first-run__form">
            <label htmlFor="fr-path" className="first-run__label">Repository path</label>
            <div className="first-run__row">
              <div className={`first-run__field ${error ? "is-invalid" : ""}`}>
                <Icon name="folder" size={16} style={{ flex: "none", color: "var(--t7)" }} />
                <input id="fr-path" value={path} onChange={(event) => { setPath(event.target.value); setError(""); }}
                       onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); submit(); } }}
                       placeholder="C:\Projects\app  or  /Users/you/code/project" autoComplete="off" spellCheck={false}
                       aria-invalid={!!error} aria-describedby={error ? "fr-error" : undefined} />
              </div>
              <Button variant="primary" size="xl" iconRight="arrow-r" onClick={submit} disabled={!!repo.job}>Analyze</Button>
            </div>
            {error && <div id="fr-error" role="alert" className="field-error field-error--lg"><Icon name="alert" size={14} />{error}</div>}
            {recent.length > 0 && (
              <div className="first-run__recent">
                <span>Recent repositories:</span>
                {recent.map((repository) => (
                  <button key={repository.repository_id} type="button" className="link-btn"
                          onClick={() => select(repository.repository_id)}><Icon name="repo" size={13} />{repository.name}</button>
                ))}
              </div>
            )}
          </div>
          <div className="steps3">
            <div><div className="steps3__n">01</div><div className="steps3__t">Index &amp; parse</div><div className="steps3__d">Files, modules and symbols</div></div>
            <div><div className="steps3__n">02</div><div className="steps3__t">Link relationships</div><div className="steps3__d">Imports, calls, inheritance</div></div>
            <div><div className="steps3__n" style={{ color: "var(--t23)" }}>03</div><div className="steps3__t">Investigate</div><div className="steps3__d">Explore and ask with citations</div></div>
          </div>
        </div>
        <Radar caption="AWAITING SIGNAL" />
      </div>
    </div>
  );
}

// -- analysis in progress -------------------------------------------------------------------------

function AnalyzingView() {
  const repo = useRepoState();
  const analysis = useAnalysisActions();
  const { layout } = useUi();
  const now = useTicker(true, 500);
  const job = repo.job;
  if (!job) return null;
  const spent = now - job.started_at;
  const stages = [
    { label: "Request sent", detail: "POST /api/graph", state: "done" as const },
    { label: "Analyze and build the graph", detail: `${elapsed(spent)} elapsed`, state: "active" as const },
    { label: "Load the graph into the workspace", detail: "Waiting", state: "pending" as const },
  ];
  return (
    <div className="page" data-screen-label="Analysis in progress">
      <div className="page__inner page__inner--wide stack-20">
        <div className="an-head">
          <div style={{ minWidth: 0 }}>
            <Eyebrow color="var(--t5)">{job.trigger === "reanalyze" ? "RE-ANALYZING" : "ANALYZING"}</Eyebrow>
            <h1 className="h1 h1--28">{job.name}</h1>
            <div className="an-head__path">{job.path}</div>
          </div>
          <div className="an-head__right">
            <span className="an-head__big" aria-label={`Elapsed ${elapsed(spent)}`}>{elapsed(spent)}</span>
            <Button className="btn--cancel" onClick={analysis.cancel}>Cancel</Button>
          </div>
        </div>
        <div className="progress progress--indeterminate" role="progressbar" aria-label="Analysis running" aria-valuetext="In progress"><span /></div>
        <div className="an-grid" style={{ gridTemplateColumns: layout.vw >= 1100 ? "minmax(0,1fr) 380px" : "minmax(0,1fr)" }}>
          <div className="an-canvas">
            <div className="an-canvas__radar"><Radar caption="WAITING FOR THE BACKEND" /></div>
            <div className="an-canvas__label eyebrow">ANALYSIS RUNS ON THE BACKEND · RESULTS ARRIVE WHEN IT FINISHES</div>
            <div className="an-canvas__tick"><span className="spinner" style={{ width: 12, height: 12 }} /><span>POST /api/graph · {job.path}</span></div>
          </div>
          <div className="stack-16">
            <div className="an-stats">
              <div><div className="eyebrow eyebrow--xs">FILES</div><div className="an-stats__n">—</div></div>
              <div><div className="eyebrow eyebrow--xs">SYMBOLS</div><div className="an-stats__n">—</div></div>
              <div><div className="eyebrow eyebrow--xs">LINKS</div><div className="an-stats__n">—</div></div>
            </div>
            <div className="an-stages">
              {stages.map((stage) => (
                <div key={stage.label} className="an-stage">
                  <span className="an-stage__mark">
                    {stage.state === "done" && <Icon name="check" size={13} />}
                    {stage.state === "active" && <span className="spinner" style={{ width: 12, height: 12 }} />}
                    {stage.state === "pending" && <span className="an-stage__dot" />}
                  </span>
                  <div className="an-stage__body">
                    <div className="an-stage__row">
                      <span style={{ color: stage.state === "pending" ? "var(--t7)" : "var(--t0)" }}>{stage.label}</span>
                      <span className="an-stage__detail">{stage.detail}</span>
                    </div>
                    <div className={`an-stage__bar ${stage.state === "active" ? "is-active" : ""}`}>
                      <span style={{ width: stage.state === "done" ? "100%" : "0%", background: "var(--t97)" }} />
                    </div>
                  </div>
                </div>
              ))}
            </div>
            <div className="an-note">TRACE's analysis is one request: the backend reports the files, symbols and relationships when it finishes, not while it runs.
              You can leave this screen — the analysis keeps running and the status in the top bar tracks it.</div>
          </div>
        </div>
      </div>
    </div>
  );
}

// -- analyzed repository --------------------------------------------------------------------------

const MAP_KINDS_SMALL = { module: true, class: true, function: true, method: true, external: true };
const MAP_KINDS_LARGE = { module: true, class: true, function: false, method: false, external: true };
const MAP_RELS = { imports: true, calls: true, inherits: true, contains: true, references: false };

function suggestions(model: RepoModel, top: Entity[]): string[] {
  const out: string[] = [];
  const first = top[0];
  const second = top.find((entity) => entity !== first && entity.kind !== first?.kind) ?? top[1];
  const module = model.entities.filter((entity) => entity.kind === "module" && !entity.isTest)
    .sort((a, b) => (model.inn.get(b.id)?.filter((l) => l.type === "imports").length ?? 0) - (model.inn.get(a.id)?.filter((l) => l.type === "imports").length ?? 0))[0];
  if (first) out.push(`Explain how ${first.qual} works.`);
  if (module) out.push(`Which components depend on ${module.qual}?`);
  if (second) out.push(`Where is ${second.qual} called?`);
  return out;
}

function RepositoryOverview({ model }: { model: RepoModel }) {
  const repo = useRepoState();
  const { navigate } = useRouter();
  const { layout, toggleRepoMenu } = useUi();
  const { runs, runtime } = useWorkspace();
  const { health } = useHealth();
  const actions = useActions();
  const chat = useChat();
  const [selected, setSelected] = useState<string | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [ask, setAsk] = useState("");
  const repository = repo.repository!;
  const meta = model.metadata;
  const analysis = repository.analysis;
  const archLayout = archLayoutOf(model);
  const statistics = runtime(repository.repository_id).info?.statistics ?? null;

  const drawable = model.counts.kinds.module + model.counts.kinds.class + model.counts.kinds.function + model.counts.kinds.method + model.counts.kinds.external;
  const kinds = drawable <= 600 ? MAP_KINDS_SMALL : MAP_KINDS_LARGE;
  const map = useMapSelection(model, archLayout, kinds, MAP_RELS, null);
  const focus = selected ?? hover;
  const roles = useFocusRoles(model, map.visible, MAP_RELS, focus, !!selected, null);
  const selectedEntity = selected ? model.byId.get(selected) ?? null : null;

  const k = model.counts.kinds;
  const l = model.counts.links;
  const totalFiles = meta.total_files ?? model.files.length;
  const sourceFiles = meta.source_files ?? model.files.filter((file) => file.isSource).length;
  const classModules = new Set(model.entities.filter((entity) => entity.kind === "class").map((entity) => entity.module)).size;
  const sourceLanguage = model.languages[0]?.name ?? "source";
  const metrics = [
    { label: "Files analyzed", value: formatNumber(sourceFiles), unit: `/ ${formatNumber(totalFiles)}`, color: "var(--t60)",
      sub: `${formatNumber(totalFiles - sourceFiles)} non-source · ${formatNumber(meta.skipped_count ?? 0)} skipped` },
    { label: "Functions", value: formatNumber(k.function + k.method), unit: "", color: "var(--t62)",
      sub: `${formatNumber(k.function)} functions · ${formatNumber(k.method)} methods` },
    { label: "Classes", value: formatNumber(k.class), unit: "", color: "var(--t61)", sub: `across ${formatNumber(classModules)} modules` },
    { label: "Symbols", value: formatNumber(statistics?.symbols ?? k.class + k.function + k.method), unit: "", color: "var(--t63)",
      sub: `in ${formatNumber(sourceFiles)} ${sourceLanguage === "Other" ? "source" : sourceLanguage} files${statistics ? " · incl. variables" : ""}` },
    { label: "Relationships", value: formatNumber(statistics?.total_edges ?? model.links.length), unit: "", color: "var(--t5)",
      sub: statistics ? `${formatNumber(statistics.edges_by_type.imports ?? 0)} imports · ${formatNumber(statistics.edges_by_type.calls ?? 0)} calls · ${formatNumber((statistics.edges_by_type.inherits ?? 0) + (statistics.edges_by_type.implements ?? 0))} inherits`
        : `${formatNumber(l.imports)} imports · ${formatNumber(l.calls)} calls · ${formatNumber(l.inherits)} inherits` },
  ];

  const hot = useMemo(() => model.entities.filter((entity) => SYMBOL_KINDS.has(entity.kind)).sort((a, b) => b.deg - a.deg || a.qual.localeCompare(b.qual)).slice(0, 6), [model]);
  const maxDeg = hot[0]?.deg || 1;
  const suggest = useMemo(() => suggestions(model, hot), [model, hot]);
  const recent = runs.filter((run) => run.repository_id === repository.repository_id || run.path === repository.path).slice(0, 4);
  const pathParts = repository.path.replace(/\\/g, "/").split("/").filter(Boolean);
  const parent = pathParts.length > 1 ? `${pathParts[pathParts.length - 2]}/` : "";

  const sendQuestion = (text: string) => {
    const question = text.trim();
    if (!question) { navigate("ai"); return; }
    chat.requestDraft(repository.repository_id, question, true);
    navigate("ai", { params: { new: "1" } });
  };

  const aiBadge = health.ai === "ready" ? (health.aiHealth?.provider === "mock" ? "MOCK" : (health.aiHealth?.provider ?? "AI").toUpperCase())
    : health.ai === "not_configured" ? "NOT CONFIGURED" : health.ai === "unavailable" ? "UNAVAILABLE" : "CHECKING";

  return (
    <div className="page" data-screen-label="Overview">
      <div className="page__inner stack-20">
        <section className="ov-head">
          <div className="ov-head__main">
            <Eyebrow>Repository · analyzed {relativeTime(repository.analyzed_at)}</Eyebrow>
            <div className="ov-head__title">
              <h1 className="h1 h1--30"><span style={{ color: "var(--t7)" }}>{parent}</span>{repository.name}</h1>
              <IconButton icon="updown" label="Switch repository" tip="Switch repository" size={30} iconSize={15} className="icon-btn--boxed" data-menu="toggle"
                          onClick={(event) => toggleRepoMenu(event.currentTarget.getBoundingClientRect())} />
            </div>
            <div className="ov-head__meta">
              <span><Icon name="folder" size={14} />{repository.path}</span>
              {analysis && <span data-tip="Analysis time + graph build time, as the backend measured them"><Icon name="clock" size={14} />{formatDuration(analysis.analysis_ms + analysis.build_ms)} · {analysis.analysis_id}</span>}
              {analysis?.truncated && <span style={{ color: "var(--t24)" }}><Icon name="alert" size={14} />partial: file limit reached</span>}
              {analysis && analysis.warnings.length > 0 && <span style={{ color: "var(--t35)" }}><Icon name="alert" size={14} />{analysis.warnings.length} warnings</span>}
            </div>
            <div className="ov-langs">
              <div className="ov-langs__bar">{model.languages.map((lang) => <span key={lang.name} style={{ width: `${lang.pct}%`, background: languageColor(lang.name === "Other" ? null : lang.name) }} />)}</div>
              {model.languages.map((lang) => (
                <span key={lang.name} className="ov-langs__item"><span className="ov-langs__swatch" style={{ background: languageColor(lang.name === "Other" ? null : lang.name) }} />
                  {lang.name} <span className="dim">{lang.pct < 1 ? "<1" : Math.round(lang.pct)}%</span></span>
              ))}
            </div>
          </div>
          <div className="ov-head__actions">
            <Button variant="primary" size="lg" icon="graph" onClick={() => navigate("arch")}>Explore architecture</Button>
            <Button size="lg" icon="code" onClick={() => navigate("source")}>Browse source</Button>
            <Button size="lg" icon="symbol" onClick={() => navigate("symbols")}>Find symbol</Button>
          </div>
        </section>

        <section className="metrics">
          {metrics.map((metric) => (
            <div key={metric.label} className="metric">
              <div className="eyebrow eyebrow--xs">{metric.label}</div>
              <div className="metric__value"><span>{metric.value}</span>{metric.unit && <span className="metric__unit">{metric.unit}</span>}</div>
              <div className="metric__sub">{metric.sub}</div>
              <span className="metric__line" style={{ background: `linear-gradient(90deg, ${metric.color}, transparent)` }} />
            </div>
          ))}
        </section>

        <section className="ov-grid" style={{ gridTemplateColumns: layout.vw >= 1240 ? "minmax(0,1fr) 360px" : "minmax(0,1fr)" }}>
          <div className="ov-map" style={{ height: layout.sm ? 400 : layout.vw >= 1240 ? 672 : 540 }}>
            <GraphCanvas viewKey="ov" label={`Architecture map of ${repository.name}`} nodes={map.nodes} roleOf={roles.roleOf} edges={map.edges}
                         focusActive={!!focus} highlight={roles.highlight} clusters={archLayout.clusters} compact fitPad={[70, 20, 56, 20]} maxFit={0.95}
                         clusterHighlight={focus ? model.byId.get(focus)?.cluster ?? null : null}
                         onClick={(id) => setSelected((current) => (current === id ? null : id))} onDoubleClick={actions.reveal}
                         onBackground={() => setSelected(null)} onHover={setHover}
                         onContext={(id, x, y) => { const entity = model.byId.get(id); if (entity) actions.entityMenu(entity, x, y); }} />
            <div className="ov-map__head">
              <div>
                <div className="eyebrow" style={{ color: "var(--t5)" }}>ARCHITECTURE MAP</div>
                <div className="ov-map__counts">{archLayout.clusters.length} clusters · {formatNumber(map.nodes.length)} entities
                  {map.deferred > 0 || kinds === MAP_KINDS_LARGE ? ` (functions and methods in the explorer)` : ""} · {formatNumber(map.edges.length)} relationships</div>
              </div>
              <Button size="sm" className="btn--glass" iconRight="arrow-r" onClick={() => navigate("arch")}>Open explorer</Button>
            </div>
            <span className="corner corner--tl" /><span className="corner corner--br" />
            {!selectedEntity && (
              <div className="ov-map__legend">
                <span><Icon name="module" size={12} style={{ color: "var(--t60)" }} />Module</span>
                <span><Icon name="class" size={12} style={{ color: "var(--t61)" }} />Class</span>
                {kinds.function && <span><Icon name="function" size={12} style={{ color: "var(--t62)" }} />Function</span>}
                <span><Icon name="package" size={12} style={{ color: "var(--t63)" }} />External</span>
                <span>· Click to trace · double-click to open</span>
              </div>
            )}
            {selectedEntity && (
              <div className="ov-map__info">
                <span className="ov-map__info-icon" style={{ color: KIND[selectedEntity.kind].color }}><Icon name={KIND[selectedEntity.kind].icon} size={15} /></span>
                <div className="ov-map__info-text">
                  <div className="mono ov-map__info-name">{displayName(selectedEntity)}</div>
                  <div className="mono ov-map__info-loc">{kindLabel(selectedEntity)} · {fullLocation(selectedEntity)}</div>
                </div>
                <span style={{ fontSize: 11.5, color: "var(--t5)" }}>{roles.outN} out</span>
                <span style={{ fontSize: 11.5, color: "var(--t67)" }}>{roles.inN} in</span>
                <Button variant="primary" size="sm" onClick={() => actions.reveal(selectedEntity.id)}>Inspect</Button>
                <IconButton icon="x" label="Clear selection" size={28} iconSize={14} onClick={() => setSelected(null)} />
              </div>
            )}
          </div>
          <div className="stack-20" style={{ minWidth: 0 }}>
            <div className="ask-card">
              <div className="ask-card__head">
                <svg width="26" height="26" viewBox="0 0 40 40" style={{ flex: "none" }} aria-hidden="true">
                  <circle cx="20" cy="20" r="17" fill="none" strokeDasharray="2 4" className="spin-18" style={{ stroke: "var(--t72)" }} />
                  <circle cx="20" cy="20" r="11" fill="none" strokeDasharray="18 52" className="spin-r-7" style={{ stroke: "var(--t73)" }} />
                  <circle cx="20" cy="20" r="5" style={{ fill: "var(--t74)" }} />
                </svg>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className="ask-card__title">Ask TRACE</div>
                  <div className="ask-card__sub">Answers cite the source they're based on</div>
                </div>
                <span className="tag-violet" data-tip={health.aiHealth?.model ? `Provider ${health.aiHealth.provider} · ${health.aiHealth.model}` : "AI provider status from GET /api/ai/health"}>{aiBadge}</span>
              </div>
              <div className="ask-card__field">
                <input value={ask} onChange={(event) => setAsk(event.target.value)}
                       onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); sendQuestion(ask); } }}
                       placeholder={hot[0] ? `How does ${hot[0].label} work?` : "Ask about this repository"} aria-label={`Ask a question about ${repository.name}`} />
                <button type="button" className="send-btn" aria-label="Ask" onClick={() => sendQuestion(ask)}><Icon name="send" size={15} /></button>
              </div>
              <div className="ask-card__sugg">
                {suggest.map((question) => (
                  <button key={question} type="button" onClick={() => sendQuestion(question)}>
                    <Icon name="sparkle" size={13} style={{ flex: "none", color: "var(--t23)" }} /><span>{question}</span>
                    <Icon name="chev-r" size={12} style={{ flex: "none", color: "var(--t7)" }} />
                  </button>
                ))}
              </div>
            </div>
            <div className="card card--list">
              <div className="card__head"><span className="eyebrow">MOST CONNECTED</span><span className="dim" style={{ fontSize: 11 }}>by relationships</span></div>
              <div className="hot">
                {hot.map((entity) => (
                  <button key={entity.id} type="button" className="hot__row" style={{ background: selected === entity.id ? "var(--t80)" : undefined }}
                          onClick={() => setSelected((current) => (current === entity.id ? null : entity.id))} onDoubleClick={() => actions.reveal(entity.id)}
                          onContextMenu={(event) => { event.preventDefault(); actions.entityMenu(entity, event.clientX, event.clientY); }}>
                    <Icon name={KIND[entity.kind].icon} size={13} style={{ color: KIND[entity.kind].color }} />
                    <span className="hot__label">{entity.qual}</span>
                    <span className="hot__bar"><span style={{ width: `${Math.round((entity.deg / maxDeg) * 100)}%` }} /></span>
                    <span className="hot__n">{entity.deg}</span>
                  </button>
                ))}
                {hot.length === 0 && <div className="card__empty">No symbols were extracted from this repository.</div>}
              </div>
            </div>
            <div className="card card--list">
              <div className="card__head"><span className="eyebrow">RECENT ANALYSES</span>
                <button type="button" className="link-btn link-btn--sm" onClick={() => navigate("history")}>View all</button></div>
              {recent.length === 0 && <div className="card__empty">No analyses recorded in this browser yet.</div>}
              <div className="runs-mini">
                {recent.map((run) => <RunRow key={run.run_id} run={run} onOpen={() => navigate("history", { params: { run: run.run_id } })} />)}
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

export function runMeta(run: AnalysisRun): string {
  if (run.status === "completed") return `${formatNumber(run.symbols)} symbols · ${formatNumber(run.relationships)} relationships`;
  if (run.status === "failed") return run.error_message ?? "The analysis failed";
  return "Stopped waiting for the backend";
}

export function runDuration(run: AnalysisRun): string {
  if (run.analysis_ms !== null && run.build_ms !== null) return formatDuration(run.analysis_ms + run.build_ms);
  if (run.finished_at) return formatDuration(Date.parse(run.finished_at) - Date.parse(run.started_at));
  return "—";
}

function RunRow({ run, onOpen }: { run: AnalysisRun; onOpen: () => void }) {
  const status = RUN_STATUS[run.status];
  return (
    <button type="button" className="runs-mini__row" onClick={onOpen}>
      <Icon name={status.icon} size={15} style={{ flex: "none", color: status.color }} />
      <span className="runs-mini__text">
        <span className="runs-mini__top"><span className="mono">{run.name}</span><span className="dim">{relativeTime(run.finished_at ?? run.started_at)}</span></span>
        <span className="runs-mini__meta">{runMeta(run)}</span>
      </span>
      <span className="mono dim" style={{ fontSize: 11 }}>{runDuration(run)}</span>
    </button>
  );
}
