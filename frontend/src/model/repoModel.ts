// The workspace's view of one analyzed repository, built from the backend's graph document
// (GET /api/graph/document). It only regroups backend data so the screens can read it quickly:
// every entity is a graph node, every link a graph edge. Two kinds of entities are derived, and
// labelled as such: an external package groups the external imports that name it, and an
// unresolved import is an import edge whose target TRACE could not resolve.

import type { GraphDocument, GraphEdge, GraphNode, NodeType, RepositoryNodeMetadata } from "../types/api";

/** Node types the workspace requests: everything except variables (thousands, and not drawn). */
export const DOCUMENT_NODE_TYPES: readonly NodeType[] = [
  "repository", "directory", "file", "module", "class", "function", "method", "interface", "type", "enum",
];

export type EntityKind = "module" | "class" | "function" | "method" | "external" | "unresolved";
export type LinkType = "imports" | "calls" | "inherits" | "contains" | "references";

export interface Entity {
  id: string;
  kind: EntityKind;
  /** The backend node_type, or "external" / "unresolved" for derived entities. */
  nodeType: string;
  label: string;
  qual: string;
  file: string | null;
  line: number | null;
  end: number | null;
  language: string | null;
  /** The file entity this belongs to (itself for a module). */
  module: string | null;
  /** The symbol that contains it (a method's class), from the backend's parent_id. */
  parent: string | null;
  cluster: string;
  signature: string | null;
  returnType: string | null;
  decorators: string[];
  /** Relationships other than containment, both directions. */
  deg: number;
  isTest: boolean;
  /** External packages: the import specifiers that name them. Unresolved imports: the written target. */
  names: string[];
}

export interface Link {
  id: string;
  type: LinkType;
  /** The backend relationship types merged into this link (references + uses → references). */
  raw: string[];
  s: string;
  t: string;
  lines: number[];
}

export interface FileEntry {
  id: string;
  path: string;
  name: string;
  dir: string;
  language: string;
  lines: number | null;
  size: number | null;
  symbols: number | null;
  isSource: boolean;
  category: string;
  extension: string;
  encoding: string | null;
  isTest: boolean;
  /** The backend's structure_status: symbol extraction failed or was partial for this file. */
  structure: "ok" | "partial" | "failed";
}

export interface Cluster {
  id: string;
  label: string;
  path: string;
}

export interface LanguageShare {
  name: string;
  files: number;
  pct: number;
}

export interface RepoModel {
  repositoryId: string;
  name: string;
  path: string | null;
  metadata: RepositoryNodeMetadata;
  entities: Entity[];
  byId: Map<string, Entity>;
  links: Link[];
  out: Map<string, Link[]>;
  inn: Map<string, Link[]>;
  files: FileEntry[];
  fileByPath: Map<string, FileEntry>;
  clusters: Cluster[];
  /** Symbols of each file in source order. */
  symbolsByFile: Map<string, Entity[]>;
  /** Symbol label → ids (for code links). */
  byName: Map<string, string[]>;
  counts: {
    kinds: Record<EntityKind, number>;
    links: Record<LinkType, number>;
    externalCalls: number;
    unresolvedCalls: number;
    unresolvedImports: number;
  };
  languages: LanguageShare[];
}

const SYMBOL_KIND: Record<string, EntityKind> = {
  class: "class", interface: "class", type: "class", enum: "class", function: "function", method: "method",
};

export const SYMBOL_KINDS: ReadonlySet<EntityKind> = new Set(["class", "function", "method"]);

const TEST_DIR = /(^|\/)(tests?|__tests__|spec|specs)(\/|$)/i;
const TEST_FILE = /(^test_.*\.py$)|(_test\.(py|go)$)|(\.(test|spec)\.[cm]?[jt]sx?$)|(Tests?\.(java|kt|cs)$)/i;

/** Test code, recognised by its path (tests/ directories, test_*.py, *.test.ts, *_test.go...). */
export function isTestPath(path: string): boolean {
  const name = path.split("/").pop() ?? path;
  return TEST_DIR.test(path) || TEST_FILE.test(name);
}

/** The package an external import names: "fastapi.routing" → "fastapi", "@scope/pkg/x" → "@scope/pkg". */
export function packageOf(target: string): string {
  const name = target.trim();
  if (!name) return name;
  if (name.startsWith("@")) return name.split("/").slice(0, 2).join("/");
  if (name.includes("/")) return name.split("/")[0] ?? name;
  return name.split(".")[0] || name;
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function str(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

/**
 * Clusters: directories that group the source files. Top-level directories first; a directory holding
 * more than 40% of the files is split into its subdirectories (repeatedly, so src/app/... works too).
 */
export function clusterOf(paths: readonly string[]): (path: string) => string {
  const depthOf = new Map<string, number>(); // cluster prefix → split depth
  const dirOf = (path: string, depth: number) => {
    const parts = path.split("/");
    return parts.length > depth ? parts.slice(0, depth).join("/") : (parts.slice(0, -1).join("/") || ".");
  };
  let prefixes = new Map<string, string[]>();
  for (const path of paths) {
    const key = dirOf(path, 1);
    prefixes.set(key, [...(prefixes.get(key) ?? []), path]);
  }
  for (let round = 0; round < 3; round += 1) {
    const total = paths.length || 1;
    const next = new Map<string, string[]>();
    let changed = false;
    for (const [prefix, members] of prefixes) {
      const depth = prefix === "." ? 0 : prefix.split("/").length;
      const children = new Map<string, string[]>();
      for (const path of members) {
        const key = path.split("/").length > depth + 1 ? dirOf(path, depth + 1) : prefix;
        children.set(key, [...(children.get(key) ?? []), path]);
      }
      const subdirs = [...children.keys()].filter((key) => key !== prefix).length;
      if (prefix !== "." && members.length / total > 0.4 && subdirs >= 2 && members.length >= 8) {
        for (const [key, list] of children) next.set(key, list);
        changed = true;
      } else {
        next.set(prefix, members);
      }
    }
    prefixes = next;
    if (!changed) break;
  }
  const byPath = new Map<string, string>();
  for (const [prefix, members] of prefixes) {
    depthOf.set(prefix, prefix === "." ? 0 : prefix.split("/").length);
    for (const path of members) byPath.set(path, prefix);
  }
  return (path: string) => byPath.get(path) ?? dirOf(path, 1);
}

function clusterLabel(prefix: string): string {
  return prefix === "." ? "repository root" : prefix;
}

export function buildRepoModel(document: GraphDocument, metadata: RepositoryNodeMetadata = {}): RepoModel {
  const nodes = new Map<string, GraphNode>(document.nodes.map((node) => [node.id, node]));
  const repositoryNode = document.nodes.find((node) => node.node_type === "repository");

  // Files.
  const files: FileEntry[] = [];
  const fileByPath = new Map<string, FileEntry>();
  for (const node of document.nodes) {
    if (node.node_type !== "file" || !node.file_path) continue;
    const meta = node.metadata;
    const path = node.file_path;
    const slash = path.lastIndexOf("/");
    const entry: FileEntry = {
      id: node.id, path, name: slash >= 0 ? path.slice(slash + 1) : path, dir: slash >= 0 ? path.slice(0, slash) : "",
      language: node.language ?? "Unknown", lines: num(meta.lines), size: num(meta.size_bytes), symbols: num(meta.symbol_count),
      isSource: meta.is_source === true, category: str(meta.category) ?? "unknown", extension: str(meta.extension) ?? "",
      encoding: str(meta.encoding), isTest: isTestPath(path),
      structure: meta.structure_status === "failed" ? "failed" : meta.structure_status === "partial" ? "partial" : "ok",
    };
    files.push(entry);
    fileByPath.set(path, entry);
  }
  files.sort((a, b) => a.path.localeCompare(b.path));
  const sourcePaths = files.filter((file) => file.isSource).map((file) => file.path);
  const clusterFor = clusterOf(sourcePaths.length ? sourcePaths : files.map((file) => file.path));

  // Entities: modules (source files) and symbols.
  const entities: Entity[] = [];
  const byId = new Map<string, Entity>();
  const add = (entity: Entity) => {
    entities.push(entity);
    byId.set(entity.id, entity);
  };
  for (const file of files) {
    if (!file.isSource) continue;
    add({
      id: file.id, kind: "module", nodeType: "file", label: file.name, qual: file.path, file: file.path, line: 1,
      end: file.lines, language: file.language, module: file.id, parent: null, cluster: clusterFor(file.path), signature: null,
      returnType: null, decorators: [], deg: 0, isTest: file.isTest, names: [],
    });
  }
  for (const node of document.nodes) {
    const kind = SYMBOL_KIND[node.node_type];
    if (!kind || !node.file_path) continue;
    const file = fileByPath.get(node.file_path);
    const meta = node.metadata;
    const parentId = str(meta.parent_id);
    add({
      id: node.id, kind, nodeType: node.node_type, label: node.name, qual: node.qualified_name || node.name,
      file: node.file_path, line: node.start_line, end: node.end_line, language: node.language,
      module: file && byId.has(file.id) ? file.id : null, parent: parentId && nodes.has(parentId) ? parentId : null,
      cluster: clusterFor(node.file_path), signature: str(meta.signature), returnType: str(meta.return_type),
      decorators: Array.isArray(meta.decorators) ? meta.decorators.filter((item): item is string => typeof item === "string") : [],
      deg: 0, isTest: isTestPath(node.file_path), names: [],
    });
  }

  // Links, deduplicated by type, source and target (lines merged).
  const linkByKey = new Map<string, Link>();
  let externalCalls = 0;
  let unresolvedCalls = 0;
  let unresolvedImports = 0;
  const addLink = (edge: GraphEdge, type: LinkType, s: string, t: string) => {
    if (s === t) return;
    const key = `${type}|${s}|${t}`;
    const lines = Array.isArray(edge.metadata.lines) ? edge.metadata.lines.filter((line): line is number => typeof line === "number") : [];
    const existing = linkByKey.get(key);
    if (existing) {
      if (!existing.raw.includes(edge.relationship_type)) existing.raw.push(edge.relationship_type);
      for (const line of lines) if (!existing.lines.includes(line)) existing.lines.push(line);
      return;
    }
    linkByKey.set(key, { id: edge.id, type, raw: [edge.relationship_type], s, t, lines });
  };
  const external = (target: string, specifier: string) => {
    const pkg = packageOf(target);
    const id = `ext:${pkg}`;
    let entity = byId.get(id);
    if (!entity) {
      entity = {
        id, kind: "external", nodeType: "external", label: pkg, qual: pkg, file: null, line: null, end: null, language: null,
        module: null, parent: null, cluster: "external", signature: null, returnType: null, decorators: [], deg: 0,
        isTest: false, names: [],
      };
      add(entity);
    }
    if (specifier && !entity.names.includes(specifier) && entity.names.length < 40) entity.names.push(specifier);
    return id;
  };

  for (const edge of document.edges) {
    const source = byId.get(edge.source_id);
    if (!source) continue;
    const targetName = str(edge.metadata.target_name) ?? "";
    switch (edge.relationship_type) {
      case "imports":
        if (edge.resolution === "internal" && edge.target_id && byId.has(edge.target_id)) addLink(edge, "imports", source.id, edge.target_id);
        else if (edge.resolution === "external" && targetName) addLink(edge, "imports", source.id, external(targetName, targetName));
        else if (edge.resolution === "unresolved") {
          unresolvedImports += 1;
          const id = `unres:${edge.id}`;
          add({
            id, kind: "unresolved", nodeType: "unresolved", label: targetName || "unresolved import", qual: targetName || "unresolved import",
            file: source.file, line: Array.isArray(edge.metadata.lines) ? num(edge.metadata.lines[0]) : null, end: null,
            language: source.language, module: source.module, parent: null, cluster: "external", signature: null, returnType: null,
            decorators: [], deg: 0, isTest: false, names: targetName ? [targetName] : [],
          });
          addLink(edge, "imports", source.id, id);
        }
        break;
      case "calls":
        if (edge.target_id && byId.has(edge.target_id)) addLink(edge, "calls", source.id, edge.target_id);
        else if (edge.resolution === "external") externalCalls += 1;
        else if (edge.resolution === "unresolved") unresolvedCalls += 1;
        break;
      case "inherits":
      case "implements":
        if (edge.target_id && byId.has(edge.target_id)) addLink(edge, "inherits", source.id, edge.target_id);
        break;
      case "defines":
      case "contains":
        if (edge.target_id && byId.has(edge.target_id)) addLink(edge, "contains", source.id, edge.target_id);
        break;
      case "references":
      case "uses":
        if (edge.target_id && byId.has(edge.target_id)) addLink(edge, "references", source.id, edge.target_id);
        break;
      default:
        break;
    }
  }

  const links = [...linkByKey.values()];
  const out = new Map<string, Link[]>();
  const inn = new Map<string, Link[]>();
  for (const entity of entities) {
    out.set(entity.id, []);
    inn.set(entity.id, []);
  }
  for (const link of links) {
    out.get(link.s)?.push(link);
    inn.get(link.t)?.push(link);
    if (link.type !== "contains") {
      const s = byId.get(link.s);
      const t = byId.get(link.t);
      if (s) s.deg += 1;
      if (t) t.deg += 1;
    }
  }
  // A method's parent comes from containment when the backend did not name it.
  for (const link of links) {
    if (link.type !== "contains") continue;
    const child = byId.get(link.t);
    const parent = byId.get(link.s);
    if (child && parent && !child.parent && parent.kind !== "module") child.parent = parent.id;
  }

  const symbolsByFile = new Map<string, Entity[]>();
  const byName = new Map<string, string[]>();
  for (const entity of entities) {
    if (!SYMBOL_KINDS.has(entity.kind) || !entity.file) continue;
    symbolsByFile.set(entity.file, [...(symbolsByFile.get(entity.file) ?? []), entity]);
    byName.set(entity.label, [...(byName.get(entity.label) ?? []), entity.id]);
  }
  for (const list of symbolsByFile.values()) list.sort((a, b) => (a.line ?? 0) - (b.line ?? 0));

  const clusterIds = [...new Set(entities.filter((entity) => entity.kind === "module").map((entity) => entity.cluster))].sort();
  const clusters: Cluster[] = clusterIds.map((id) => ({ id, label: clusterLabel(id), path: id }));
  if (entities.some((entity) => entity.cluster === "external")) clusters.push({ id: "external", label: "external packages", path: "" });

  const kinds = { module: 0, class: 0, function: 0, method: 0, external: 0, unresolved: 0 } as Record<EntityKind, number>;
  for (const entity of entities) kinds[entity.kind] += 1;
  const linkCounts = { imports: 0, calls: 0, inherits: 0, contains: 0, references: 0 } as Record<LinkType, number>;
  for (const link of links) linkCounts[link.type] += 1;

  return {
    repositoryId: document.repository_id,
    name: repositoryNode?.name ?? "",
    path: typeof metadata.path === "string" ? metadata.path : (str(repositoryNode?.metadata.path) ?? null),
    metadata, entities, byId, links, out, inn, files, fileByPath, clusters, symbolsByFile, byName,
    counts: { kinds, links: linkCounts, externalCalls, unresolvedCalls, unresolvedImports },
    languages: languageShares(files, metadata),
  };
}

/** Language shares by file count: the backend's per-language source counts, the rest as "Other". */
export function languageShares(files: readonly FileEntry[], metadata: RepositoryNodeMetadata): LanguageShare[] {
  const counts = new Map<string, number>();
  const declared = metadata.languages && typeof metadata.languages === "object" ? metadata.languages : null;
  if (declared && Object.keys(declared).length) {
    for (const [name, value] of Object.entries(declared)) if (typeof value === "number" && value > 0) counts.set(name, value);
  } else {
    for (const file of files) if (file.isSource) counts.set(file.language, (counts.get(file.language) ?? 0) + 1);
  }
  const known = [...counts.values()].reduce((sum, value) => sum + value, 0);
  const total = Math.max(files.length, known);
  if (total > known) counts.set("Other", total - known);
  return [...counts.entries()]
    .map(([name, value]) => ({ name, files: value, pct: total ? (value / total) * 100 : 0 }))
    .sort((a, b) => (a.name === "Other" ? 1 : b.name === "Other" ? -1 : b.files - a.files));
}

/** Relationships of one entity, grouped the way the design's inspectors list them. */
export interface RelationGroup {
  type: LinkType;
  label: string;
  items: Array<{ entity: Entity; link: Link }>;
}

const OUT_LABEL: Record<LinkType, string> = {
  calls: "Calls", imports: "Imports", inherits: "Inherits from", contains: "Contains", references: "References",
};
const IN_LABEL: Record<LinkType, string> = {
  calls: "Called by", imports: "Imported by", inherits: "Inherited by", contains: "Defined in", references: "Referenced by",
};
const GROUP_ORDER: LinkType[] = ["calls", "imports", "inherits", "references", "contains"];

export function relationGroups(model: RepoModel, id: string, direction: "out" | "in"): RelationGroup[] {
  const list = (direction === "out" ? model.out.get(id) : model.inn.get(id)) ?? [];
  const groups = new Map<LinkType, RelationGroup>();
  for (const link of list) {
    const entity = model.byId.get(direction === "out" ? link.t : link.s);
    if (!entity) continue;
    const group = groups.get(link.type) ?? { type: link.type, label: (direction === "out" ? OUT_LABEL : IN_LABEL)[link.type], items: [] };
    group.items.push({ entity, link });
    groups.set(link.type, group);
  }
  for (const group of groups.values()) group.items.sort((a, b) => a.entity.qual.localeCompare(b.entity.qual));
  return GROUP_ORDER.filter((type) => groups.has(type)).map((type) => groups.get(type)!);
}

/** Incoming and outgoing relationships, not counting containment. */
export function degreeOf(model: RepoModel, id: string): { inN: number; outN: number } {
  const inN = (model.inn.get(id) ?? []).filter((link) => link.type !== "contains").length;
  const outN = (model.out.get(id) ?? []).filter((link) => link.type !== "contains").length;
  return { inN, outN };
}

/** The symbol a name in a file most likely means: one in the same file, else the only one with that name. */
export function resolveName(model: RepoModel, name: string, file: string | null): string | null {
  const ids = model.byName.get(name);
  if (!ids?.length) return null;
  if (file) {
    const local = ids.filter((id) => model.byId.get(id)?.file === file);
    if (local.length === 1) return local[0]!;
  }
  return ids.length === 1 ? ids[0]! : null;
}
