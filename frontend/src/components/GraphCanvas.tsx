// The graph canvas of the design (architecture map, overview map, dependency explorer): an SVG with
// dot grid, cluster outlines, curved edges with arrows, kind-specific node glyphs, selection rings,
// animated flow on the selection's relationships, a minimap, and pan/zoom/fit.
//
// Built for real repositories: the base edges are batched into one path per relationship type (a few
// DOM nodes for thousands of edges), only the selection's edges are drawn one by one, node glyphs are
// memoized, and pan/zoom update the transform directly instead of re-rendering.

import {
  forwardRef, memo, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import type { Entity, Link } from "../model/repoModel";
import { HULL, NODE_RADIUS, type ClusterInfo, type RowLabel } from "../model/layout";
import { useSettings, prefersReducedMotion } from "../state/settings";
import { Icon, type IconName } from "./Icon";
import { KIND } from "./kinds";

export type Role = "" | "sel" | "hover" | "out" | "in" | "both" | "ctx" | "match" | "dim";
export type HighlightRole = "out" | "in" | "ctx";

export interface CanvasNode {
  id: string;
  entity: Entity;
  x: number;
  y: number;
  /** Width of a dependency-view node (rounded rectangle); absent for circles. */
  w?: number;
}

export interface HoverInfo {
  name: string;
  type: string;
  icon: IconName;
  color: string;
  loc: string;
  ins: number;
  outs: number;
}

export interface GraphApi {
  fit: (animate?: boolean) => void;
  zoomBy: (factor: number) => void;
  reset: () => void;
  panBy: (dx: number, dy: number) => void;
  centerOn: (id: string, minZoom?: number) => void;
}

interface GraphCanvasProps {
  /** Key of the remembered view (each screen keeps its own pan and zoom). */
  viewKey: string;
  mode?: "arch" | "deps";
  label: string;
  nodes: CanvasNode[];
  roleOf: (id: string) => Role;
  /** Edges between visible nodes. */
  edges: Link[];
  /** For search: base edges outside the matches are dimmed. */
  edgeDim?: ((link: Link) => boolean) | null;
  /** A selection or hover is active: base edges recede. */
  focusActive: boolean;
  highlight: Array<{ link: Link; role: HighlightRole }>;
  clusters?: ClusterInfo[] | null;
  clusterHighlight?: string | null;
  rowLabels?: RowLabel[] | null;
  compact?: boolean;
  minimap?: boolean;
  fitPad?: [number, number, number, number];
  maxFit?: number;
  onClick?: (id: string) => void;
  onDoubleClick?: (id: string) => void;
  onBackground?: () => void;
  onHover?: (id: string | null) => void;
  onContext?: (id: string, x: number, y: number) => void;
  onZoom?: (zoom: number) => void;
  describe?: (id: string) => HoverInfo | null;
  children?: ReactNode;
}

interface View {
  tx: number;
  ty: number;
  k: number;
  auto: boolean;
}

const VIEWS = new Map<string, View>();
const MIN_ZOOM = 0.05;
const MAX_ZOOM = 3.2;
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));

// -- edge geometry (the design's curve / vcurve) --------------------------------------------------------

interface Geometry {
  d: string;
  px: number;
  py: number;
  ang: number;
}

function curve(a: { x: number; y: number }, b: { x: number; y: number }, bend: boolean): Geometry {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length = Math.hypot(dx, dy) || 1;
  const off = bend ? Math.min(70, length * 0.14) : 0;
  const cx = (a.x + b.x) / 2 - (dy / length) * off;
  const cy = (a.y + b.y) / 2 + (dx / length) * off;
  const t = 0.56;
  const u = 1 - t;
  const px = u * u * a.x + 2 * u * t * cx + t * t * b.x;
  const py = u * u * a.y + 2 * u * t * cy + t * t * b.y;
  const tx = 2 * u * (cx - a.x) + 2 * t * (b.x - cx);
  const ty = 2 * u * (cy - a.y) + 2 * t * (b.y - cy);
  return { d: `M${a.x.toFixed(1)},${a.y.toFixed(1)} Q${cx.toFixed(1)},${cy.toFixed(1)} ${b.x.toFixed(1)},${b.y.toFixed(1)}`,
           px, py, ang: (Math.atan2(ty, tx) * 180) / Math.PI };
}

function vcurve(a: { x: number; y: number }, b: { x: number; y: number }): Geometry {
  const y1 = a.y + 17;
  const y2 = b.y - 18;
  const dy = Math.max(26, (y2 - y1) * 0.5);
  return { d: `M${a.x},${y1} C${a.x},${y1 + dy} ${b.x},${y2 - dy} ${b.x},${y2}`, px: b.x, py: y2 + 1, ang: 90 };
}

function arrowPath(g: Geometry): string {
  const rad = (g.ang * Math.PI) / 180;
  const cos = Math.cos(rad);
  const sin = Math.sin(rad);
  const point = (x: number, y: number) => `${(g.px + x * cos - y * sin).toFixed(1)},${(g.py + x * sin + y * cos).toFixed(1)}`;
  return `M${point(0, 0)}L${point(-7, -3.3)}L${point(-7, 3.3)}Z`;
}

type StyleKey = Link["type"] | "dynamic";
const EDGE_BASE: Record<StyleKey, { c: string; o: number; w: number; dash: string | null }> = {
  imports: { c: "var(--t60)", o: 0.22, w: 1, dash: null },
  calls: { c: "var(--t62)", o: 0.17, w: 1, dash: null },
  inherits: { c: "var(--t61)", o: 0.34, w: 1.1, dash: "4 3" },
  contains: { c: "var(--t62)", o: 0.08, w: 0.8, dash: null },
  references: { c: "var(--t63)", o: 0.14, w: 0.9, dash: "2 3" },
  dynamic: { c: "var(--t24)", o: 0.6, w: 1.2, dash: "3 4" },
};

function highlightStyle(type: StyleKey, role: HighlightRole) {
  const dash = EDGE_BASE[type].dash;
  if (role === "out") return { c: "var(--t5)", o: 0.88, w: 1.7, dash, arrow: true };
  if (role === "in") return { c: "var(--t23)", o: 0.88, w: 1.7, dash, arrow: true };
  return { c: "var(--t62)", o: 0.34, w: 1.1, dash, arrow: false };
}

// -- node glyphs ------------------------------------------------------------------------------------

interface GlyphProps {
  id: string;
  kind: Entity["kind"];
  label: string;
  x: number;
  y: number;
  w: number;
  role: Role;
  showLabel: boolean;
  scale: number;
  deps: boolean;
  version: string | null;
  viewKey: string;
}

function labelText(kind: Entity["kind"], label: string): string {
  if (kind === "method") return `.${label}()`;
  if (kind === "function") return `${label}()`;
  return label;
}

const Glyph = memo(function Glyph({ id, kind, label, x, y, w, role, showLabel, scale, deps, version, viewKey }: GlyphProps) {
  const color = KIND[kind].color;
  const hot = !!role && role !== "dim";
  const parts: ReactNode[] = [];
  if (deps) {
    const isExt = kind === "external";
    const isU = kind === "unresolved";
    const stroke = role === "sel" ? "var(--t5)" : role === "out" ? "var(--t207)" : role === "in" ? "var(--t208)"
      : role === "match" ? "var(--t24)" : isU ? "var(--t209)" : "var(--t210)";
    if (role === "sel") parts.push(<rect key="g" x={-w / 2 - 4} y={-21} width={w + 8} height={42} rx={13} style={{ fill: "var(--t5)" }} opacity={0.18} filter={`url(#${viewKey}-glow)`} />);
    parts.push(<rect key="b" x={-w / 2} y={-17} width={w} height={34} rx={9} style={{ fill: role === "sel" ? "var(--t211)" : "var(--t212)", stroke }}
                     strokeWidth={role === "sel" ? 1.6 : 1.1} strokeDasharray={isExt || isU ? "4 3" : undefined} />);
    if (isU) parts.push(<text key="q" x={-w / 2 + 16} y={4.5} textAnchor="middle" className="gx-mono" style={{ fill: "var(--t24)", fontSize: 12, fontWeight: 700 }}>?</text>);
    else if (isExt) parts.push(<circle key="gl" cx={-w / 2 + 16} cy={0} r={4.5} fill="none" style={{ stroke: color }} strokeWidth={1.3} strokeDasharray="2 1.6" />);
    else parts.push(<rect key="gl" x={-w / 2 + 11.5} y={-4.5} width={9} height={9} rx={2.4} style={{ fill: color }} />);
    parts.push(<text key="l" x={-w / 2 + 28} y={4} className="gx-mono gx-nolabel-events" style={{ fill: hot ? "var(--t18)" : "var(--t213)", fontSize: 11.5, fontWeight: role === "sel" ? 600 : 400 }}>{label}</text>);
    // TRACE does not report package versions: "v?" (the design's unknown-version mark), never a guess.
    if (isExt) parts.push(<text key="v" x={w / 2 - 10} y={4} textAnchor="end" className="gx-mono gx-nolabel-events" style={{ fill: version ? "var(--t7)" : "var(--t24)", fontSize: 10 }}>{version ?? "v?"}</text>);
  } else {
    const R = (NODE_RADIUS[kind] ?? 5) * scale;
    parts.push(<circle key="hit" r={16} fill="transparent" />);
    if (role === "sel") {
      const q = R + 15;
      const s = 5;
      parts.push(<circle key="g" r={R + 10} style={{ fill: "var(--t5)" }} opacity={0.25} filter={`url(#${viewKey}-glow)`} />);
      parts.push(<circle key="r1" r={R + 9} fill="none" style={{ stroke: "var(--t5)" }} strokeOpacity={0.9} strokeWidth={1.2} strokeDasharray="3 4" className="gx-spin" />);
      parts.push(<path key="br" d={`M${-q},${-q + s}V${-q}H${-q + s}M${q - s},${-q}H${q}V${-q + s}M${q},${q - s}V${q}H${q - s}M${-q + s},${q}H${-q}V${q - s}`}
                       fill="none" style={{ stroke: "var(--t0)" }} strokeOpacity={0.9} strokeWidth={1.2} />);
    } else if (role === "out" || role === "in" || role === "both") {
      parts.push(<circle key="ring" r={R + 5} fill="none" style={{ stroke: role === "in" ? "var(--t23)" : "var(--t5)" }} strokeOpacity={0.8} strokeWidth={1.3} />);
    } else if (role === "match") {
      parts.push(<circle key="ring" r={R + 6} fill="none" style={{ stroke: "var(--t24)" }} strokeOpacity={0.95} strokeWidth={1.4} strokeDasharray="2 3" />);
    } else if (role === "hover") {
      parts.push(<circle key="ring" r={R + 6} fill="none" style={{ stroke: "var(--t0)" }} strokeOpacity={0.6} strokeWidth={1.2} />);
    }
    if (kind === "module") {
      parts.push(<rect key="s" x={-R} y={-R} width={R * 2} height={R * 2} rx={R * 0.45} style={{ fill: "var(--t214)", stroke: color }} strokeWidth={1.6} />,
                 <rect key="s2" x={-R * 0.32} y={-R * 0.32} width={R * 0.64} height={R * 0.64} rx={1} style={{ fill: color }} />);
    } else if (kind === "class") {
      parts.push(<path key="s" d={hexPath(R * 1.08)} style={{ fill: "var(--t215)", stroke: color }} strokeWidth={1.5} />);
    } else if (kind === "external") {
      parts.push(<circle key="s" r={R} style={{ fill: "var(--t214)", stroke: color }} strokeWidth={1.4} strokeDasharray="3 2.4" />,
                 <circle key="s2" r={R * 0.3} style={{ fill: color }} />);
    } else {
      parts.push(<circle key="s" r={R} style={{ fill: color, stroke: "var(--t57)" }} strokeWidth={2} />);
    }
    if (showLabel) {
      parts.push(<text key="l" y={R + 15} textAnchor="middle" className="gx-mono gx-label gx-nolabel-events"
                       style={{ fill: hot ? "var(--t18)" : "var(--t216)", fontSize: kind === "method" || kind === "function" ? 10.5 : 11,
                                fontWeight: role === "sel" ? 600 : 400 }}>{labelText(kind, label)}</text>);
    }
  }
  return (
    <g data-node={id} transform={`translate(${x},${y})`} className="gx-node" style={{ opacity: role === "dim" ? 0.13 : 1 }}>
      {parts}
    </g>
  );
});

function hexPath(r: number): string {
  let d = "";
  for (let i = 0; i < 6; i += 1) {
    const a = (Math.PI / 180) * (60 * i - 90);
    d += `${i ? "L" : "M"}${(Math.cos(a) * r).toFixed(2)},${(Math.sin(a) * r).toFixed(2)}`;
  }
  return `${d}Z`;
}

// -- the canvas -------------------------------------------------------------------------------------

export const GraphCanvas = forwardRef<GraphApi, GraphCanvasProps>(function GraphCanvas(props, ref) {
  const {
    viewKey, mode = "arch", label, nodes, roleOf, edges, edgeDim = null, focusActive, highlight, clusters, clusterHighlight,
    rowLabels, compact = false, minimap = false, fitPad = [40, 40, 40, 40], maxFit = 1.3, onClick, onDoubleClick,
    onBackground, onHover, onContext, onZoom, describe, children,
  } = props;
  const { settings } = useSettings();
  const deps = mode === "deps";
  const container = useRef<HTMLDivElement | null>(null);
  const group = useRef<SVGGElement | null>(null);
  const miniRect = useRef<SVGRectElement | null>(null);
  const size = useRef<{ w: number; h: number } | null>(null);
  const frame = useRef(0);
  const [zoomBucket, setZoomBucket] = useState(() => VIEWS.get(viewKey)?.k ?? 0.55);
  const [hover, setHover] = useState<string | null>(null);
  const bumpTimer = useRef(0);
  const miniTransform = useRef<{ s: number; ox: number; oy: number } | null>(null);

  const byId = useMemo(() => new Map(nodes.map((node) => [node.id, node])), [nodes]);

  // Bounds of what is drawn, for fit and the minimap.
  const bounds = useMemo(() => {
    let x0 = Infinity; let y0 = Infinity; let x1 = -Infinity; let y1 = -Infinity;
    for (const node of nodes) {
      const half = (node.w ?? 44) / 2;
      x0 = Math.min(x0, node.x - half); x1 = Math.max(x1, node.x + half);
      y0 = Math.min(y0, node.y - 26); y1 = Math.max(y1, node.y + 32);
    }
    if (rowLabels?.length) x0 -= 140;
    if (!Number.isFinite(x0)) return { x: 0, y: 0, w: 100, h: 100 };
    return { x: x0 - (clusters && settings.graphHulls ? HULL.left : 0), y: y0 - (clusters && settings.graphHulls ? HULL.top : 0),
             w: x1 - x0 + (clusters && settings.graphHulls ? HULL.left + HULL.right : 0),
             h: y1 - y0 + (clusters && settings.graphHulls ? HULL.top + HULL.bottom : 0) };
  }, [nodes, rowLabels, clusters, settings.graphHulls]);
  const boundsRef = useRef(bounds);
  boundsRef.current = bounds;

  const reduced = prefersReducedMotion(settings.motion);
  const reducedRef = useRef(reduced);
  reducedRef.current = reduced;

  const view = useCallback((): View => VIEWS.get(viewKey) ?? { tx: 0, ty: 0, k: 0.55, auto: true }, [viewKey]);

  const apply = useCallback(() => {
    const v = view();
    group.current?.setAttribute("transform", `translate(${v.tx} ${v.ty}) scale(${v.k})`);
    const mm = miniRect.current;
    const sz = size.current;
    const t = miniTransform.current;
    if (mm && sz && t) {
      mm.setAttribute("x", ((-v.tx / v.k) * t.s + t.ox).toFixed(1));
      mm.setAttribute("y", ((-v.ty / v.k) * t.s + t.oy).toFixed(1));
      mm.setAttribute("width", ((sz.w / v.k) * t.s).toFixed(1));
      mm.setAttribute("height", ((sz.h / v.k) * t.s).toFixed(1));
    }
  }, [view]);

  const bump = useCallback((delay = 40) => {
    window.clearTimeout(bumpTimer.current);
    bumpTimer.current = window.setTimeout(() => {
      const k = view().k;
      setZoomBucket(Math.round(k * 40) / 40);
      onZoom?.(k);
    }, delay);
  }, [onZoom, view]);

  const setView = useCallback((target: View, animate: boolean) => {
    cancelAnimationFrame(frame.current);
    const from = VIEWS.get(viewKey);
    if (!animate || !from || reducedRef.current) {
      VIEWS.set(viewKey, target);
      apply();
      bump();
      return;
    }
    const start = performance.now();
    const step = (now: number) => {
      const p = Math.min(1, (now - start) / 420);
      const e = 1 - Math.pow(1 - p, 3);
      VIEWS.set(viewKey, { tx: from.tx + (target.tx - from.tx) * e, ty: from.ty + (target.ty - from.ty) * e,
                           k: from.k + (target.k - from.k) * e, auto: target.auto });
      apply();
      if (p < 1) frame.current = requestAnimationFrame(step);
      else bump(0);
    };
    frame.current = requestAnimationFrame(step);
  }, [apply, bump, viewKey]);

  const fit = useCallback((animate = false) => {
    const sz = size.current;
    if (!sz) return;
    const b = boundsRef.current;
    const [top, right, bottom, left] = fitPad;
    const aw = Math.max(80, sz.w - left - right);
    const ah = Math.max(80, sz.h - top - bottom);
    const k = clamp(Math.min(aw / b.w, ah / b.h), MIN_ZOOM, maxFit);
    setView({ tx: left + (aw - b.w * k) / 2 - b.x * k, ty: top + (ah - b.h * k) / 2 - b.y * k, k, auto: true }, animate);
  }, [fitPad, maxFit, setView]);

  const zoomBy = useCallback((factor: number) => {
    const sz = size.current;
    if (!sz) return;
    const v = view();
    const k = clamp(v.k * factor, MIN_ZOOM, MAX_ZOOM);
    const cx = sz.w / 2;
    const cy = sz.h / 2;
    const wx = (cx - v.tx) / v.k;
    const wy = (cy - v.ty) / v.k;
    setView({ tx: cx - wx * k, ty: cy - wy * k, k, auto: false }, true);
  }, [setView, view]);

  const reset = useCallback(() => {
    const sz = size.current;
    if (!sz) return;
    const b = boundsRef.current;
    setView({ tx: sz.w / 2 - (b.x + b.w / 2), ty: sz.h / 2 - (b.y + b.h / 2), k: 1, auto: false }, true);
  }, [setView]);

  const panBy = useCallback((dx: number, dy: number) => {
    const v = view();
    setView({ ...v, tx: v.tx + dx, ty: v.ty + dy, auto: false }, true);
  }, [setView, view]);

  const pendingCenter = useRef<{ id: string; k: number } | null>(null);
  const centerOn = useCallback((id: string, minZoom = 0) => {
    const sz = size.current;
    const node = byId.get(id);
    if (!sz || !node) {
      pendingCenter.current = { id, k: minZoom };
      return;
    }
    const k = Math.max(view().k, minZoom);
    setView({ tx: sz.w / 2 - node.x * k, ty: sz.h / 2 - node.y * k, k, auto: false }, true);
  }, [byId, setView, view]);

  useImperativeHandle(ref, () => ({ fit, zoomBy, reset, panBy, centerOn }), [fit, zoomBy, reset, panBy, centerOn]);

  // A centre request made before the node existed (e.g. reveal from another screen).
  useEffect(() => {
    const pending = pendingCenter.current;
    if (pending && byId.has(pending.id) && size.current) {
      pendingCenter.current = null;
      window.setTimeout(() => centerOn(pending.id, pending.k), 60);
    }
  }, [byId, centerOn]);

  // Size tracking: auto-fit until the user moves the view, then keep the centre on resize.
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const measure = () => {
      const w = element.clientWidth;
      const h = element.clientHeight;
      if (!w || !h) return;
      const previous = size.current;
      size.current = { w, h };
      const v = VIEWS.get(viewKey);
      if (!v || v.auto) fit(false);
      else if (previous && (previous.w !== w || previous.h !== h)) {
        VIEWS.set(viewKey, { ...v, tx: v.tx + (w - previous.w) / 2, ty: v.ty + (h - previous.h) / 2 });
        apply();
      } else {
        apply();
        // A remembered view (the screen was left and reopened): report its zoom.
        if (!previous) bump(0);
      }
      const pending = pendingCenter.current;
      if (pending) {
        pendingCenter.current = null;
        window.setTimeout(() => centerOn(pending.id, pending.k), 60);
      }
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [apply, bump, centerOn, fit, viewKey]);

  // Refit when what is drawn changes while the view is still automatic.
  useEffect(() => {
    if (VIEWS.get(viewKey)?.auto !== false) fit(false);
  }, [bounds, fit, viewKey]);

  // Wheel zoom (non-passive, so the page does not scroll).
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const mx = event.clientX - rect.left;
      const my = event.clientY - rect.top;
      const v = view();
      const k = clamp(v.k * Math.exp(-event.deltaY * (event.ctrlKey ? 0.01 : 0.0016)), MIN_ZOOM, MAX_ZOOM);
      const wx = (mx - v.tx) / v.k;
      const wy = (my - v.ty) / v.k;
      VIEWS.set(viewKey, { tx: mx - wx * k, ty: my - wy * k, k, auto: false });
      apply();
      bump(140);
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, [apply, bump, view, viewKey]);

  useEffect(() => () => {
    cancelAnimationFrame(frame.current);
    window.clearTimeout(bumpTimer.current);
  }, []);

  // Drag to pan; a click on the background clears the selection.
  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    if ((event.target as Element).closest("[data-node]") || (event.target as Element).closest("[data-graph-ui]")) return;
    const start = view();
    const sx = event.clientX;
    const sy = event.clientY;
    let moved = false;
    const element = container.current;
    const move = (e: PointerEvent) => {
      const dx = e.clientX - sx;
      const dy = e.clientY - sy;
      if (!moved && Math.abs(dx) + Math.abs(dy) > 4) {
        moved = true;
        if (element) element.style.cursor = "grabbing";
      }
      if (moved) {
        VIEWS.set(viewKey, { tx: start.tx + dx, ty: start.ty + dy, k: start.k, auto: false });
        apply();
      }
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      if (element) element.style.cursor = "";
      if (moved) bump();
      else onBackground?.();
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  };

  const nodeFrom = (target: EventTarget | null): string | null =>
    (target as Element | null)?.closest?.("[data-node]")?.getAttribute("data-node") ?? null;

  const handleOver = (event: ReactPointerEvent) => {
    const id = nodeFrom(event.target);
    if (id !== hover) {
      setHover(id);
      onHover?.(id);
    }
  };
  const handleLeave = () => {
    if (hover !== null) {
      setHover(null);
      onHover?.(null);
    }
  };

  // Base edges: one path (and one arrow path) per style, recomputed only when edges or filters change.
  const curved = settings.graphEdges !== "straight";
  const base = useMemo(() => {
    const groups = new Map<string, { style: StyleKey; dim: boolean; d: string[]; arrows: string[] }>();
    for (const link of edges) {
      const a = byId.get(link.s);
      const b = byId.get(link.t);
      if (!a || !b) continue;
      const style: StyleKey = b.entity.kind === "unresolved" ? "dynamic" : link.type;
      const dim = edgeDim ? edgeDim(link) : false;
      const key = `${style}|${dim ? 1 : 0}`;
      const entry = groups.get(key) ?? { style, dim, d: [], arrows: [] };
      const g = deps ? vcurve(a, b) : curve(a, b, curved);
      entry.d.push(g.d);
      if (style !== "contains") entry.arrows.push(arrowPath(g));
      groups.set(key, entry);
    }
    return [...groups.values()].map((entry) => ({ ...entry, path: entry.d.join(" "), arrow: entry.arrows.join("") }));
  }, [edges, byId, edgeDim, deps, curved]);

  // Thousands of overlapping edges saturate into a solid mass: fade them as the drawn count grows.
  const density = edges.length > 400 ? Math.max(0.3, Math.sqrt(400 / edges.length)) : 1;
  const flowOn = settings.graphFlow && !reduced;
  const zoom = zoomBucket;
  const labelMode = settings.graphLabels;
  const sizing = settings.graphSizing;

  const labelVisible = (entity: Entity, role: Role) => {
    if (role === "dim") return false;
    // Context (what the selection contains) is labelled like the rest, so packed members don't pile up.
    if (role && role !== "ctx") return true;
    if (labelMode === "none") return false;
    if (labelMode === "all") return true;
    if (compact) return (entity.kind === "module" || entity.kind === "external") && zoom > 0.38;
    if (entity.kind === "module" || entity.kind === "class" || entity.kind === "external") return zoom >= 0.42;
    return zoom >= 1.15;
  };

  // Cluster outlines from the visible members (the design's gClusters).
  const hulls = useMemo(() => {
    if (!clusters || !settings.graphHulls) return [];
    return clusters.map((cluster) => {
      let x0 = Infinity; let y0 = Infinity; let x1 = -Infinity; let y1 = -Infinity;
      let count = 0;
      for (const id of cluster.members) {
        const node = byId.get(id);
        if (!node) continue;
        count += 1;
        x0 = Math.min(x0, node.x); y0 = Math.min(y0, node.y); x1 = Math.max(x1, node.x); y1 = Math.max(y1, node.y);
      }
      if (!count) return null;
      return { ...cluster, x: x0 - HULL.left, y: y0 - HULL.top, w: x1 - x0 + HULL.left + HULL.right, h: y1 - y0 + HULL.top + HULL.bottom };
    }).filter((hull): hull is NonNullable<typeof hull> => hull !== null);
  }, [clusters, byId, settings.graphHulls]);

  // Minimap transform.
  const MW = 180;
  const MH = 116;
  const mini = useMemo(() => {
    const s = Math.min((MW - 16) / bounds.w, (MH - 16) / bounds.h);
    return { s, ox: (MW - bounds.w * s) / 2 - bounds.x * s, oy: (MH - bounds.h * s) / 2 - bounds.y * s };
  }, [bounds]);
  miniTransform.current = minimap && settings.graphMinimap ? mini : null;
  useEffect(() => apply(), [apply, mini, minimap, settings.graphMinimap]);

  const onMiniDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.stopPropagation();
    const sz = size.current;
    if (!sz) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const wx = (event.clientX - rect.left - mini.ox) / mini.s;
    const wy = (event.clientY - rect.top - mini.oy) / mini.s;
    const v = view();
    setView({ tx: sz.w / 2 - wx * v.k, ty: sz.h / 2 - wy * v.k, k: v.k, auto: false }, true);
  };

  const v = view();
  const hoverCard = (() => {
    if (!hover || !describe) return null;
    const node = byId.get(hover);
    const info = describe(hover);
    const sz = size.current;
    if (!node || !info || !sz) return null;
    const x = node.x * v.k + v.tx;
    const y = node.y * v.k + v.ty;
    const flip = x > sz.w - 300;
    return { info, left: Math.round(flip ? x - 18 : x + 18), top: Math.round(y - 12), flip };
  })();

  const glyphScale = (entity: Entity) => (sizing === "degree" ? 1 + Math.min(0.75, entity.deg / 14) : 1);

  return (
    <div ref={container} className={`gx ${deps ? "gx--deps" : ""}`} onPointerDown={onPointerDown}
         onPointerOver={handleOver} onPointerLeave={handleLeave}
         onClick={(event) => { const id = nodeFrom(event.target); if (id) { event.stopPropagation(); onClick?.(id); } }}
         onDoubleClick={(event) => { const id = nodeFrom(event.target); if (id) { event.stopPropagation(); onDoubleClick?.(id); } }}
         onContextMenu={(event) => {
           const id = nodeFrom(event.target);
           if (id && onContext) { event.preventDefault(); onContext(id, event.clientX, event.clientY); }
         }}>
      <svg width="100%" height="100%" role="img" aria-label={label} className="gx__svg">
        <defs>
          <pattern id={`${viewKey}-dots`} width={28} height={28} patternUnits="userSpaceOnUse">
            <circle cx={1} cy={1} r={1} style={{ fill: "var(--t206)" }} />
          </pattern>
          <filter id={`${viewKey}-glow`} x="-200%" y="-200%" width="500%" height="500%"><feGaussianBlur stdDeviation={6} /></filter>
        </defs>
        <g ref={group} transform={`translate(${v.tx} ${v.ty}) scale(${v.k})`}>
          <rect x={-20000} y={-20000} width={60000} height={60000} fill={`url(#${viewKey}-dots)`} />
          {rowLabels?.map((row, index) => (
            <g key={`row${index}`}>
              <line x1={row.x0} x2={row.x1} y1={row.y} y2={row.y} style={{ stroke: "var(--t200)" }} strokeDasharray="2 7" vectorEffect="non-scaling-stroke" />
              <text x={row.x0 - 14} y={row.y + 4} textAnchor="end" className="gx-label-row">{row.label}</text>
            </g>
          ))}
          {hulls.map((hull) => {
            const hl = clusterHighlight === hull.id;
            return (
              <g key={`c-${hull.id}`}>
                <rect x={hull.x} y={hull.y} width={hull.w} height={hull.h} rx={20} vectorEffect="non-scaling-stroke" strokeWidth={1}
                      style={{ fill: hl ? "var(--t201)" : "var(--t202)", stroke: hl ? "var(--t203)" : "var(--t204)", transition: "stroke .3s, fill .3s" }} />
                <text x={hull.x + 20} y={hull.y + 27} className="gx-cluster" style={{ fill: hl ? "var(--t59)" : "var(--t192)" }}>{hull.label}</text>
                <text x={hull.x + 20} y={hull.y + 44} className="gx-mono" style={{ fill: "var(--t205)", fontSize: 10 }}>{hull.sub}</text>
              </g>
            );
          })}
          <g opacity={focusActive ? 0.16 : 1} style={{ transition: "opacity .3s" }}>
            {base.map((entry) => {
              const style = EDGE_BASE[entry.style];
              const opacity = (entry.dim ? style.o * 0.16 : style.o) * density;
              return (
                <g key={`${entry.style}${entry.dim ? "d" : ""}`}>
                  <path d={entry.path} fill="none" style={{ stroke: style.c }} strokeOpacity={opacity} strokeWidth={style.w}
                        strokeDasharray={style.dash ?? undefined} vectorEffect="non-scaling-stroke" />
                  {entry.arrow && <path d={entry.arrow} style={{ fill: style.c }} fillOpacity={Math.min(1, opacity * 1.5)} />}
                </g>
              );
            })}
          </g>
          {highlight.map(({ link, role }) => {
            const a = byId.get(link.s);
            const b = byId.get(link.t);
            if (!a || !b) return null;
            const type: StyleKey = b.entity.kind === "unresolved" ? "dynamic" : link.type;
            const style = highlightStyle(type, role);
            const g = deps ? vcurve(a, b) : curve(a, b, curved);
            return (
              <g key={`h${link.id}`}>
                <path d={g.d} fill="none" style={{ stroke: style.c }} strokeOpacity={style.o} strokeWidth={style.w}
                      strokeDasharray={style.dash ?? undefined} vectorEffect="non-scaling-stroke" />
                {style.arrow && <path d="M0,0 L-7,-3.3 L-7,3.3 Z" transform={`translate(${g.px.toFixed(1)},${g.py.toFixed(1)}) rotate(${g.ang.toFixed(1)})`}
                                      style={{ fill: style.c }} fillOpacity={1} />}
                {flowOn && role !== "ctx" && (
                  <path d={g.d} fill="none" style={{ stroke: style.c }} strokeWidth={2.4} strokeLinecap="round" strokeDasharray="0.5 11.5"
                        vectorEffect="non-scaling-stroke" className="gx-flow" />
                )}
              </g>
            );
          })}
          {nodes.map((node) => {
            const role = roleOf(node.id);
            return (
              <Glyph key={node.id} id={node.id} kind={node.entity.kind} label={node.entity.label} x={node.x} y={node.y}
                     w={node.w ?? 0} role={role} showLabel={labelVisible(node.entity, role)} scale={glyphScale(node.entity)}
                     deps={deps} version={null} viewKey={viewKey} />
            );
          })}
        </g>
      </svg>
      {minimap && settings.graphMinimap && (
        <div className="gx-mini" data-graph-ui="1" title="Minimap — click to move the viewport" onPointerDown={onMiniDown}>
          <MiniDots nodes={nodes} roleOf={roleOf} mini={mini} />
          <svg width={MW} height={MH} className="gx-mini__frame">
            <rect ref={miniRect} rx={2} style={{ fill: "var(--t220)", stroke: "var(--t221)" }} strokeWidth={1} />
          </svg>
          <span className="gx-mini__label">MAP</span>
        </div>
      )}
      {hoverCard && (
        <div className={`gx-hover ${deps ? "gx-hover--deps" : ""}`} data-graph-ui="1"
             style={{ left: hoverCard.left, top: hoverCard.top, transform: hoverCard.flip ? "translateX(-100%)" : "none" }}>
          <div className="gx-hover__name"><Icon name={hoverCard.info.icon} size={12} style={{ color: hoverCard.info.color }} />{hoverCard.info.name}</div>
          <div className="gx-hover__loc">{hoverCard.info.type} · {hoverCard.info.loc}</div>
          {!deps && (
            <div className="gx-hover__counts"><span style={{ color: "var(--t67)" }}>{hoverCard.info.ins} in</span>
              <span style={{ color: "var(--t5)" }}>{hoverCard.info.outs} out</span></div>
          )}
        </div>
      )}
      {children}
    </div>
  );
});

const MiniDots = memo(function MiniDots({ nodes, roleOf, mini }: {
  nodes: CanvasNode[]; roleOf: (id: string) => Role; mini: { s: number; ox: number; oy: number };
}) {
  return (
    <svg width={180} height={116} className="gx-mini__dots" aria-hidden="true">
      {nodes.map((node) => {
        const role = roleOf(node.id);
        const kind = node.entity.kind;
        const big = kind === "module" || kind === "class" || kind === "external";
        const fill = role === "sel" || role === "out" ? "var(--t5)" : role === "in" ? "var(--t23)" : KIND[kind].color;
        return <circle key={node.id} cx={node.x * mini.s + mini.ox} cy={node.y * mini.s + mini.oy}
                       r={role === "sel" ? 2.6 : big ? 1.8 : 1.2} style={{ fill }} opacity={role === "dim" ? 0.25 : 0.85} />;
      })}
    </svg>
  );
});
