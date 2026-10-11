// Light runtime checks of backend responses. TypeScript types say what the backend promises; these
// checks make sure a response actually has that shape before the UI relies on it, so a wrong server,
// a proxy error page or a changed contract shows up as a clear "malformed response" error.

type Kind = "string" | "number" | "boolean" | "array" | "object";
type FieldSpec = Kind | `${Kind}?`;

export class MalformedResponseError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MalformedResponseError";
  }
}

function kindOf(value: unknown): Kind | "null" | "undefined" | "other" {
  if (value === null) return "null";
  if (value === undefined) return "undefined";
  if (Array.isArray(value)) return "array";
  const type = typeof value;
  if (type === "string" || type === "number" || type === "boolean" || type === "object") return type;
  return "other";
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return kindOf(value) === "object";
}

/** Check that `value` is an object whose fields have the given kinds ("x?" also allows null/missing). */
export function expectShape<T>(value: unknown, shape: Record<string, FieldSpec>, name: string): T {
  if (!isRecord(value)) throw new MalformedResponseError(`${name}: expected an object`);
  for (const [field, spec] of Object.entries(shape)) {
    const optional = spec.endsWith("?");
    const expected = (optional ? spec.slice(0, -1) : spec) as Kind;
    const actual = kindOf(value[field]);
    if (actual === expected) continue;
    if (optional && (actual === "null" || actual === "undefined")) continue;
    throw new MalformedResponseError(`${name}.${field}: expected ${expected}, got ${actual}`);
  }
  return value as T;
}

/** expectShape for every item of an array field. */
export function expectItems(value: unknown, field: string, shape: Record<string, FieldSpec>, name: string): void {
  const items = isRecord(value) ? value[field] : undefined;
  if (!Array.isArray(items)) throw new MalformedResponseError(`${name}.${field}: expected array`);
  items.forEach((item, index) => expectShape(item, shape, `${name}.${field}[${index}]`));
}

// Shapes shared by several endpoints.

export const MESSAGE_SHAPE = {
  message_id: "string", role: "string", kind: "string", content: "string", timestamp: "string",
  confidence: "string?", citations: "array", queries_used: "array", limitations: "array",
  referenced_entities: "array", claims: "array", resolved_references: "array",
} as const;

export const CITATION_SHAPE = {
  evidence_id: "string", evidence_type: "string", file: "string?", start_line: "number?", end_line: "number?",
  symbol: "string?", node_id: "string?", source_query: "string",
} as const;

export const GRAPH_NODE_SHAPE = {
  id: "string", node_type: "string", name: "string", qualified_name: "string", repository_id: "string",
  file_path: "string?", start_line: "number?", end_line: "number?", metadata: "object",
} as const;

export const STATISTICS_SHAPE = {
  repository_id: "string", total_nodes: "number", total_edges: "number", nodes_by_type: "object",
  edges_by_type: "object", files: "number", symbols: "number", resolved_edges: "number",
  unresolved_edges: "number", external_edges: "number", cycle_count: "number", potentially_orphaned: "number",
} as const;

export function expectMessage(value: unknown, name: string): void {
  expectShape(value, MESSAGE_SHAPE, name);
  expectItems(value, "citations", CITATION_SHAPE, name);
}
