// The one place the workspace talks to the TRACE backend. Every request goes through `request`:
// same-origin /api paths (proxied to the backend by the Vite server), JSON in and out, a timeout,
// TRACE's error envelope turned into ApiError, and the response's shape checked before it is used.
// The backend is read-only; the only state these calls change is TRACE's in-memory graphs and chats.

import type {
  AIHealthResponse, ChatReply, Conversation, CycleKind, CycleReport, DeletedConversation, GraphDocument, GraphNode,
  GraphResponse, GraphStatistics, HealthResponse, MessageList, NeighborResult, NodeSearchResult, NodeType,
  OrphanReport, Query, QueryResponse, SourceExcerpt,
} from "../types/api";
import {
  GRAPH_NODE_SHAPE, MalformedResponseError, STATISTICS_SHAPE, expectItems, expectMessage, expectShape, isRecord,
} from "./validate";

export const API_BASE = "/api";
/** The backend the dev/preview server proxies to (VITE_TRACE_API_URL), for display only. */
export const API_TARGET: string = typeof __TRACE_API_TARGET__ === "string" ? __TRACE_API_TARGET__ : "";

const DEFAULT_TIMEOUT_MS = 30_000;
const ANALYSIS_TIMEOUT_MS = 10 * 60_000;
let aiTimeoutMs = 300_000;

/** Seconds to wait for AI answers (chat). Set from the workspace settings. */
export function setAiTimeout(seconds: number): void {
  aiTimeoutMs = Math.max(10, seconds) * 1000;
}

export type ApiErrorKind = "http" | "network" | "timeout" | "aborted" | "malformed";

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status: number | null;
  readonly code: string;
  readonly details: Array<Record<string, unknown>> | null;

  constructor(kind: ApiErrorKind, status: number | null, code: string, message: string,
              details: Array<Record<string, unknown>> | null = null) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

type QueryValue = string | number | boolean | null | undefined | ReadonlyArray<string>;

interface RequestOptions {
  query?: Record<string, QueryValue>;
  body?: unknown;
  timeoutMs?: number;
  signal?: AbortSignal;
}

function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) value.forEach((item) => params.append(key, item));
    else params.append(key, String(value));
  }
  const search = params.toString();
  return `${API_BASE}${path}${search ? `?${search}` : ""}`;
}

async function request<T>(method: string, path: string, validate: (value: unknown) => T,
                          options: RequestOptions = {}): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  const onAbort = () => controller.abort();
  options.signal?.addEventListener("abort", onAbort, { once: true });

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.query), {
      method,
      headers: options.body === undefined ? { Accept: "application/json" }
        : { Accept: "application/json", "Content-Type": "application/json" },
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: controller.signal,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    if (timedOut) throw new ApiError("timeout", null, "request_timeout", "The request took too long and was stopped.");
    if (options.signal?.aborted) throw new ApiError("aborted", null, "aborted", "The request was cancelled.");
    throw new ApiError("network", null, "backend_offline", "The TRACE backend could not be reached.");
  } finally {
    window.clearTimeout(timer);
    options.signal?.removeEventListener("abort", onAbort);
  }

  let payload: unknown = undefined;
  const text = await response.text().catch(() => "");
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = undefined;
    }
  }

  if (!response.ok) {
    const envelope = isRecord(payload) && isRecord(payload.error) ? payload.error : null;
    if (envelope && typeof envelope.code === "string" && typeof envelope.message === "string") {
      const details = Array.isArray(envelope.details) ? envelope.details.filter(isRecord) : null;
      throw new ApiError("http", response.status, envelope.code, envelope.message, details);
    }
    // No TRACE error envelope: the dev proxy could not reach the backend, or something else answered.
    if (response.status >= 500) {
      throw new ApiError("network", response.status, "backend_offline", "The TRACE backend could not be reached.");
    }
    throw new ApiError("http", response.status, "http_error", `The backend answered HTTP ${response.status}.`);
  }
  if (payload === undefined) {
    throw new ApiError("malformed", response.status, "malformed_response", "The backend's response was not JSON.");
  }
  try {
    return validate(payload);
  } catch (error) {
    const detail = error instanceof MalformedResponseError ? error.message : "unexpected shape";
    throw new ApiError("malformed", response.status, "malformed_response",
      `The backend's response did not have the expected shape (${detail}).`);
  }
}

// -- validators -----------------------------------------------------------------------------------

const asHealth = (v: unknown) => expectShape<HealthResponse>(v, { status: "string", version: "string" }, "health");
const asAIHealth = (v: unknown) =>
  expectShape<AIHealthResponse>(v, { available: "boolean", configured: "boolean" }, "ai_health");
const asStatistics = (v: unknown) => expectShape<GraphStatistics>(v, STATISTICS_SHAPE, "statistics");
const asNode = (v: unknown) => expectShape<GraphNode>(v, GRAPH_NODE_SHAPE, "node");

function asGraphResponse(v: unknown): GraphResponse {
  const value = expectShape<GraphResponse>(v, { repository_id: "string", statistics: "object", metadata: "object" }, "graph");
  asStatistics(value.statistics);
  expectShape(value.metadata, { analysis_id: "string", trace_version: "string", analysis_ms: "number",
                                build_ms: "number", truncated: "boolean", warnings: "array" }, "graph.metadata");
  return value;
}

function asDocument(v: unknown): GraphDocument {
  const value = expectShape<GraphDocument>(v, { repository_id: "string", nodes: "array", edges: "array" }, "document");
  expectItems(value, "nodes", GRAPH_NODE_SHAPE, "document");
  expectItems(value, "edges", { id: "string", source_id: "string", target_id: "string?", relationship_type: "string",
                                resolution: "string", metadata: "object" }, "document");
  return value;
}

function asNeighbors(v: unknown): NeighborResult {
  const value = expectShape<NeighborResult>(v, { node: "object", direction: "string", total: "number",
                                                 truncated: "boolean", results: "array" }, "neighbors");
  asNode(value.node);
  expectItems(value, "results", { edge: "object", node: "object?" }, "neighbors");
  return value;
}

function asSearch(v: unknown): NodeSearchResult {
  const value = expectShape<NodeSearchResult>(v, { total: "number", truncated: "boolean", nodes: "array" }, "search");
  expectItems(value, "nodes", GRAPH_NODE_SHAPE, "search");
  return value;
}

const asCycles = (v: unknown) =>
  expectShape<CycleReport>(v, { kind: "string", total: "number", truncated: "boolean", groups: "array" }, "cycles");
const asOrphans = (v: unknown) => expectShape<OrphanReport>(v, { total: "number", truncated: "boolean",
                                                                  potentially_orphaned: "array", note: "string" }, "orphans");

function asQueryResponse(v: unknown): QueryResponse {
  const value = expectShape<QueryResponse>(v, { query: "object", repository_id: "string", results: "array",
                                                total: "number", returned: "number", truncated: "boolean",
                                                notes: "array", execution: "object", summary: "object" }, "query");
  expectItems(value, "results", { kind: "string" }, "query");
  return value;
}

function asConversation(v: unknown): Conversation {
  const value = expectShape<Conversation>(v, { conversation_id: "string", repository_id: "string", created_at: "string",
                                               updated_at: "string", messages: "array", metadata: "object" }, "conversation");
  value.messages.forEach((message, index) => expectMessage(message, `conversation.messages[${index}]`));
  expectShape(value.metadata, { message_count: "number", turns: "number" }, "conversation.metadata");
  return value;
}

function asMessageList(v: unknown): MessageList {
  const value = expectShape<MessageList>(v, { conversation_id: "string", repository_id: "string", total: "number",
                                              messages: "array" }, "messages");
  value.messages.forEach((message, index) => expectMessage(message, `messages[${index}]`));
  return value;
}

function asReply(v: unknown): ChatReply {
  expectMessage(v, "reply");
  return expectShape<ChatReply>(v, { conversation_id: "string", repository_id: "string", user_message_id: "string" }, "reply");
}

const asDeleted = (v: unknown) =>
  expectShape<DeletedConversation>(v, { conversation_id: "string", deleted: "boolean" }, "deleted");

function asSource(v: unknown): SourceExcerpt {
  const value = expectShape<SourceExcerpt>(v, { repository_id: "string", file_path: "string", start_line: "number",
                                                end_line: "number", lines: "array", truncated: "boolean",
                                                changed_since_analysis: "boolean", redactions: "number" }, "source");
  expectItems(value, "lines", { number: "number", text: "string" }, "source");
  return value;
}

// -- endpoints ------------------------------------------------------------------------------------

export type NeighborKind =
  | "children" | "parents" | "callers" | "callees" | "dependencies" | "dependents" | "subclasses" | "base-classes";

const enc = encodeURIComponent;

export const api = {
  health: (signal?: AbortSignal) => request("GET", "/health", asHealth, { signal, timeoutMs: 8_000 }),
  aiHealth: (signal?: AbortSignal) => request("GET", "/ai/health", asAIHealth, { signal, timeoutMs: 8_000 }),

  /** Analyze a repository and build its graph (read-only). Replaces an older graph of the same path. */
  buildGraph: (path: string, signal?: AbortSignal) =>
    request("POST", "/graph", asGraphResponse, { body: { path, include_graph: false }, timeoutMs: ANALYSIS_TIMEOUT_MS, signal }),
  /** Analyze a repository with a caller-controlled abort (the request stops; the backend may still finish). */
  buildGraphAbortable: (path: string, signal: AbortSignal) =>
    request("POST", "/graph", asGraphResponse, { body: { path, include_graph: false }, timeoutMs: ANALYSIS_TIMEOUT_MS, signal }),
  /** The stored graph, narrowed to the given node types (GET /api/graph/document). Nothing is re-analyzed. */
  graphDocument: (repositoryId: string, nodeTypes: readonly NodeType[], signal?: AbortSignal) =>
    request("GET", "/graph/document", asDocument,
      { query: { repository_id: repositoryId, node_type: nodeTypes }, timeoutMs: 120_000, signal }),
  statistics: (repositoryId: string, signal?: AbortSignal) =>
    request("GET", "/graph/statistics", asStatistics, { query: { repository_id: repositoryId }, signal }),
  node: (repositoryId: string, nodeId: string, signal?: AbortSignal) =>
    request("GET", `/graph/node/${enc(nodeId)}`, asNode, { query: { repository_id: repositoryId }, signal }),
  neighbors: (repositoryId: string, nodeId: string, kind: NeighborKind, maxResults = 50, signal?: AbortSignal) =>
    request("GET", `/graph/node/${enc(nodeId)}/${kind}`, asNeighbors,
      { query: { repository_id: repositoryId, max_results: maxResults }, signal }),
  searchNodes: (repositoryId: string, filters: { name?: string; qualified_name?: string; file_path?: string;
                                                  node_type?: NodeType }, maxResults = 50, signal?: AbortSignal) =>
    request("GET", "/graph/search", asSearch, { query: { repository_id: repositoryId, ...filters, max_results: maxResults }, signal }),
  cycles: (repositoryId: string, kind: CycleKind, maxResults = 20, signal?: AbortSignal) =>
    request("GET", "/graph/cycles", asCycles, { query: { repository_id: repositoryId, kind, max_results: maxResults }, signal }),
  orphans: (repositoryId: string, maxResults = 20, signal?: AbortSignal) =>
    request("GET", "/graph/orphans", asOrphans, { query: { repository_id: repositoryId, max_results: maxResults }, signal }),

  /** POST /api/query: one deterministic Phase 4 query. */
  query: (repositoryId: string, query: Query, signal?: AbortSignal) =>
    request("POST", "/query", asQueryResponse, { body: { repository_id: repositoryId, query }, timeoutMs: 120_000, signal }),

  createConversation: (repositoryId: string) =>
    request("POST", "/chat/conversations", asConversation, { body: { repository_id: repositoryId }, timeoutMs: 60_000 }),
  conversation: (conversationId: string, signal?: AbortSignal) =>
    request("GET", `/chat/conversations/${enc(conversationId)}`, asConversation, { signal }),
  messages: (conversationId: string, limit?: number, signal?: AbortSignal) =>
    request("GET", `/chat/conversations/${enc(conversationId)}/messages`, asMessageList, { query: { limit }, signal }),
  sendMessage: (conversationId: string, content: string, signal?: AbortSignal) =>
    request("POST", `/chat/conversations/${enc(conversationId)}/messages`, asReply,
      { body: { content }, timeoutMs: aiTimeoutMs, signal }),
  clearConversation: (conversationId: string) =>
    request("POST", `/chat/conversations/${enc(conversationId)}/clear`, asConversation, { timeoutMs: aiTimeoutMs }),
  deleteConversation: (conversationId: string) =>
    request("DELETE", `/chat/conversations/${enc(conversationId)}`, asDeleted, { timeoutMs: aiTimeoutMs }),

  /** Phase 7: bounded, redacted lines of an analyzed file. */
  source: (repositoryId: string, filePath: string, startLine: number, endLine: number, signal?: AbortSignal) =>
    request("GET", "/source", asSource, {
      query: { repository_id: repositoryId, file_path: filePath, start_line: startLine, end_line: endLine }, signal,
    }),
};
