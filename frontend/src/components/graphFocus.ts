// What the architecture-style maps draw and how the selection colours them (the design's roles()):
// the selected node, what it reaches (outgoing, cyan), what reaches it (incoming, violet), what it
// contains (context), search matches (amber), and everything else dimmed.

import { useMemo } from "react";
import type { ArchLayout } from "../model/layout";
import type { Entity, EntityKind, Link, LinkType, RepoModel } from "../model/repoModel";
import type { CanvasNode, HighlightRole, Role } from "./GraphCanvas";

/** Above this many drawable entities, functions and methods only appear around the selection and in search. */
export const DETAIL_LIMIT = 1600;

export interface MapSelection {
  nodes: CanvasNode[];
  edges: Link[];
  visible: Set<string>;
  /** Entities left out by the level-of-detail limit (shown when selected, searched or connected to the selection). */
  deferred: number;
}

const DRAWABLE: ReadonlySet<EntityKind> = new Set(["module", "class", "function", "method", "external"]);

export function useMapSelection(model: RepoModel, layout: ArchLayout, kinds: Partial<Record<EntityKind, boolean>>,
                                rels: Partial<Record<LinkType, boolean>>, extra: ReadonlySet<string> | null,
                                limit = DETAIL_LIMIT): MapSelection {
  // Level of detail: decided by the repository and the filters, not by every selection change.
  const base = useMemo(() => {
    const candidates = model.entities.filter((entity) => DRAWABLE.has(entity.kind) && kinds[entity.kind] !== false && layout.pos.has(entity.id));
    if (candidates.length <= limit) return { always: candidates, optional: [] as Entity[] };
    const always = candidates.filter((entity) => entity.kind === "module" || entity.kind === "class" || entity.kind === "external");
    const optional = candidates.filter((entity) => entity.kind === "function" || entity.kind === "method");
    return { always, optional };
  }, [model, layout, kinds, limit]);

  return useMemo(() => {
    const chosen: Entity[] = [...base.always];
    let deferred = 0;
    for (const entity of base.optional) {
      if (extra?.has(entity.id)) chosen.push(entity);
      else deferred += 1;
    }
    const visible = new Set(chosen.map((entity) => entity.id));
    const nodes: CanvasNode[] = chosen.map((entity) => {
      const point = layout.pos.get(entity.id)!;
      return { id: entity.id, entity, x: point.x, y: point.y };
    });
    const edges = model.links.filter((link) => rels[link.type] !== false && visible.has(link.s) && visible.has(link.t));
    return { nodes, edges, visible, deferred };
  }, [base, extra, layout, model, rels]);
}

export interface FocusRoles {
  roleOf: (id: string) => Role;
  highlight: Array<{ link: Link; role: HighlightRole }>;
  outN: number;
  inN: number;
}

/** Ids connected to `focus` (both directions), for the level of detail. */
export function neighbourhood(model: RepoModel, focus: string | null): Set<string> | null {
  if (!focus || !model.byId.has(focus)) return null;
  const ids = new Set<string>([focus]);
  for (const link of model.out.get(focus) ?? []) ids.add(link.t);
  for (const link of model.inn.get(focus) ?? []) ids.add(link.s);
  const entity = model.byId.get(focus)!;
  if (entity.parent) ids.add(entity.parent);
  return ids;
}

export function useFocusRoles(model: RepoModel, visible: Set<string>, rels: Partial<Record<LinkType, boolean>>,
                              focus: string | null, selected: boolean, matches: Set<string> | null): FocusRoles {
  return useMemo(() => {
    const outS = new Set<string>();
    const inS = new Set<string>();
    const ctxS = new Set<string>();
    const highlight: Array<{ link: Link; role: HighlightRole }> = [];
    const active = focus && visible.has(focus) ? focus : null;
    if (active) {
      for (const link of model.out.get(active) ?? []) {
        if (rels[link.type] === false || !visible.has(link.t)) continue;
        if (link.type === "contains") { ctxS.add(link.t); highlight.push({ link, role: "ctx" }); }
        else { outS.add(link.t); highlight.push({ link, role: "out" }); }
      }
      for (const link of model.inn.get(active) ?? []) {
        if (rels[link.type] === false || !visible.has(link.s)) continue;
        if (link.type === "contains") { ctxS.add(link.s); highlight.push({ link, role: "ctx" }); }
        else { inS.add(link.s); highlight.push({ link, role: "in" }); }
      }
    }
    const roleOf = (id: string): Role => {
      if (active) {
        if (id === active) return selected ? "sel" : "hover";
        const a = outS.has(id);
        const b = inS.has(id);
        if (a && b) return "both";
        if (a) return "out";
        if (b) return "in";
        if (ctxS.has(id)) return "ctx";
        return matches?.has(id) ? "match" : "dim";
      }
      if (matches) return matches.has(id) ? "match" : "dim";
      return "";
    };
    return { roleOf, highlight, outN: outS.size, inN: inS.size };
  }, [model, visible, rels, focus, selected, matches]);
}
