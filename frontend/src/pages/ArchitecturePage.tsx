// Architecture Explorer: the whole analyzed graph (modules, classes, functions, methods, external
// packages) with entity and relationship filters, search, the inspector of the selection and its
// relationships. Selection is in the URL (#/arch?sel=<node id>).

import { useEffect, useMemo, useRef, useState } from "react";
import { useCanvasKeys, ZoomControls } from "../components/canvasControls";
import { Button, IconButton, SearchField } from "../components/controls";
import { GraphCanvas, type GraphApi, type HoverInfo } from "../components/GraphCanvas";
import { neighbourhood, useFocusRoles, useMapSelection } from "../components/graphFocus";
import { Icon } from "../components/Icon";
import { CountPair, EntityHeader, ExternalFacts, RelationGroups, Signature } from "../components/Inspector";
import { KIND, displayName, kindLabel, shortLocation } from "../components/kinds";
import { fuzzy, segments } from "../model/fuzzy";
import { degreeOf, type EntityKind, type LinkType, type RepoModel } from "../model/repoModel";
import { useActions } from "../state/actions";
import { archLayoutOf } from "../state/model";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi } from "../state/ui";
import { on } from "../utils/events";
import { formatNumber } from "../utils/format";

const ENTITY_KINDS: EntityKind[] = ["module", "class", "function", "method", "external"];
const REL_TYPES: Array<{ type: LinkType; label: string; color: string; dashed: boolean }> = [
  { type: "imports", label: "Imports", color: "var(--t60)", dashed: false },
  { type: "calls", label: "Calls", color: "var(--t62)", dashed: false },
  { type: "inherits", label: "Inherits", color: "var(--t61)", dashed: true },
  { type: "contains", label: "Contains", color: "var(--t7)", dashed: false },
  { type: "references", label: "References", color: "var(--t63)", dashed: true },
];
const DEFAULT_KINDS: Record<EntityKind, boolean> = { module: true, class: true, function: true, method: true, external: true, unresolved: false };
const DEFAULT_RELS: Record<LinkType, boolean> = { imports: true, calls: true, inherits: true, contains: true, references: false };

export function ArchitecturePage() {
  const { model } = useRepoState();
  return model ? <Architecture model={model} /> : null;
}

function Architecture({ model }: { model: RepoModel }) {
  const { route, navigate } = useRouter();
  const { layout, leftOpen, setLeftOpen, rightOpen, setRightOpen } = useUi();
  const actions = useActions();
  const graph = useRef<GraphApi | null>(null);
  const fromCanvas = useRef(false);
  const [kinds, setKinds] = useState(DEFAULT_KINDS);
  const [rels, setRels] = useState(DEFAULT_RELS);
  const [query, setQuery] = useState("");
  const [hover, setHover] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number | null>(null);
  const archLayout = archLayoutOf(model);
  const selParam = route.params.get("sel");
  const sel = selParam && model.byId.has(selParam) ? selParam : null;
  const selEntity = sel ? model.byId.get(sel)! : null;

  const select = (id: string | null) => {
    navigate("arch", { params: { sel: id }, replace: true });
    if (id) setRightOpen(true);
  };

  // A selected entity whose kind is filtered out becomes visible again.
  useEffect(() => {
    if (selEntity && kinds[selEntity.kind] === false) setKinds((current) => ({ ...current, [selEntity.kind]: true }));
  }, [selEntity, kinds]);

  const q = query.trim();
  const search = useMemo(() => {
    if (q.length < 2) return { matches: null as Set<string> | null, results: [] as Array<{ id: string; idx: number[] }> };
    const scored = model.entities
      .filter((entity) => ENTITY_KINDS.includes(entity.kind) && kinds[entity.kind] !== false && archLayout.pos.has(entity.id))
      .map((entity) => { const match = fuzzy(q, entity.qual); return match ? { id: entity.id, score: match.score, idx: match.idx } : null; })
      .filter((item): item is { id: string; score: number; idx: number[] } => item !== null)
      .sort((a, b) => b.score - a.score);
    return { matches: new Set(scored.slice(0, 400).map((item) => item.id)), results: scored.slice(0, 7) };
  }, [q, model, kinds, archLayout]);

  const focus = sel ?? hover;
  const extra = useMemo(() => {
    const ids = new Set<string>(neighbourhood(model, sel) ?? []);
    if (hover) ids.add(hover);
    for (const id of search.matches ?? []) ids.add(id);
    return ids;
  }, [model, sel, hover, search.matches]);
  const map = useMapSelection(model, archLayout, kinds, rels, extra);
  const roles = useFocusRoles(model, map.visible, rels, focus, !!sel, search.matches);

  useEffect(() => on("graph-fit", () => graph.current?.fit(true)), []);
  // Centre on selections made outside the canvas (reveal, search, inspector), not on clicks in it.
  useEffect(() => {
    if (sel && !fromCanvas.current) window.setTimeout(() => graph.current?.centerOn(sel, 1.05), 40);
    fromCanvas.current = false;
  }, [sel]);

  useCanvasKeys(graph, () => { if (!sel) return false; actions.openSource(sel); return true; },
                () => { if (!sel && !query) return false; select(null); setQuery(""); return true; });

  const describe = (id: string): HoverInfo | null => {
    const entity = model.byId.get(id);
    if (!entity) return null;
    const { inN, outN } = degreeOf(model, id);
    return { name: displayName(entity), type: kindLabel(entity), icon: KIND[entity.kind].icon, color: KIND[entity.kind].color,
             loc: entity.kind === "external" ? "outside the repository" : `${entity.file ?? ""}${entity.line && entity.kind !== "module" ? `:${entity.line}` : ""}`,
             ins: inN, outs: outN };
  };

  const filtered = ENTITY_KINDS.some((kind) => !kinds[kind]) || REL_TYPES.some((rel) => rels[rel.type] !== DEFAULT_RELS[rel.type]);
  const allOff = ENTITY_KINDS.every((kind) => !kinds[kind]);
  const total = ENTITY_KINDS.reduce((sum, kind) => sum + model.counts.kinds[kind], 0);
  const leftOverlay = !layout.leftDock;
  const rightOverlay = !layout.dock;

  return (
    <div className="screen" data-screen-label="Architecture">
      <aside aria-label="Graph filters" className={`panel-left ${leftOverlay ? "is-overlay" : ""} ${leftOverlay && leftOpen ? "is-open" : ""} panel-left--filters`}>
        <div>
          <div className="panel-label">ENTITIES</div>
          {ENTITY_KINDS.map((kind) => (
            <button key={kind} type="button" role="checkbox" aria-checked={kinds[kind]} className={`filter-row ${kinds[kind] ? "is-on" : ""}`}
                    onClick={() => setKinds((current) => ({ ...current, [kind]: !current[kind] }))}>
              <Icon name={KIND[kind].icon} size={14} style={{ flex: "none", color: KIND[kind].color }} />
              <span className="filter-row__label">{KIND[kind].plural}</span>
              <span className="filter-row__n">{formatNumber(model.counts.kinds[kind])}</span>
            </button>
          ))}
        </div>
        <div>
          <div className="panel-label">RELATIONSHIPS</div>
          {REL_TYPES.map((rel) => (
            <button key={rel.type} type="button" role="checkbox" aria-checked={rels[rel.type]} className={`filter-row ${rels[rel.type] ? "is-on" : ""}`}
                    onClick={() => setRels((current) => ({ ...current, [rel.type]: !current[rel.type] }))}>
              <span className="filter-row__line" style={{ borderTop: `1.5px ${rel.dashed ? "dashed" : "solid"} ${rel.color}` }} />
              <span className="filter-row__label">{rel.label}</span>
              <span className="filter-row__n">{formatNumber(model.counts.links[rel.type])}</span>
            </button>
          ))}
        </div>
        {filtered && <button type="button" className="reset-btn" onClick={() => { setKinds(DEFAULT_KINDS); setRels(DEFAULT_RELS); window.setTimeout(() => graph.current?.fit(true), 30); }}>Reset filters</button>}
        <div className="legend-box">
          <div className="panel-label" style={{ padding: 0 }}>READING THE GRAPH</div>
          <span><span className="legend-line" style={{ borderTopColor: "var(--t5)" }} />Outgoing from selection</span>
          <span><span className="legend-line" style={{ borderTopColor: "var(--t23)" }} />Incoming to selection</span>
          <span><span className="legend-line" style={{ borderTopStyle: "dashed", borderTopColor: "var(--t24)" }} />Search match</span>
          <span className="dim" style={{ lineHeight: 1.5 }}>Scroll to zoom · drag to pan · double-click a node to open its source</span>
        </div>
        <div className="panel-foot">
          {formatNumber(map.nodes.length)} of {formatNumber(total)} entities
          {map.deferred > 0 && <div className="panel-foot__note" data-tip="Large repository: functions and methods are drawn around the selection and for search matches, so the map stays fast.">{formatNumber(map.deferred)} functions and methods appear on selection or search</div>}
        </div>
      </aside>

      <section className="canvas-area">
        <GraphCanvas ref={graph} viewKey="arch" label="Architecture graph" nodes={map.nodes} roleOf={roles.roleOf} edges={map.edges}
                     edgeDim={search.matches ? (link) => !(search.matches!.has(link.s) && search.matches!.has(link.t)) : null}
                     focusActive={!!focus} highlight={roles.highlight} clusters={archLayout.clusters}
                     clusterHighlight={focus ? model.byId.get(focus)?.cluster ?? null : null} minimap fitPad={[72, 24, 40, 24]} maxFit={1.1}
                     onClick={(id) => { fromCanvas.current = true; select(id === sel ? null : id); }} onDoubleClick={actions.openSource} onBackground={() => { if (sel) select(null); }}
                     onHover={setHover} onZoom={setZoom} describe={describe}
                     onContext={(id, x, y) => { const entity = model.byId.get(id); if (entity) actions.entityMenu(entity, x, y); }}>
          <div className="canvas-top" data-graph-ui="1">
            {leftOverlay && <button type="button" className="glass-btn" aria-label="Filters" onClick={() => setLeftOpen(!leftOpen)}><Icon name="filter" size={16} /></button>}
            <div className="canvas-find">
              <SearchField value={query} onChange={setQuery} placeholder="Find in graph" aria-label="Find in graph" data-search="1" mono className="field--glass"
                           trailing={search.matches ? (
                             <>
                               <span className="canvas-find__n">{formatNumber(search.matches.size)} matches</span>
                               <IconButton icon="x" label="Clear search" size={22} iconSize={11} onClick={() => setQuery("")} />
                             </>
                           ) : null}
                           onKeyDown={(event) => {
                             if (event.key === "Enter" && search.results[0]) { event.preventDefault(); select(search.results[0].id); setQuery(""); }
                             if (event.key === "Escape") { setQuery(""); (event.target as HTMLInputElement).blur(); }
                           }} />
              {search.results.length > 0 && (
                <div className="canvas-find__results" role="listbox" aria-label="Matches">
                  {search.results.map((result) => {
                    const entity = model.byId.get(result.id)!;
                    return (
                      <button key={result.id} type="button" role="option" className="canvas-find__item" onClick={() => { select(result.id); setQuery(""); }}>
                        <Icon name={KIND[entity.kind].icon} size={12} style={{ flex: "none", color: KIND[entity.kind].color }} />
                        <span className="canvas-find__label">{segments(entity.qual, result.idx).map((seg, index) => <span key={index} className={seg.hit ? "hit" : undefined}>{seg.text}</span>)}</span>
                        <span className="canvas-find__loc">{entity.file ? entity.file.split("/").pop() : "external"}</span>
                      </button>
                    );
                  })}
                </div>
              )}
              {q.length >= 2 && search.results.length === 0 && <div className="canvas-find__results canvas-find__none">No entities match “{q}”.</div>}
            </div>
            <div style={{ flex: 1 }} />
            {rightOverlay && <button type="button" className="glass-btn" aria-label="Inspector" onClick={() => setRightOpen(!rightOpen)}><Icon name="panel-r" size={16} /></button>}
          </div>
          <ZoomControls graph={graph} zoom={zoom} />
          {allOff && (
            <div className="canvas-empty" data-graph-ui="1">
              <div className="canvas-empty__box">
                <Icon name="filter" size={20} style={{ color: "var(--t7)" }} />
                <div className="canvas-empty__title">Every entity type is filtered out</div>
                <Button variant="primary" size="sm" onClick={() => setKinds(DEFAULT_KINDS)}>Reset filters</Button>
              </div>
            </div>
          )}
          {!allOff && map.nodes.length === 0 && (
            <div className="canvas-empty" data-graph-ui="1">
              <div className="canvas-empty__box">
                <Icon name="graph" size={20} style={{ color: "var(--t7)" }} />
                <div className="canvas-empty__title">No entities to draw</div>
                <div className="dim" style={{ fontSize: 12.5, maxWidth: 300 }}>The analysis found no source modules or symbols in this repository.</div>
              </div>
            </div>
          )}
        </GraphCanvas>
      </section>

      <aside aria-label="Inspector" className={`panel-right ${rightOverlay ? "is-overlay" : ""} ${rightOverlay && rightOpen ? "is-open" : ""}`}>
        <div className="panel-bar">
          <span className="panel-label" style={{ padding: 0 }}>INSPECTOR</span>
          <div style={{ display: "flex", gap: 4 }}>
            {selEntity && <IconButton icon="x" label="Clear selection" tip="Clear selection · Esc" onClick={() => select(null)} />}
            {rightOverlay && <IconButton icon="chev-r" label="Close inspector" onClick={() => setRightOpen(false)} />}
          </div>
        </div>
        {!selEntity && (
          <div className="ins-empty">
            <span className="ins-empty__ring"><Icon name="target" size={20} /></span>
            <div className="ins-empty__title">Nothing selected</div>
            <div className="ins-empty__text">Click a node to trace what it calls, imports and inherits — and what depends on it.</div>
          </div>
        )}
        {selEntity && (
          <div className="ins-body" key={selEntity.id}>
            <EntityHeader entity={selEntity} />
            <CountPair model={model} entity={selEntity} />
            <ExternalFacts entity={selEntity} />
            <Signature entity={selEntity} />
            <div className="btn-row">
              {selEntity.kind !== "external" && selEntity.file && <Button variant="primary" size="sm" icon="code" className="btn--grow" onClick={() => actions.openSource(selEntity.id)}>Source</Button>}
              <Button size="sm" icon="deps" className="btn--grow" onClick={() => actions.showDeps(selEntity.id)}>Impact</Button>
              <Button variant="ai" size="sm" icon="ai" className="btn--grow" onClick={() => actions.ask(selEntity.id)}>Ask</Button>
            </div>
            <RelationGroups model={model} entity={selEntity} direction="out" onPick={(id) => select(id)} />
            <RelationGroups model={model} entity={selEntity} direction="in" onPick={(id) => select(id)} />
            {selEntity.file && <div className="ins-foot mono">{shortLocation(selEntity)}</div>}
          </div>
        )}
      </aside>
    </div>
  );
}
