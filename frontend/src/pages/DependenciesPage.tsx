// Dependency Explorer: modules in rows by import depth (from the backend's resolved `imports` edges),
// external packages and unresolved imports in the last row. Selecting a module traces what it depends
// on and everything that would be reached by a change to it. URL: #/deps?sel=<node id>

import { useEffect, useMemo, useRef, useState } from "react";
import { useCanvasKeys, ZoomControls } from "../components/canvasControls";
import { Button, IconButton } from "../components/controls";
import { GraphCanvas, type CanvasNode, type GraphApi, type HighlightRole, type HoverInfo, type Role } from "../components/GraphCanvas";
import { Icon } from "../components/Icon";
import { KIND, kindLabel } from "../components/kinds";
import { reach } from "../model/layout";
import type { Entity, Link, RepoModel } from "../model/repoModel";
import { useActions } from "../state/actions";
import { depLayoutOf } from "../state/model";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useUi } from "../state/ui";
import { on } from "../utils/events";
import { formatNumber } from "../utils/format";

type Direction = "both" | "out" | "in";
type Depth = "1" | "all";

export function DependenciesPage() {
  const { model } = useRepoState();
  return model ? <Dependencies model={model} /> : null;
}

interface ImpactItem {
  entity: Entity;
  depth: number;
}

function Dependencies({ model }: { model: RepoModel }) {
  const { route, navigate } = useRouter();
  const { layout, rightOpen, setRightOpen } = useUi();
  const actions = useActions();
  const graph = useRef<GraphApi | null>(null);
  const fromCanvas = useRef(false);
  const [direction, setDirection] = useState<Direction>("both");
  const [depth, setDepth] = useState<Depth>("all");
  const [showExternal, setShowExternal] = useState(true);
  const [showTests, setShowTests] = useState(true);
  const [query, setQuery] = useState("");
  const [zoom, setZoom] = useState<number | null>(null);
  const deps = depLayoutOf(model);
  const selParam = route.params.get("sel");
  const sel = selParam && deps.byId.has(selParam) ? selParam : null;
  const selEntity = sel ? deps.byId.get(sel)!.entity : null;

  const select = (id: string | null) => {
    navigate("deps", { params: { sel: id }, replace: true });
    if (id) setRightOpen(true);
  };

  const hidden = (entity: Entity) => (!showExternal && (entity.kind === "external" || entity.kind === "unresolved"))
    || (!showTests && entity.isTest && entity.id !== sel);

  const maxDepth = depth === "1" ? 1 : Number.POSITIVE_INFINITY;
  const down = useMemo(() => (sel && direction !== "in" ? reach(deps.edges, sel, "down", maxDepth) : new Map<string, number>()),
    [deps, sel, direction, maxDepth]);
  const up = useMemo(() => (sel && direction !== "out" ? reach(deps.edges, sel, "up", maxDepth) : new Map<string, number>()),
    [deps, sel, direction, maxDepth]);

  const q = query.trim().toLowerCase();
  const matches = useMemo(() => (q.length > 1
    ? new Set(deps.nodes.filter((node) => node.entity.qual.toLowerCase().includes(q)).map((node) => node.entity.id)) : null), [deps, q]);

  const nodes = useMemo<CanvasNode[]>(() => deps.nodes.filter((node) => !hidden(node.entity))
    .map((node) => ({ id: node.entity.id, entity: node.entity, x: node.x, y: node.y, w: node.w })),
  // hidden() reads the two toggles and the selection
  [deps, showExternal, showTests, sel]);
  const visible = useMemo(() => new Set(nodes.map((node) => node.id)), [nodes]);
  const edges = useMemo(() => deps.edges.filter((link) => visible.has(link.s) && visible.has(link.t)), [deps, visible]);

  const roleOf = (id: string): Role => {
    if (sel) {
      if (id === sel) return "sel";
      if (up.has(id)) return "in";
      if (down.has(id)) return "out";
      return matches?.has(id) ? "match" : "dim";
    }
    if (matches) return matches.has(id) ? "match" : "dim";
    return "";
  };

  const highlight = useMemo(() => {
    if (!sel) return [];
    const out: Array<{ link: Link; role: HighlightRole }> = [];
    for (const link of edges) {
      if ((link.t === sel || up.has(link.t)) && up.has(link.s)) out.push({ link, role: "in" });
      else if ((link.s === sel || down.has(link.s)) && down.has(link.t)) out.push({ link, role: "out" });
    }
    return out;
  }, [edges, sel, up, down]);

  useEffect(() => on("graph-fit", () => graph.current?.fit(true)), []);
  useEffect(() => {
    if (sel && !fromCanvas.current) window.setTimeout(() => graph.current?.centerOn(sel, 0.9), 40);
    fromCanvas.current = false;
  }, [sel]);
  useCanvasKeys(graph, () => {
    if (!sel || !selEntity || selEntity.kind === "external") return false;
    actions.openSource(sel);
    return true;
  }, () => {
    if (!sel && !query) return false;
    select(null);
    setQuery("");
    return true;
  });

  const describe = (id: string): HoverInfo | null => {
    const entity = model.byId.get(id);
    if (!entity) return null;
    const loc = entity.kind === "external" ? `external package · imported as ${entity.names.slice(0, 2).join(", ") || entity.label}`
      : entity.kind === "unresolved" ? `unresolved import in ${entity.file ?? "?"}${entity.line ? `:${entity.line}` : ""}` : entity.file ?? "";
    return { name: entity.kind === "module" ? entity.qual : entity.label, type: kindLabel(entity), icon: KIND[entity.kind].icon,
             color: KIND[entity.kind].color, loc, ins: 0, outs: 0 };
  };

  const impact = useMemo(() => {
    if (!selEntity) return null;
    const list = (map: Map<string, number>): ImpactItem[] => [...map.entries()]
      .map(([id, d]) => ({ entity: model.byId.get(id)!, depth: d }))
      .filter((item) => item.entity && !hidden(item.entity))
      .sort((a, b) => a.depth - b.depth || a.entity.qual.localeCompare(b.entity.qual));
    const upList = list(up);
    const downList = list(down);
    const tests = upList.filter((item) => item.entity.isTest).length;
    const risk = upList.length >= 6 ? { label: "High blast radius", color: "var(--t84)", bg: "var(--t89)" }
      : upList.length >= 3 ? { label: "Moderate blast radius", color: "var(--t35)", bg: "var(--t230)" }
        : { label: "Contained", color: "var(--t97)", bg: "var(--t231)" };
    return { up: upList, down: downList, direct: upList.filter((item) => item.depth === 1).length, tests, risk };
  }, [selEntity, up, down, model, showExternal, showTests]);

  const moduleCount = nodes.filter((node) => node.entity.kind === "module").length;
  const rightOverlay = !layout.dock;
  const dirOptions: Array<[Direction, string]> = [["both", "Both"], ["out", "Dependencies"], ["in", "Dependents"]];
  const depthOptions: Array<[Depth, string]> = [["1", "Direct"], ["all", "Transitive"]];

  return (
    <div className="screen" data-screen-label="Dependencies">
      <section className="canvas-area canvas-area--deps">
        <div className="deps-toolbar">
          <div className="field field--sm deps-toolbar__find">
            <Icon name="search" size={13} style={{ color: "var(--t7)", flex: "none" }} />
            <input data-search="1" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Find module" aria-label="Find module"
                   className="field__input mono" autoComplete="off" spellCheck={false}
                   onKeyDown={(event) => {
                     if (event.key === "Enter" && matches?.size) { const first = [...matches][0]!; select(first); }
                     if (event.key === "Escape") { setQuery(""); event.currentTarget.blur(); }
                   }} />
            {matches && <span className="deps-toolbar__n">{matches.size}</span>}
          </div>
          <div role="group" aria-label="Direction" className="seg seg--sm">
            {dirOptions.map(([value, label]) => (
              <button key={value} type="button" aria-pressed={direction === value} className="seg__btn" onClick={() => setDirection(value)}>{label}</button>
            ))}
          </div>
          <div role="group" aria-label="Depth" className="seg seg--sm">
            {depthOptions.map(([value, label]) => (
              <button key={value} type="button" aria-pressed={depth === value} className="seg__btn" onClick={() => setDepth(value)}>{label}</button>
            ))}
          </div>
          <button type="button" role="switch" aria-checked={showExternal} className={`toggle-chip ${showExternal ? "" : "is-off"}`} onClick={() => setShowExternal(!showExternal)}>
            <Icon name="package" size={13} style={{ color: "var(--t63)" }} />External
          </button>
          <button type="button" role="switch" aria-checked={showTests} className={`toggle-chip ${showTests ? "" : "is-off"}`} onClick={() => setShowTests(!showTests)}>
            <Icon name="check-circle" size={13} style={{ color: "var(--t7)" }} />Tests
          </button>
          <div style={{ flex: 1 }} />
          <span className="deps-toolbar__stats">{formatNumber(moduleCount)} modules · {formatNumber(edges.length)} imports · {deps.layers} {deps.layers === 1 ? "layer" : "layers"}</span>
          {rightOverlay && <IconButton icon="panel-r" label="Impact panel" size={32} iconSize={15} className="icon-btn--boxed" onClick={() => setRightOpen(!rightOpen)} />}
        </div>
        <div className="canvas-area__body">
          <GraphCanvas ref={graph} viewKey="deps" mode="deps" label="Module dependency graph" nodes={nodes} roleOf={roleOf} edges={edges}
                       edgeDim={!sel && matches ? (link) => !(matches.has(link.s) && matches.has(link.t)) : null}
                       focusActive={!!sel} highlight={highlight} rowLabels={deps.rowLabels} minimap fitPad={[70, 30, 40, 30]} maxFit={1.1}
                       onClick={(id) => { fromCanvas.current = true; select(id === sel ? null : id); }}
                       onDoubleClick={actions.openSource} onBackground={() => { if (sel) select(null); }} onZoom={setZoom} describe={describe}
                       onContext={(id, x, y) => { const entity = model.byId.get(id); if (entity) actions.entityMenu(entity, x, y); }}>
            <div className="deps-legend" data-graph-ui="1">
              <span><span className="legend-line" style={{ borderTopColor: "var(--t5)" }} />Depends on</span>
              <span><span className="legend-line" style={{ borderTopColor: "var(--t23)" }} />Depended on by</span>
              <span><span className="legend-line" style={{ borderTopStyle: "dashed", borderTopColor: "var(--t24)" }} />Unresolved</span>
            </div>
            <ZoomControls graph={graph} zoom={zoom} />
            {nodes.length === 0 && (
              <div className="canvas-empty" data-graph-ui="1">
                <div className="canvas-empty__box">
                  <Icon name="deps" size={20} style={{ color: "var(--t7)" }} />
                  <div className="canvas-empty__title">{deps.nodes.length ? "Everything is filtered out" : "No modules to draw"}</div>
                  <div className="dim" style={{ fontSize: 12.5, maxWidth: 320 }}>
                    {deps.nodes.length ? "Show external packages or tests again." : "The analysis found no source modules or imports in this repository."}
                  </div>
                  {deps.nodes.length > 0 && <Button variant="primary" size="sm" onClick={() => { setShowExternal(true); setShowTests(true); }}>Show all</Button>}
                </div>
              </div>
            )}
          </GraphCanvas>
        </div>
      </section>

      <aside aria-label="Impact analysis" className={`panel-right ${rightOverlay ? "is-overlay" : ""} ${rightOverlay && rightOpen ? "is-open" : ""}`}>
        <div className="panel-bar">
          <span className="panel-label" style={{ padding: 0 }}>IMPACT</span>
          <div style={{ display: "flex", gap: 4 }}>
            {selEntity && <IconButton icon="x" label="Clear selection" tip="Clear selection · Esc" onClick={() => select(null)} />}
            {rightOverlay && <IconButton icon="chev-r" label="Close panel" onClick={() => setRightOpen(false)} />}
          </div>
        </div>
        {!selEntity && (
          <div className="ins-empty">
            <span className="ins-empty__ring ins-empty__ring--violet"><Icon name="deps" size={20} /></span>
            <div className="ins-empty__title">Select a module</div>
            <div className="ins-empty__text">See what it depends on and every module a change to it would reach.</div>
          </div>
        )}
        {selEntity && impact && (
          <div className="ins-body" key={selEntity.id}>
            <div className="ins-head ins-head--md">
              <span className="ins-head__tile" style={{ color: KIND[selEntity.kind].color }}><Icon name={KIND[selEntity.kind].icon} size={16} /></span>
              <div className="ins-head__text">
                <div className="ins-head__name mono">{selEntity.label}</div>
                <div className="ins-head__loc mono">{selEntity.kind === "external" ? "External package" : selEntity.file}</div>
              </div>
            </div>
            {selEntity.kind === "unresolved" && (
              <div className="ins-warn">
                <Icon name="alert" size={14} style={{ flex: "none", marginTop: 1 }} />
                <span>TRACE found an import of <span className="mono">{selEntity.label}</span> in <span className="mono">{selEntity.file}{selEntity.line ? `:${selEntity.line}` : ""}</span> but could not resolve its target statically, so it is not linked.</span>
              </div>
            )}
            <div className="count-pair">
              <div><div className="count-pair__n" style={{ color: "var(--t67)" }}>{impact.up.length}</div><div className="count-pair__l">dependents · {impact.direct} direct</div></div>
              <div><div className="count-pair__n" style={{ color: "var(--t5)" }}>{impact.down.length}</div><div className="count-pair__l">dependencies</div></div>
            </div>
            {direction !== "out" && (
              <span className="risk-tag" style={{ background: impact.risk.bg, color: impact.risk.color }}
                    data-tip={`${impact.up.length} ${depth === "1" ? "direct " : ""}dependents in the import graph${showTests ? "" : " (tests hidden)"}`}>
                <span className="dot dot--6" style={{ background: impact.risk.color }} />{impact.risk.label} · {impact.tests} test {impact.tests === 1 ? "module" : "modules"} affected
              </span>
            )}
            <div className="btn-row">
              {selEntity.file && selEntity.kind !== "external" && <Button size="sm" className="btn--grow" onClick={() => actions.openSource(selEntity.id)}>Open source</Button>}
              {selEntity.kind !== "unresolved" && <Button variant="ai" size="sm" icon="ai" className="btn--grow" onClick={() => actions.askImpact(selEntity.id)}>Explain impact</Button>}
            </div>
            {direction !== "out" && (
              <ImpactList title="← DEPENDED ON BY" tone="in" items={impact.up} empty="Nothing in the analysis imports this." onPick={select} />
            )}
            {direction !== "in" && (
              <ImpactList title="→ DEPENDS ON" tone="out" items={impact.down}
                          empty={selEntity.kind === "external" ? "External packages are not analyzed." : "No imports resolved for this module."} onPick={select} />
            )}
          </div>
        )}
      </aside>
    </div>
  );
}

const PAGE = 60;

function ImpactList({ title, tone, items, empty, onPick }: {
  title: string; tone: "in" | "out"; items: ImpactItem[]; empty: string; onPick: (id: string) => void;
}) {
  const { entityMenu } = useActions();
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, PAGE);
  return (
    <div className={`rel-group rel-group--${tone}`}>
      <div className="rel-group__head"><span>{title}</span><span>{items.length}</span></div>
      {items.length === 0 && <div className="rel-empty">{empty}</div>}
      {shown.map(({ entity, depth }) => (
        <button key={entity.id} type="button" className="rel-item" onClick={() => onPick(entity.id)}
                onContextMenu={(event) => { event.preventDefault(); entityMenu(entity, event.clientX, event.clientY); }}
                title={entity.kind === "module" ? entity.qual : entity.label}>
          <Icon name={KIND[entity.kind].icon} size={11} style={{ color: KIND[entity.kind].color, flex: "none" }} />
          <span className="rel-item__label">{entity.kind === "module" ? entity.qual : entity.label}</span>
          <span className="rel-item__loc" style={{ color: depth === 1 ? "var(--t0)" : undefined }}>{depth === 1 ? "direct" : `depth ${depth}`}</span>
        </button>
      ))}
      {items.length > PAGE && (
        <button type="button" className="rel-more" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${items.length}`}</button>
      )}
    </div>
  );
}
