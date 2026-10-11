// Types of the TRACE backend's JSON responses (Phases 1–7). They mirror the Pydantic models in
// backend/app: field names, optionality and enum values are the backend's. Nothing here is invented:
// if a value is not in a response, it is not in these types.

// -- system ---------------------------------------------------------------------------------------

export interface HealthResponse {
  status: "ok";
  service: string;
  version: string;
}

export interface AIHealthResponse {
  available: boolean;
  configured: boolean;
  provider?: string | null;
  model?: string | null;
  reason?: string | null;
  checked_live?: boolean | null;
  prompt_version?: string | null;
  details?: Record<string, unknown> | null;
}

export interface ErrorDetail {
  code: string;
  message: string;
  details?: Array<Record<string, unknown>> | null;
}

export interface ErrorResponse {
  error: ErrorDetail;
}

// -- graph (Phase 3) ------------------------------------------------------------------------------

export type NodeType =
  | "repository" | "directory" | "file" | "module" | "class" | "function" | "method" | "variable"
  | "interface" | "type" | "enum";

export type EdgeType =
  | "imports" | "contains" | "parent_of" | "calls" | "inherits" | "implements" | "references" | "defines"
  | "uses" | "depends_on";

export type TargetResolution = "internal" | "external" | "unresolved";
export type EdgeConfidence = "confirmed" | "inferred";
export type CycleKind = "imports" | "files" | "calls" | "symbols";

export interface GraphNode {
  id: string;
  node_type: NodeType;
  name: string;
  qualified_name: string;
  repository_id: string;
  file_path: string | null;
  language: string | null;
  start_line: number | null;
  end_line: number | null;
  start_column: number | null;
  end_column: number | null;
  metadata: Record<string, unknown>;
}

export interface GraphEdge {
  id: string;
  source_id: string;
  target_id: string | null;
  relationship_type: EdgeType;
  resolved: boolean;
  resolution: TargetResolution;
  confidence: EdgeConfidence | null;
  metadata: Record<string, unknown>;
}

export interface Neighbor {
  edge: GraphEdge;
  node: GraphNode | null;
}

export interface NeighborResult {
  node: GraphNode;
  direction: "outgoing" | "incoming";
  relationship_types: EdgeType[];
  total: number;
  truncated: boolean;
  results: Neighbor[];
}

export interface NodeSearchResult {
  total: number;
  truncated: boolean;
  nodes: GraphNode[];
}

export interface NodeSummary {
  id: string;
  node_type: NodeType;
  name: string;
  qualified_name: string;
  file_path: string | null;
  start_line: number | null;
}

export interface CycleGroup {
  kind: CycleKind;
  size: number;
  nodes: NodeSummary[];
  cycle: string[];
  cycle_relationships: EdgeType[];
  description: string;
}

export interface CycleReport {
  kind: CycleKind;
  relationship_types: EdgeType[];
  total: number;
  truncated: boolean;
  groups: CycleGroup[];
}

export interface OrphanItem {
  node: NodeSummary;
  reason: string;
}

export interface OrphanReport {
  note: string;
  total: number;
  truncated: boolean;
  excluded: Record<string, number>;
  potentially_orphaned: OrphanItem[];
}

export interface GraphStatistics {
  repository_id: string;
  total_nodes: number;
  total_edges: number;
  nodes_by_type: Record<string, number>;
  edges_by_type: Record<string, number>;
  directories: number;
  files: number;
  symbols: number;
  resolved_edges: number;
  unresolved_edges: number;
  external_edges: number;
  connected_components: number;
  largest_component: number;
  cycle_count: number;
  cycles_by_kind: Record<string, number>;
  potentially_orphaned: number;
}

export interface GraphBuildMetadata {
  analysis_id: string;
  trace_version: string;
  format_version: string;
  analysis_ms: number;
  build_ms: number;
  truncated: boolean;
  warnings: string[];
}

export interface GraphResponse {
  repository_id: string;
  graph: unknown | null;
  statistics: GraphStatistics;
  metadata: GraphBuildMetadata;
}

/** A stored graph's nodes and edges (GET /api/graph/document, or POST /api/graph with include_graph). */
export interface GraphDocument {
  format_version: string;
  repository_id: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

/** Metadata the analysis stores on the repository node (GET /api/graph/node/{repository_id}). */
export interface RepositoryNodeMetadata {
  path?: string;
  total_files?: number;
  source_files?: number;
  total_lines?: number;
  source_lines?: number;
  total_size_bytes?: number;
  directory_count?: number;
  skipped_count?: number;
  languages?: Record<string, number>;
  analysis_schema_version?: string;
  truncated?: boolean;
}

// -- query engine (Phase 4) -----------------------------------------------------------------------

export const QUERY_TYPES = [
  "FIND_SYMBOL", "FIND_FILE", "FIND_CLASS", "FIND_FUNCTION", "FIND_METHOD", "FIND_REFERENCES", "FIND_CALLERS",
  "FIND_CALLEES", "FIND_DEPENDENCIES", "FIND_DEPENDENTS", "FIND_CHILDREN", "FIND_PARENTS", "FIND_SUBCLASSES",
  "FIND_BASE_CLASSES", "FIND_PATH", "FIND_IMPACT", "FIND_CYCLES", "FIND_ORPHANS", "FIND_UNRESOLVED", "SEARCH_CODE",
  "SEARCH_FILES", "SEARCH_SYMBOLS",
] as const;
export type QueryType = (typeof QUERY_TYPES)[number];

export interface QueryFilters {
  directory?: string | null;
  exclude_directories?: string[];
  extension?: string[];
  name?: string | null;
  name_contains?: string | null;
  qualified_name?: string | null;
  symbol_type?: string[];
}

export interface QueryOptions {
  case_sensitive?: boolean;
  exact?: boolean;
  whole_word?: boolean;
  context_lines?: number;
  include_non_source?: boolean;
  include_members?: boolean;
  cycle_kind?: CycleKind;
}

export interface Query {
  type: QueryType;
  target?: string | null;
  source?: string | null;
  node_type?: NodeType[];
  relationship_type?: EdgeType[];
  file_path?: string | null;
  language?: string[];
  max_depth?: number | null;
  max_results?: number | null;
  max_nodes?: number;
  include_external?: boolean;
  include_unresolved?: boolean;
  repository_id?: string | null;
  filters?: QueryFilters;
  options?: QueryOptions;
}

export interface NodeRef {
  node_id: string;
  node_type: NodeType;
  name: string;
  qualified_name: string;
  file_path: string | null;
  language: string | null;
  start_line: number | null;
  end_line: number | null;
}

export interface Endpoint {
  node_id: string | null;
  name: string;
  node_type: NodeType | null;
  file_path: string | null;
  resolution: TargetResolution;
}

export interface PathStep {
  node_id: string | null;
  name: string;
  node_type: NodeType | null;
  file_path: string | null;
  relationship: EdgeType | null;
}

export interface SymbolResult {
  kind: "symbol";
  node_id: string;
  name: string;
  qualified_name: string;
  node_type: NodeType;
  symbol_type: string | null;
  language: string | null;
  file_path: string | null;
  start_line: number | null;
  end_line: number | null;
  signature: string | null;
  match_type: string | null;
  match_score: number | null;
  matched_field: string | null;
  reason: string;
}

export interface FileResult {
  kind: "file";
  node_id: string;
  path: string;
  name: string;
  language: string | null;
  extension: string | null;
  category: string | null;
  is_source: boolean | null;
  size_bytes: number | null;
  line_count: number | null;
  symbol_count: number | null;
  match_type: string | null;
  match_score: number | null;
  matched_field: string | null;
  reason: string;
}

export interface RelationshipResult {
  kind: "relationship";
  node: NodeRef | null;
  name: string;
  relationship: EdgeType;
  relationships: EdgeType[];
  direction: "incoming" | "outgoing";
  source: Endpoint;
  target: Endpoint;
  resolved: boolean;
  resolution: TargetResolution;
  confidence: EdgeConfidence | null;
  location: { file_path: string | null; lines: number[] };
  depth: number | null;
  path: PathStep[];
  edge_ids: string[];
  reason: string;
}

export interface FoundPath {
  kind: "path";
  found: boolean;
  depth: number;
  path: PathStep[];
  relationships: EdgeType[];
  edge_ids: string[];
  description: string;
  reason: string;
}

export interface ImpactedNode {
  kind: "impact";
  impact: "potential";
  node: NodeRef;
  depth: number;
  relationship: EdgeType;
  path: PathStep[];
  through: NodeRef | null;
  reason: string;
}

export interface CycleResult {
  kind: "cycle";
  cycle_kind: CycleKind;
  size: number;
  nodes: NodeRef[];
  nodes_truncated: boolean;
  cycle: PathStep[];
  description: string;
  reason: string;
}

export interface OrphanResult {
  kind: "orphan";
  status: "potentially_orphaned";
  node: NodeRef;
  reason: string;
}

export interface CodeLine {
  line: number;
  text: string;
}

export interface CodeMatch {
  kind: "code";
  file_id: string;
  file_path: string;
  language: string | null;
  line: number;
  column: number;
  line_text: string;
  match_count: number;
  context_before: CodeLine[];
  context_after: CodeLine[];
  changed_since_analysis: boolean;
  match_type: "phrase" | "all_terms";
  reason: string;
}

export type QueryResultItem =
  | SymbolResult | FileResult | RelationshipResult | FoundPath | ImpactedNode | CycleResult | OrphanResult | CodeMatch;

export interface ResolvedTarget {
  input: string;
  node: NodeRef;
  match_type: string;
  reason: string;
}

export interface QueryExecution {
  duration_ms: number;
  cached: boolean;
  index?: string | null;
  candidates_examined?: number | null;
  explored_nodes?: number | null;
  files_scanned?: number | null;
  bytes_scanned?: number | null;
}

export interface QueryResponse {
  query: Query;
  repository_id: string;
  resolved_target: ResolvedTarget | null;
  resolved_source: ResolvedTarget | null;
  results: QueryResultItem[];
  total: number;
  returned: number;
  truncated: boolean;
  limit_reached: string | null;
  summary: Record<string, unknown>;
  notes: string[];
  execution: QueryExecution;
}

// -- AI reasoning (Phase 5) -----------------------------------------------------------------------

export type AnswerConfidence = "HIGH" | "MEDIUM" | "LOW" | "INSUFFICIENT_EVIDENCE";
export type ClaimStatus = "CONFIRMED" | "INFERRED" | "UNKNOWN";
export type EvidenceType =
  | "symbol" | "file" | "directory" | "relationship" | "unresolved" | "path" | "impact" | "code_match" | "cycle"
  | "orphan" | "statistics";

export interface Citation {
  evidence_id: string;
  evidence_type: EvidenceType;
  file: string | null;
  start_line: number | null;
  end_line: number | null;
  symbol: string | null;
  node_id: string | null;
  source_query: string;
}

export interface Claim {
  text: string;
  status: ClaimStatus;
  evidence_ids: string[];
  verified: boolean;
  note: string | null;
}

export interface AIUsage {
  provider: string;
  model: string;
  served_by: string[];
  llm_calls: number;
  input_tokens: number | null;
  output_tokens: number | null;
  duration_ms: number;
  prompt_version: string;
}

// -- chat (Phase 6) -------------------------------------------------------------------------------

export type MessageRole = "USER" | "ASSISTANT" | "SYSTEM";
export type MessageKind = "question" | "answer" | "clarification" | "notice";
export type EntityRole = "subject" | "result" | "mentioned" | "candidate";

export interface ReferencedEntity {
  node_id: string;
  name: string;
  kind: string;
  file_path: string | null;
  start_line: number | null;
  end_line: number | null;
  role: EntityRole;
  group: string | null;
  relationship: string | null;
  source_query: string | null;
}

export interface ResolvedReference {
  phrase: string;
  method: "subject" | "typed" | "group" | "file_of_subject" | "clarification";
  entities: ReferencedEntity[];
  from_message_id: string | null;
}

export interface ClarificationCandidate {
  number: number;
  node_id: string;
  name: string;
  kind: string;
  file_path: string | null;
  start_line: number | null;
}

export interface Clarification {
  reason: "ambiguous_name" | "ambiguous_reference" | "unresolved_reference";
  phrase: string;
  candidates: ClarificationCandidate[];
}

export interface ChatMessage {
  message_id: string;
  role: MessageRole;
  kind: MessageKind;
  content: string;
  timestamp: string;
  confidence: AnswerConfidence | null;
  citations: Citation[];
  evidence_count: number | null;
  queries_used: string[];
  limitations: string[];
  referenced_entities: ReferencedEntity[];
  claims: Claim[];
  resolved_references: ResolvedReference[];
  interpreted_question: string | null;
  clarification: Clarification | null;
  usage: AIUsage | null;
  analysis_id: string | null;
  error_code: string | null;
}

export interface ConversationMetadata {
  repository_name: string | null;
  message_count: number;
  turns: number;
  dropped_messages: number;
  focus: ReferencedEntity | null;
  pending_clarification: boolean;
  analysis_id: string | null;
}

export interface Conversation {
  conversation_id: string;
  repository_id: string;
  created_at: string;
  updated_at: string;
  messages: ChatMessage[];
  metadata: ConversationMetadata;
}

export interface MessageList {
  conversation_id: string;
  repository_id: string;
  total: number;
  messages: ChatMessage[];
}

export interface ChatReply extends ChatMessage {
  conversation_id: string;
  repository_id: string;
  user_message_id: string;
}

export interface DeletedConversation {
  conversation_id: string;
  deleted: boolean;
}

// -- source excerpts (Phase 7) --------------------------------------------------------------------

export interface SourceLine {
  number: number;
  text: string;
}

export interface SourceExcerpt {
  repository_id: string;
  file_path: string;
  language: string | null;
  start_line: number;
  end_line: number;
  total_lines: number | null;
  lines: SourceLine[];
  truncated: boolean;
  changed_since_analysis: boolean;
  redactions: number;
}
