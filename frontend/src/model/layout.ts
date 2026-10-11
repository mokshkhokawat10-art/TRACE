// Deterministic layouts for the graph views. The design's prototype placed 60 sample nodes by hand;
// real repositories need an automatic layout that stays readable from 20 to several thousand nodes.
//
// Architecture: each module is a cell with its symbols packed in rings around it (a class's methods
// ring the class), cells are shelf-packed inside their directory cluster, clusters are shelf-packed
// on the canvas, external packages get their own cluster. Same input, same positions.
//
// Dependencies: modules in rows by import depth (longest path from the entry modules, cycles share a
// row), external packages and unresolved imports in the last row, rows ordered to reduce crossings.

import type { Entity, Link, RepoModel } from "./repoModel";

export interface Point {
  x: number;
  y: number;
}

export interface ClusterInfo {
  id: string;
  label: string;
  /** "app/ai · 12 modules" */
  sub: string;
  members: string[];
}

export interface ArchLayout {
  pos: Map<string, Point>;
  clusters: ClusterInfo[];
}

/** Base node radius per kind (the design's sizes). */
export const NODE_RADIUS: Record<string, number> = { module: 7.5, class: 8.5, function: 5, method: 4.3, external: 8.5, unresolved: 6 };

interface Disc {
  r: number;
  /** Child positions relative to this disc's centre. */
  at: Map<string, Point>;
}

const TAU = Math.PI * 2;

/** Pack discs in concentric rings around a core of radius `core`. */
function packRings(items: Array<{ id: string; disc: Disc }>, core: number, gap: number): Disc {
  const at = new Map<string, Point>();
  if (!items.length) return { r: core, at };
  const rings: Array<{ radius: number; items: Array<{ id: string; disc: Disc }> }> = [];
  let radius = core + gap + items[0]!.disc.r;
  let ring: Array<{ id: string; disc: Disc }> = [];
  let used = 0;
  let max = 0;
  for (const item of items) {
    const need = 2 * item.disc.r + gap;
    if (ring.length && used + need > TAU * radius) {
      rings.push({ radius, items: ring });
      radius += max + gap + item.disc.r;
      ring = [];
      used = 0;
      max = 0;
    }
    ring.push(item);
    used += need;
    max = Math.max(max, item.disc.r);
  }
  rings.push({ radius, items: ring });
  let outer = core;
  rings.forEach((current, ringIndex) => {
    const step = TAU / current.items.length;
    const offset = -Math.PI / 2 + ringIndex * 0.9;
    current.items.forEach((item, index) => {
      const angle = offset + index * step;
      const cx = Math.cos(angle) * current.radius;
      const cy = Math.sin(angle) * current.radius;
      at.set(item.id, { x: cx, y: cy });
      for (const [child, point] of item.disc.at) at.set(child, { x: cx + point.x, y: cy + point.y });
      outer = Math.max(outer, current.radius + item.disc.r);
    });
  });
  return { r: outer, at };
}

interface Box {
  id: string;
  w: number;
  h: number;
}

/** Shelf packing: boxes left to right, a new row when the target width is reached. */
function shelf(boxes: Box[], targetWidth: number, gap: number): { at: Map<string, Point>; w: number; h: number } {
  const at = new Map<string, Point>();
  let x = 0;
  let y = 0;
  let rowHeight = 0;
  let width = 0;
  for (const box of boxes) {
    if (x > 0 && x + box.w > targetWidth) {
      y += rowHeight + gap;
      x = 0;
      rowHeight = 0;
    }
    at.set(box.id, { x, y });
    x += box.w + gap;
    rowHeight = Math.max(rowHeight, box.h);
    width = Math.max(width, x - gap);
  }
  return { at, w: width, h: y + rowHeight };
}

const DRAWN = new Set(["module", "class", "function", "method", "external"]);
/** Hull padding around a cluster's nodes (the design's cluster outline offsets). */
export const HULL = { left: 56, right: 56, top: 74, bottom: 42 };

export function architectureLayout(model: RepoModel): ArchLayout {
  const childrenOf = new Map<string, Entity[]>();
  const topLevel = new Map<string, Entity[]>();
  for (const entity of model.entities) {
    if (entity.kind === "module" || entity.kind === "external" || !DRAWN.has(entity.kind)) continue;
    const parent = entity.parent ? model.byId.get(entity.parent) : undefined;
    if (parent && parent.kind !== "module" && DRAWN.has(parent.kind)) {
      childrenOf.set(parent.id, [...(childrenOf.get(parent.id) ?? []), entity]);
    } else if (entity.module) {
      topLevel.set(entity.module, [...(topLevel.get(entity.module) ?? []), entity]);
    }
  }
  const order = (a: Entity, b: Entity) => {
    const rank = (entity: Entity) => (entity.kind === "class" ? 0 : entity.kind === "function" ? 1 : 2);
    return rank(a) - rank(b) || (a.line ?? 0) - (b.line ?? 0) || a.label.localeCompare(b.label);
  };
  const discOf = (entity: Entity, depth = 0): Disc => {
    const kids = depth < 4 ? (childrenOf.get(entity.id) ?? []).slice().sort(order) : [];
    const base = (NODE_RADIUS[entity.kind] ?? 5) + (entity.kind === "method" ? 3 : 4);
    if (!kids.length) return { r: base, at: new Map() };
    return packRings(kids.map((kid) => ({ id: kid.id, disc: discOf(kid, depth + 1) })), base + 2, 5);
  };

  const pos = new Map<string, Point>();
  const clusterBoxes: Array<Box & { info: ClusterInfo; place: (origin: Point) => void }> = [];

  for (const cluster of model.clusters) {
    if (cluster.id === "external") continue;
    const modules = model.entities.filter((entity) => entity.kind === "module" && entity.cluster === cluster.id)
      .sort((a, b) => a.qual.localeCompare(b.qual));
    if (!modules.length) continue;
    const cells = modules.map((module) => {
      const items = (topLevel.get(module.id) ?? []).slice().sort(order);
      const disc = packRings(items.map((item) => ({ id: item.id, disc: discOf(item) })), 26, 10);
      const side = Math.ceil(2 * disc.r + 28);
      return { module, disc, box: { id: module.id, w: side, h: side } };
    });
    const area = cells.reduce((sum, cell) => sum + cell.box.w * cell.box.h, 0);
    const widest = Math.max(...cells.map((cell) => cell.box.w));
    const packed = shelf(cells.map((cell) => cell.box), Math.max(widest, Math.sqrt(area) * 1.25), 18);
    const members: string[] = [];
    for (const cell of cells) {
      members.push(cell.module.id, ...cell.disc.at.keys());
    }
    const info: ClusterInfo = {
      id: cluster.id, label: cluster.label,
      sub: `${cluster.path === "." ? "root" : cluster.path} · ${modules.length} ${modules.length === 1 ? "module" : "modules"}`,
      members,
    };
    clusterBoxes.push({
      id: cluster.id, w: packed.w + HULL.left + HULL.right, h: packed.h + HULL.top + HULL.bottom, info,
      place: (origin) => {
        for (const cell of cells) {
          const corner = packed.at.get(cell.module.id)!;
          const cx = origin.x + HULL.left + corner.x + cell.box.w / 2;
          const cy = origin.y + HULL.top + corner.y + cell.box.h / 2;
          pos.set(cell.module.id, { x: cx, y: cy });
          for (const [id, point] of cell.disc.at) pos.set(id, { x: cx + point.x, y: cy + point.y });
        }
      },
    });
  }

  // Tests last, then the rest by size (largest first) so the canvas fills evenly.
  clusterBoxes.sort((a, b) => Number(a.info.label.includes("test")) - Number(b.info.label.includes("test"))
    || b.w * b.h - a.w * a.h || a.id.localeCompare(b.id));

  const externals = model.entities.filter((entity) => entity.kind === "external").sort((a, b) => b.deg - a.deg || a.label.localeCompare(b.label));
  if (externals.length) {
    const columns = Math.max(1, Math.ceil(Math.sqrt(externals.length * 0.5)));
    const rows = Math.ceil(externals.length / columns);
    const cellW = 96;
    const cellH = 64;
    clusterBoxes.push({
      id: "external", w: columns * cellW + HULL.left + HULL.right - 40, h: rows * cellH + HULL.top + HULL.bottom - 20,
      info: { id: "external", label: "external packages", sub: `${externals.length} ${externals.length === 1 ? "package" : "packages"}`,
              members: externals.map((entity) => entity.id) },
      place: (origin) => externals.forEach((entity, index) => {
        pos.set(entity.id, { x: origin.x + HULL.left - 20 + (index % columns) * cellW + cellW / 2,
                             y: origin.y + HULL.top + Math.floor(index / columns) * cellH + cellH / 2 - 10 });
      }),
    });
  }

  const totalArea = clusterBoxes.reduce((sum, box) => sum + box.w * box.h, 0);
  const widest = Math.max(0, ...clusterBoxes.map((box) => box.w));
  const packed = shelf(clusterBoxes, Math.max(widest, Math.sqrt(totalArea) * 1.6), 40);
  for (const box of clusterBoxes) box.place(packed.at.get(box.id)!);

  return { pos, clusters: clusterBoxes.map((box) => box.info) };
}

// -- dependencies ---------------------------------------------------------------------------------

export interface DepNode {
  entity: Entity;
  x: number;
  y: number;
  w: number;
  layer: number;
}

export interface RowLabel {
  y: number;
  label: string;
  x0: number;
  x1: number;
}

export interface DependencyLayout {
  nodes: DepNode[];
  byId: Map<string, DepNode>;
  edges: Link[];
  rowLabels: RowLabel[];
  layers: number;
  modules: number;
}

/** Strongly connected components (iterative Tarjan), so import cycles share one layer. */
function components(ids: string[], next: Map<string, string[]>): Map<string, number> {
  const index = new Map<string, number>();
  const low = new Map<string, number>();
  const onStack = new Set<string>();
  const stack: string[] = [];
  const component = new Map<string, number>();
  let counter = 0;
  let componentCount = 0;
  for (const root of ids) {
    if (index.has(root)) continue;
    const work: Array<{ id: string; i: number }> = [{ id: root, i: 0 }];
    index.set(root, counter);
    low.set(root, counter);
    counter += 1;
    stack.push(root);
    onStack.add(root);
    while (work.length) {
      const frame = work[work.length - 1]!;
      const targets = next.get(frame.id) ?? [];
      if (frame.i < targets.length) {
        const target = targets[frame.i]!;
        frame.i += 1;
        if (!index.has(target)) {
          index.set(target, counter);
          low.set(target, counter);
          counter += 1;
          stack.push(target);
          onStack.add(target);
          work.push({ id: target, i: 0 });
        } else if (onStack.has(target)) {
          low.set(frame.id, Math.min(low.get(frame.id)!, index.get(target)!));
        }
      } else {
        work.pop();
        const parent = work[work.length - 1];
        if (parent) low.set(parent.id, Math.min(low.get(parent.id)!, low.get(frame.id)!));
        if (low.get(frame.id) === index.get(frame.id)) {
          let member: string | undefined;
          do {
            member = stack.pop()!;
            onStack.delete(member);
            component.set(member, componentCount);
          } while (member !== frame.id);
          componentCount += 1;
        }
      }
    }
  }
  return component;
}

/** Layer of every module: 0 for modules nothing imports, else one more than its deepest importer. */
export function importLayers(moduleIds: string[], imports: Array<{ s: string; t: string }>): Map<string, number> {
  const next = new Map<string, string[]>();
  for (const id of moduleIds) next.set(id, []);
  for (const edge of imports) if (next.has(edge.s) && next.has(edge.t)) next.get(edge.s)!.push(edge.t);
  const component = components(moduleIds, next);
  // Condensed DAG, then longest path from the sources in topological order (Kahn).
  const count = Math.max(0, ...component.values()) + 1;
  const dagNext: Array<Set<number>> = Array.from({ length: count }, () => new Set());
  const indegree = new Array<number>(count).fill(0);
  for (const edge of imports) {
    const a = component.get(edge.s);
    const b = component.get(edge.t);
    if (a === undefined || b === undefined || a === b || dagNext[a]!.has(b)) continue;
    dagNext[a]!.add(b);
    indegree[b]! += 1;
  }
  const depth = new Array<number>(count).fill(0);
  const queue: number[] = [];
  indegree.forEach((value, i) => { if (value === 0) queue.push(i); });
  while (queue.length) {
    const current = queue.shift()!;
    for (const target of dagNext[current]!) {
      depth[target] = Math.max(depth[target]!, depth[current]! + 1);
      indegree[target]! -= 1;
      if (indegree[target] === 0) queue.push(target);
    }
  }
  return new Map(moduleIds.map((id) => [id, depth[component.get(id)!] ?? 0]));
}

const ROW_HEIGHT = 96;
const SUBROW = 46;
const GAP = 30;

export function nodeWidth(entity: Entity): number {
  return Math.round(48 + entity.label.length * 6.9) + (entity.kind === "external" ? 30 : 0);
}

export function dependencyLayout(model: RepoModel): DependencyLayout {
  const modules = model.entities.filter((entity) => entity.kind === "module");
  const imports = model.links.filter((link) => link.type === "imports");
  const internal = imports.filter((link) => model.byId.get(link.t)?.kind === "module");
  const layer = importLayers(modules.map((entity) => entity.id), internal);
  const maxLayer = Math.max(0, ...layer.values());
  const tail = model.entities.filter((entity) => entity.kind === "external" || entity.kind === "unresolved");

  const rows: Entity[][] = Array.from({ length: maxLayer + 1 + (tail.length ? 1 : 0) }, () => []);
  for (const entity of modules) rows[layer.get(entity.id) ?? 0]!.push(entity);
  if (tail.length) rows[maxLayer + 1]!.push(...tail);
  const clusterOrder = model.clusters.map((cluster) => cluster.id);
  for (const row of rows) row.sort((a, b) => clusterOrder.indexOf(a.cluster) - clusterOrder.indexOf(b.cluster) || a.qual.localeCompare(b.qual));

  // Wide rows wrap onto sub-rows so a large repository stays legible.
  const perRow = Math.max(8, Math.ceil(Math.sqrt(model.entities.length) * 1.4));
  const importers = new Map<string, string[]>();
  for (const link of imports) importers.set(link.t, [...(importers.get(link.t) ?? []), link.s]);

  const xs = new Map<string, number>();
  const place = () => {
    for (const row of rows) {
      for (let start = 0; start < row.length; start += perRow) {
        const chunk = row.slice(start, start + perRow);
        const total = chunk.reduce((sum, entity) => sum + nodeWidth(entity), 0) + (chunk.length - 1) * GAP;
        let x = -total / 2;
        for (const entity of chunk) {
          const w = nodeWidth(entity);
          xs.set(entity.id, x + w / 2);
          x += w + GAP;
        }
      }
    }
  };
  place();
  for (let pass = 0; pass < 4; pass += 1) {
    rows.forEach((row, index) => {
      if (!index) return;
      const center = (entity: Entity) => {
        const ups = (importers.get(entity.id) ?? []).filter((id) => xs.has(id));
        return ups.length ? ups.reduce((sum, id) => sum + xs.get(id)!, 0) / ups.length : xs.get(entity.id)!;
      };
      const value = new Map(row.map((entity) => [entity.id, center(entity)]));
      row.sort((a, b) => value.get(a.id)! - value.get(b.id)!);
    });
    place();
  }

  const nodes: DepNode[] = [];
  const rowLabels: RowLabel[] = [];
  let y = 70;
  rows.forEach((row, index) => {
    const isTail = tail.length > 0 && index === rows.length - 1;
    const subrows = Math.max(1, Math.ceil(row.length / perRow));
    row.forEach((entity, position) => {
      nodes.push({ entity, x: Math.round(xs.get(entity.id) ?? 0), y: y + Math.floor(position / perRow) * SUBROW,
                   w: nodeWidth(entity), layer: isTail ? -1 : index });
    });
    rowLabels.push({ y, label: isTail ? "External" : index === 0 ? "Entry · depth 0" : `Depth ${index}`, x0: 0, x1: 0 });
    y += ROW_HEIGHT + (subrows - 1) * SUBROW;
  });
  let minX = Infinity;
  let maxX = -Infinity;
  for (const node of nodes) {
    minX = Math.min(minX, node.x - node.w / 2);
    maxX = Math.max(maxX, node.x + node.w / 2);
  }
  for (const label of rowLabels) {
    label.x0 = (Number.isFinite(minX) ? minX : 0) - 20;
    label.x1 = (Number.isFinite(maxX) ? maxX : 0) + 20;
  }
  const byId = new Map(nodes.map((node) => [node.entity.id, node]));
  return { nodes, byId, edges: imports.filter((link) => byId.has(link.s) && byId.has(link.t)), rowLabels,
           layers: maxLayer + 1, modules: modules.length };
}

/** Breadth-first reach over import links: id → depth (1 = direct). */
export function reach(edges: readonly Link[], from: string, direction: "down" | "up", maxDepth: number,
                      skip: (id: string) => boolean = () => false): Map<string, number> {
  const next = new Map<string, string[]>();
  for (const edge of edges) {
    const a = direction === "down" ? edge.s : edge.t;
    const b = direction === "down" ? edge.t : edge.s;
    next.set(a, [...(next.get(a) ?? []), b]);
  }
  const result = new Map<string, number>();
  let frontier = [from];
  let depth = 0;
  while (frontier.length && depth < maxDepth) {
    depth += 1;
    const following: string[] = [];
    for (const id of frontier) {
      for (const target of next.get(id) ?? []) {
        if (target === from || result.has(target) || skip(target)) continue;
        result.set(target, depth);
        following.push(target);
      }
    }
    frontier = following;
  }
  return result;
}
