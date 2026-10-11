// Symbol Explorer: every class, function and method TRACE extracted, fuzzy search, kind filter, sort
// by references, and the selection's signature, source preview (GET /api/source) and relationships.
// The list is windowed so repositories with thousands of symbols stay fast. URL: #/symbols?sel=…

import { useEffect, useMemo, useRef, useState } from "react";
import { CodeView, useCodeLines } from "../components/CodeView";
import { Button, IconButton, SearchField, Spinner } from "../components/controls";
import { Icon } from "../components/Icon";
import { RelationGroups, Signature } from "../components/Inspector";
import { KIND, displayName, fullLocation, kindLabel } from "../components/kinds";
import { fuzzy, segments } from "../model/fuzzy";
import { degreeOf, SYMBOL_KINDS, type Entity, type RepoModel } from "../model/repoModel";
import { useActions } from "../state/actions";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useSourceRange } from "../state/source";
import { isTyping, useUi } from "../state/ui";
import { formatNumber } from "../utils/format";

const ROW = 38;
type KindFilter = "all" | "class" | "function" | "method";
type Sort = "refs" | "name" | "file";

export function SymbolsPage() {
  const { model, repository } = useRepoState();
  return model && repository ? <Symbols model={model} scope={repository.analysis?.analysis_id ?? repository.analyzed_at ?? ""} /> : null;
}

function Symbols({ model, scope }: { model: RepoModel; scope: string }) {
  const { route, navigate } = useRouter();
  const { layout, rightOpen, setRightOpen } = useUi();
  const actions = useActions();
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState<KindFilter>("all");
  const [sort, setSort] = useState<Sort>("refs");
  const selParam = route.params.get("sel");
  const sel = selParam && model.byId.has(selParam) && SYMBOL_KINDS.has(model.byId.get(selParam)!.kind) ? selParam : null;
  const select = (id: string | null) => { navigate("symbols", { params: { sel: id }, replace: true }); if (id) setRightOpen(true); };

  const all = useMemo(() => model.entities.filter((entity) => SYMBOL_KINDS.has(entity.kind)), [model]);
  const degrees = useMemo(() => new Map(all.map((entity) => [entity.id, degreeOf(model, entity.id)])), [all, model]);
  const q = query.trim();
  const rows = useMemo(() => {
    const list = all.filter((entity) => kind === "all" || entity.kind === kind)
      .map((entity) => ({ entity, match: q ? fuzzy(q, entity.qual) : { score: 0, idx: [] } }))
      .filter((row): row is { entity: Entity; match: { score: number; idx: number[] } } => row.match !== null);
    if (q) list.sort((a, b) => b.match.score - a.match.score);
    else if (sort === "name") list.sort((a, b) => a.entity.qual.localeCompare(b.entity.qual));
    else if (sort === "file") list.sort((a, b) => (a.entity.file ?? "").localeCompare(b.entity.file ?? "") || (a.entity.line ?? 0) - (b.entity.line ?? 0));
    else list.sort((a, b) => degrees.get(b.entity.id)!.inN - degrees.get(a.entity.id)!.inN || b.entity.deg - a.entity.deg || a.entity.qual.localeCompare(b.entity.qual));
    return list;
  }, [all, kind, q, sort, degrees]);

  // Windowing.
  const list = useRef<HTMLDivElement | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(600);
  useEffect(() => {
    const element = list.current;
    if (!element) return;
    const observer = new ResizeObserver(() => setHeight(element.clientHeight));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const first = Math.max(0, Math.floor(scrollTop / ROW) - 8);
  const last = Math.min(rows.length, Math.ceil((scrollTop + height) / ROW) + 8);

  const index = sel ? rows.findIndex((row) => row.entity.id === sel) : -1;
  const ensureVisible = (i: number) => {
    const element = list.current;
    if (!element) return;
    const top = i * ROW;
    if (top < element.scrollTop) element.scrollTop = top;
    else if (top + ROW > element.scrollTop + element.clientHeight) element.scrollTop = top + ROW - element.clientHeight;
  };
  useEffect(() => {
    if (index >= 0) ensureVisible(index);
    // only when the selection changes
  }, [sel]);

  const move = (step: number) => {
    if (!rows.length) return;
    const next = Math.max(0, Math.min(rows.length - 1, (index < 0 ? -1 : index) + step));
    select(rows[next]!.entity.id);
    ensureVisible(next);
  };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const fromSearch = (event.target as HTMLElement | null)?.getAttribute?.("data-search") === "symbols";
      if (isTyping(event) && !fromSearch) return;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); move(event.key === "ArrowDown" ? 1 : -1); }
      else if (event.key === "Enter" && sel) { event.preventDefault(); actions.openSource(sel); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const counts: Record<KindFilter, number> = {
    all: all.length, class: all.filter((e) => e.kind === "class").length, function: all.filter((e) => e.kind === "function").length,
    method: all.filter((e) => e.kind === "method").length,
  };
  const selEntity = sel ? model.byId.get(sel)! : null;
  const rightOverlay = !layout.dock;

  return (
    <div className="screen" data-screen-label="Symbols">
      <section className="sym-main">
        <div className="sym-toolbar">
          <SearchField value={query} onChange={(value) => { setQuery(value); list.current && (list.current.scrollTop = 0); }}
                       placeholder="Fuzzy-find a symbol — letters in order, e.g. “gsvc”" aria-label="Search symbols" data-search="symbols"
                       mono size="lg" iconColor="var(--t5)" className="sym-toolbar__search" trailing={<span className="kbd">/</span>} />
          <div role="radiogroup" aria-label="Kind" className="seg seg--md seg--kinds">
            {(["all", "class", "function", "method"] as KindFilter[]).map((value) => (
              <button key={value} type="button" role="radio" aria-checked={kind === value} className="seg__btn seg__btn--kind" onClick={() => setKind(value)}>
                {value === "all" ? "All" : KIND[value].plural}<span className="seg__n">{formatNumber(counts[value])}</span>
              </button>
            ))}
          </div>
          <select value={sort} onChange={(event) => setSort(event.target.value as Sort)} aria-label="Sort" className="select">
            <option value="refs">Most referenced</option>
            <option value="name">Name</option>
            <option value="file">File</option>
          </select>
          {rightOverlay && <IconButton icon="panel-r" label="Show details" size={34} iconSize={15} className="icon-btn--boxed" onClick={() => setRightOpen(!rightOpen)} />}
        </div>
        <div className="sym-head"><span>{formatNumber(rows.length)} symbols</span><span>Kind</span><span>Location</span><span style={{ textAlign: "right" }}>In</span><span style={{ textAlign: "right" }}>Out</span></div>
        <div ref={list} role="listbox" aria-label="Symbols" aria-activedescendant={sel ? `sym-${sel}` : undefined} className="sym-list"
             onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}>
          <div style={{ height: rows.length * ROW, position: "relative" }}>
            {rows.slice(first, last).map((row, offset) => {
              const entity = row.entity;
              const position = first + offset;
              const selected = entity.id === sel;
              const degree = degrees.get(entity.id)!;
              return (
                <div key={entity.id} id={`sym-${entity.id}`} role="option" aria-selected={selected} className={`sym-row ${selected ? "is-sel" : ""}`}
                     style={{ position: "absolute", top: position * ROW, left: 0, right: 0 }}
                     onClick={() => select(entity.id)} onDoubleClick={() => actions.openSource(entity.id)}
                     onContextMenu={(event) => { event.preventDefault(); actions.entityMenu(entity, event.clientX, event.clientY); }}>
                  <span className="sym-row__name">
                    <Icon name={KIND[entity.kind].icon} size={13} style={{ flex: "none", color: KIND[entity.kind].color }} />
                    <span className="sym-row__label">{segments(entity.qual, row.match.idx).map((seg, i) => <span key={i} className={seg.hit ? "hit" : undefined}>{seg.text}</span>)}</span>
                  </span>
                  <span className="sym-row__kind">{kindLabel(entity)}</span>
                  <span className="sym-row__loc">{entity.file}{entity.line ? `:${entity.line}` : ""}</span>
                  <span className="sym-row__in">{degree.inN}</span>
                  <span className="sym-row__out">{degree.outN}</span>
                </div>
              );
            })}
          </div>
          {rows.length === 0 && (
            <div className="empty" style={{ padding: "60px 20px" }}>
              <span className="empty__icon empty__icon--neutral"><Icon name="symbol" size={18} /></span>
              <div className="empty__title">{q ? `No symbols match “${q}”` : "No symbols of this kind"}</div>
              <div className="empty__body">{q ? "Fuzzy search matches letters in order across the qualified name." : "TRACE extracted none from this repository."}</div>
              {q && <Button size="sm" onClick={() => { setQuery(""); setKind("all"); }}>Clear search</Button>}
            </div>
          )}
        </div>
      </section>
      <aside aria-label="Symbol details" className={`panel-right ${rightOverlay ? "is-overlay" : ""} ${rightOverlay && rightOpen ? "is-open" : ""}`}>
        {rightOverlay && <div className="panel-close"><IconButton icon="x" label="Close details" onClick={() => setRightOpen(false)} /></div>}
        {!selEntity && <div className="ins-hint" style={{ padding: "48px 24px" }}>Select a symbol to see its signature, source and references.</div>}
        {selEntity && <SymbolDetails key={selEntity.id} model={model} entity={selEntity} scope={scope} onPick={select} />}
      </aside>
    </div>
  );
}

function SymbolDetails({ model, entity, scope, onPick }: { model: RepoModel; entity: Entity; scope: string; onPick: (id: string) => void }) {
  const actions = useActions();
  const start = entity.line;
  const end = start ? Math.min(entity.end ?? start + 12, start + 22) : null;
  const preview = useSourceRange(model.repositoryId, entity.file, start, end, scope);
  const code = useCodeLines(preview.lines, entity.language, entity.file, model, entity.id, "");
  const more = entity.end && start && entity.end > start + 22 ? entity.end - start - 22 : 0;
  // Modules and external packages are not in this list: show them in the graph instead.
  const pick = (id: string) => (SYMBOL_KINDS.has(model.byId.get(id)?.kind ?? "module") ? onPick(id) : actions.reveal(id));
  return (
    <div className="ins-body">
      <div className="ins-head ins-head--md">
        <span className="ins-head__tile" style={{ color: KIND[entity.kind].color }}><Icon name={KIND[entity.kind].icon} size={16} /></span>
        <div className="ins-head__text">
          <div className="ins-head__name">{displayName(entity)}</div>
          <div className="ins-head__loc mono">{fullLocation(entity)}</div>
        </div>
      </div>
      <Signature entity={entity} />
      <div className="preview">
        {preview.status === "loading" && <div className="preview__state"><Spinner size={12} />Reading source…</div>}
        {preview.status === "error" && preview.error && <div className="preview__state preview__state--error">{preview.error.title}: {preview.error.reason}</div>}
        {preview.lines.length > 0 && <div className="preview__code"><CodeView lines={code.lines} defLine={start} compact /></div>}
        {more > 0 && <div className="preview__more">{more} more lines</div>}
        {preview.changed && <div className="preview__more" style={{ color: "var(--t35)" }}>Changed since the analysis</div>}
      </div>
      <div className="btn-row">
        <Button variant="primary" size="sm" className="btn--grow" onClick={() => actions.openSource(entity.id)}>Open source</Button>
        <Button size="sm" className="btn--grow" onClick={() => actions.reveal(entity.id)}>Show in graph</Button>
      </div>
      <RelationGroups model={model} entity={entity} direction="in" onPick={pick} />
      <RelationGroups model={model} entity={entity} direction="out" onPick={pick} />
    </div>
  );
}
