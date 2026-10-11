// Query Console: the Phase 4 deterministic query engine (POST /api/query) in the design's style. The
// form builds a structured Query; the backend validates it, resolves targets and runs it over the
// knowledge graph. Results are rendered by kind, exactly as returned; locations open in Source and
// graph nodes in Architecture. No AI is involved.

import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Button, EmptyState, ErrorPanel, IconButton, Notice, Spinner } from "../components/controls";
import { Icon } from "../components/Icon";
import { api } from "../services/api";
import { useActions } from "../state/actions";
import { useRepoState } from "../state/repoState";
import {
  type CycleKind, type EdgeType, type NodeType, type PathStep, type Query, type QueryResponse, type QueryResultItem, type QueryType,
} from "../types/api";
import type { Repository } from "../types/workspace";
import { describeError, type FriendlyError } from "../utils/errors";
import { formatDuration, formatLines, formatNumber, humanize } from "../utils/format";

interface TypeInfo {
  type: QueryType;
  help: string;
  target: "required" | "optional" | "none";
  source?: boolean;
  depth?: boolean;
  relationships?: boolean;
  code?: boolean;
  cycles?: boolean;
}

const GROUPS: Array<{ label: string; types: TypeInfo[] }> = [
  { label: "Lookup", types: [
    { type: "FIND_SYMBOL", target: "optional", help: "Exact name or qualified name, any case, or a qualified-name suffix." },
    { type: "FIND_FILE", target: "optional", help: "Exact path, path suffix, file name, or file name without extension." },
    { type: "FIND_CLASS", target: "optional", help: "FIND_SYMBOL restricted to classes." },
    { type: "FIND_FUNCTION", target: "optional", help: "FIND_SYMBOL restricted to functions." },
    { type: "FIND_METHOD", target: "optional", help: "FIND_SYMBOL restricted to methods." },
  ] },
  { label: "Search", types: [
    { type: "SEARCH_SYMBOLS", target: "required", help: "Ranked partial symbol search." },
    { type: "SEARCH_FILES", target: "required", help: "Ranked partial file search." },
    { type: "SEARCH_CODE", target: "required", code: true, help: "Static text search in the analyzed source files." },
  ] },
  { label: "Relationships", types: [
    { type: "FIND_REFERENCES", target: "required", relationships: true, help: "Direct uses of a node: calls, imports, inheritance, references, uses." },
    { type: "FIND_CALLERS", target: "required", depth: true, help: "What calls a symbol. Depth > 1 adds callers of callers." },
    { type: "FIND_CALLEES", target: "required", depth: true, help: "What a symbol calls, including external and unresolved calls." },
    { type: "FIND_DEPENDENCIES", target: "required", depth: true, relationships: true, help: "What a node needs, directly and transitively (default depth 3)." },
    { type: "FIND_DEPENDENTS", target: "required", depth: true, relationships: true, help: "What needs a node, directly and transitively (default depth 3)." },
    { type: "FIND_CHILDREN", target: "required", depth: true, help: "What a node contains or defines." },
    { type: "FIND_PARENTS", target: "required", depth: true, help: "What contains or defines a node." },
    { type: "FIND_SUBCLASSES", target: "required", depth: true, help: "Types inheriting from or implementing a type." },
    { type: "FIND_BASE_CLASSES", target: "required", depth: true, help: "Types a type inherits from or implements." },
  ] },
  { label: "Paths & impact", types: [
    { type: "FIND_PATH", target: "required", source: true, depth: true, relationships: true, help: "The shortest relationship path from source to target." },
    { type: "FIND_IMPACT", target: "required", depth: true, help: "Potential impact of changing a node: its static dependents, never a runtime guarantee." },
  ] },
  { label: "Structure", types: [
    { type: "FIND_CYCLES", target: "none", cycles: true, help: "Dependency cycles between files or symbols." },
    { type: "FIND_ORPHANS", target: "none", help: "Potentially orphaned code: no incoming static relationship. Not proof of dead code." },
    { type: "FIND_UNRESOLVED", target: "optional", help: "Relationships whose target could not be resolved statically." },
  ] },
];

const TYPE_INFO = new Map(GROUPS.flatMap((group) => group.types).map((info) => [info.type, info]));
const NODE_TYPES: NodeType[] = ["file", "directory", "module", "class", "function", "method", "variable", "interface", "type", "enum"];
const EDGE_TYPES: EdgeType[] = ["imports", "calls", "inherits", "implements", "references", "uses", "depends_on", "contains", "defines"];
const CYCLE_KINDS: CycleKind[] = ["files", "imports", "calls", "symbols"];

interface FormState {
  type: QueryType;
  target: string;
  source: string;
  maxResults: string;
  maxDepth: string;
  language: string;
  filePath: string;
  directory: string;
  nodeTypes: NodeType[];
  relationships: EdgeType[];
  caseSensitive: boolean;
  wholeWord: boolean;
  exact: boolean;
  contextLines: string;
  cycleKind: CycleKind;
}

const INITIAL: FormState = {
  type: "SEARCH_SYMBOLS", target: "", source: "", maxResults: "", maxDepth: "", language: "", filePath: "", directory: "",
  nodeTypes: [], relationships: [], caseSensitive: false, wholeWord: false, exact: false, contextLines: "2", cycleKind: "files",
};

function buildQuery(form: FormState): Query {
  const info = TYPE_INFO.get(form.type);
  const query: Query = { type: form.type };
  if (info?.target !== "none" && form.target.trim()) query.target = form.target.trim();
  if (info?.source && form.source.trim()) query.source = form.source.trim();
  if (form.maxResults) query.max_results = Number(form.maxResults);
  if (info?.depth && form.maxDepth) query.max_depth = Number(form.maxDepth);
  if (form.language.trim()) query.language = form.language.split(",").map((item) => item.trim()).filter(Boolean);
  if (form.filePath.trim()) query.file_path = form.filePath.trim();
  if (form.directory.trim()) query.filters = { directory: form.directory.trim() };
  if (form.nodeTypes.length) query.node_type = form.nodeTypes;
  if (info?.relationships && form.relationships.length) query.relationship_type = form.relationships;
  if (info?.code) {
    query.options = { case_sensitive: form.caseSensitive, whole_word: form.wholeWord, exact: form.exact,
                      context_lines: Number(form.contextLines || 0) };
  } else if (form.type === "SEARCH_SYMBOLS" || form.type === "SEARCH_FILES") {
    query.options = { case_sensitive: form.caseSensitive, exact: form.exact };
  }
  if (info?.cycles) query.options = { ...(query.options ?? {}), cycle_kind: form.cycleKind };
  return query;
}


export function QueriesPage() {
  const { repository } = useRepoState();
  return repository ? <QueryConsole key={repository.repository_id} repository={repository} /> : null;
}

function QueryConsole({ repository }: { repository: Repository }) {
  const { copy } = useActions();
  const [form, setForm] = useState<FormState>(INITIAL);
  const [result, setResult] = useState<QueryResponse | null>(null);
  const [error, setError] = useState<FriendlyError | null>(null);
  const [busy, setBusy] = useState(false);
  const [showJson, setShowJson] = useState(false);
  const info = TYPE_INFO.get(form.type);
  const query = useMemo(() => buildQuery(form), [form]);
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((current) => ({ ...current, [key]: value }));

  const run = async (event?: FormEvent, override?: Partial<FormState>) => {
    event?.preventDefault();
    const next = override ? { ...form, ...override } : form;
    if (override) setForm(next);
    setBusy(true);
    setError(null);
    try {
      setResult(await api.query(repository.repository_id, buildQuery(next)));
    } catch (reason) {
      setResult(null);
      setError(describeError(reason));
    } finally {
      setBusy(false);
    }
  };

  const toggle = <T,>(list: T[], value: T) => (list.includes(value) ? list.filter((item) => item !== value) : [...list, value]);
  const searchy = form.type === "SEARCH_SYMBOLS" || form.type === "SEARCH_FILES";

  return (
    <div className="page" data-screen-label="Queries">
      <div className="page__inner page__inner--wide">
        <div className="page-head">
          <div>
            <div className="eyebrow">ANALYZE</div>
            <h1 className="page-head__title">Query console</h1>
          </div>
          <span className="page-head__note">Deterministic queries over the knowledge graph of {repository.name}. No AI.</span>
        </div>

        <div className="qc">
          <form className="card qc-form" onSubmit={run} aria-label="Query">
            <label className="qc-field">
              <span className="qc-field__label">Query type</span>
              <select className="select select--block mono" value={form.type} onChange={(event) => set("type", event.target.value as QueryType)}>
                {GROUPS.map((group) => (
                  <optgroup key={group.label} label={group.label}>
                    {group.types.map((item) => <option key={item.type} value={item.type}>{item.type}</option>)}
                  </optgroup>
                ))}
              </select>
              <span className="qc-field__help">{info?.help}</span>
            </label>

            {info?.source && (
              <label className="qc-field">
                <span className="qc-field__label">Source</span>
                <input className="input mono" value={form.source} onChange={(event) => set("source", event.target.value)} placeholder="main.py" spellCheck={false} />
              </label>
            )}
            {info?.target !== "none" && (
              <label className="qc-field">
                <span className="qc-field__label">{form.type.startsWith("SEARCH") ? "Text" : "Target"}{info?.target === "required" ? "" : " (optional)"}</span>
                <input className="input mono" value={form.target} onChange={(event) => set("target", event.target.value)} data-search="1"
                       placeholder={form.type.startsWith("SEARCH") ? "authenticate" : "AuthService.authenticate or path::Name"} spellCheck={false} />
              </label>
            )}

            <div className="qc-row">
              <label className="qc-field">
                <span className="qc-field__label">Max results</span>
                <input className="input" type="number" min={1} max={1000} value={form.maxResults} placeholder="50" onChange={(event) => set("maxResults", event.target.value)} />
              </label>
              {info?.depth && (
                <label className="qc-field">
                  <span className="qc-field__label">Max depth</span>
                  <input className="input" type="number" min={1} max={50} value={form.maxDepth} placeholder="default" onChange={(event) => set("maxDepth", event.target.value)} />
                </label>
              )}
              {info?.cycles && (
                <label className="qc-field">
                  <span className="qc-field__label">Cycles</span>
                  <select className="select select--block" value={form.cycleKind} onChange={(event) => set("cycleKind", event.target.value as CycleKind)}>
                    {CYCLE_KINDS.map((kind) => <option key={kind} value={kind}>{kind}</option>)}
                  </select>
                </label>
              )}
            </div>

            {(info?.code || searchy) && (
              <div className="qc-checks">
                <label><input type="checkbox" checked={form.caseSensitive} onChange={(event) => set("caseSensitive", event.target.checked)} /> Case sensitive</label>
                {info?.code && <label><input type="checkbox" checked={form.wholeWord} onChange={(event) => set("wholeWord", event.target.checked)} /> Whole word</label>}
                <label><input type="checkbox" checked={form.exact} onChange={(event) => set("exact", event.target.checked)} /> {info?.code ? "Exact phrase" : "Exact only"}</label>
                {info?.code && (
                  <label>Context <input className="input input--num" type="number" min={0} max={10} value={form.contextLines} onChange={(event) => set("contextLines", event.target.value)} /></label>
                )}
              </div>
            )}

            <details className="qc-filters">
              <summary><Icon name="filter" size={12} />Filters</summary>
              <label className="qc-field">
                <span className="qc-field__label">Language</span>
                <input className="input" value={form.language} onChange={(event) => set("language", event.target.value)} placeholder="Python, TypeScript" />
              </label>
              <label className="qc-field">
                <span className="qc-field__label">File</span>
                <input className="input mono" value={form.filePath} onChange={(event) => set("filePath", event.target.value)} placeholder="services/auth.py" />
              </label>
              <label className="qc-field">
                <span className="qc-field__label">Directory</span>
                <input className="input mono" value={form.directory} onChange={(event) => set("directory", event.target.value)} placeholder="backend/app" />
              </label>
              <fieldset className="qc-field">
                <legend className="qc-field__label">Node types</legend>
                <div className="chips">
                  {NODE_TYPES.map((type) => (
                    <button key={type} type="button" className="chip" aria-pressed={form.nodeTypes.includes(type)}
                            onClick={() => set("nodeTypes", toggle(form.nodeTypes, type))}>{type}</button>
                  ))}
                </div>
              </fieldset>
              {info?.relationships && (
                <fieldset className="qc-field">
                  <legend className="qc-field__label">Relationships</legend>
                  <div className="chips">
                    {EDGE_TYPES.map((type) => (
                      <button key={type} type="button" className="chip" aria-pressed={form.relationships.includes(type)}
                              onClick={() => set("relationships", toggle(form.relationships, type))}>{humanize(type)}</button>
                    ))}
                  </div>
                </fieldset>
              )}
            </details>

            <Button type="submit" variant="primary" icon="play" busy={busy}>Run query</Button>
            <div className="qc-preview">
              <div className="qc-preview__head">
                <span className="eyebrow eyebrow--xs">REQUEST</span>
                <IconButton icon="copy" label="Copy query JSON" tip="Copy query JSON" onClick={() => copy(JSON.stringify(query, null, 2))} />
              </div>
              <pre className="mono">{JSON.stringify(query, null, 2)}</pre>
            </div>
          </form>

          <div className="qc-results">
            {busy && !result && <div className="card qc-state"><Spinner size={14} />Running query…</div>}
            {error && (
              <div className="qc-error">
                <ErrorPanel error={error} onRetry={() => void run()} />
                <Candidates error={error} onPick={(target) => void run(undefined, { target })} />
              </div>
            )}
            {!result && !error && !busy && (
              <div className="card">
                <EmptyState icon="terminal" title="Run a query">
                  Choose a query type and a target. Results explain why they matched, every location opens in Source and every node in Architecture.
                </EmptyState>
              </div>
            )}
            {result && <Results result={result} showJson={showJson} onToggleJson={() => setShowJson((value) => !value)} busy={busy} />}
          </div>
        </div>
      </div>
    </div>
  );
}

/** ambiguous_target / target_not_found list candidates in error details: offer them as targets. */
function Candidates({ error, onPick }: { error: FriendlyError; onPick: (target: string) => void }) {
  const candidates = (error.details ?? []).filter((detail) => typeof detail.node_id === "string" || typeof detail.qualified_name === "string");
  if (!candidates.length) return null;
  return (
    <div className="candidates" role="group" aria-label="Candidates">
      {candidates.slice(0, 12).map((detail, index) => {
        const name = String(detail.qualified_name ?? detail.name ?? detail.node_id);
        const where = typeof detail.file_path === "string" ? detail.file_path : "";
        return (
          <button key={index} type="button" className="candidate" onClick={() => onPick(String(detail.node_id ?? name))}>
            <span className="candidate__kind">{String(detail.node_type ?? "")}</span>
            <span className="candidate__name mono">{name}</span>
            {where && <span className="candidate__where mono">{where}{typeof detail.start_line === "number" ? `:${detail.start_line}` : ""}</span>}
          </button>
        );
      })}
    </div>
  );
}

function Results({ result, showJson, onToggleJson, busy }: { result: QueryResponse; showJson: boolean; onToggleJson: () => void; busy: boolean }) {
  const { copy } = useActions();
  const summary = Object.entries(result.summary).filter(([, value]) => typeof value !== "object" || value === null);
  return (
    <div className={`card qc-result ${busy ? "is-busy" : ""}`}>
      <div className="qc-result__head">
        <div className="qc-result__counts">
          <span className="qc-result__total">{formatNumber(result.total)}</span>
          <span className="dim">results</span>
          <span className="qc-result__meta mono">{formatNumber(result.returned)} returned{result.truncated ? " · truncated" : ""}
            {result.limit_reached ? ` · stopped at ${result.limit_reached}` : ""} · {formatDuration(result.execution.duration_ms)}
            {result.execution.cached ? " · cached" : ""}</span>
        </div>
        <div className="btn-row">
          <Button size="sm" variant="ghost" onClick={onToggleJson} aria-pressed={showJson}>{showJson ? "Results" : "JSON"}</Button>
          <IconButton icon="copy" label="Copy response JSON" tip="Copy response JSON" onClick={() => copy(JSON.stringify(result, null, 2))} />
        </div>
      </div>

      {(result.resolved_source || result.resolved_target) && (
        <div className="qc-resolved">
          {result.resolved_source && <Resolved label="Source" input={result.resolved_source.input} name={result.resolved_source.node.qualified_name} how={result.resolved_source.match_type} />}
          {result.resolved_target && <Resolved label="Target" input={result.resolved_target.input} name={result.resolved_target.node.qualified_name} how={result.resolved_target.match_type} />}
        </div>
      )}
      {result.notes.map((note, index) => <Notice key={index}>{note}</Notice>)}
      {summary.length > 0 && (
        <dl className="qc-summary">
          {summary.slice(0, 8).map(([key, value]) => <div key={key}><dt>{humanize(key)}</dt><dd className="mono">{String(value)}</dd></div>)}
        </dl>
      )}

      {showJson ? <pre className="qc-json mono">{JSON.stringify(result, null, 2)}</pre> : (
        result.results.length === 0 ? <p className="dim qc-none">No results.</p> : (
          <ol className="qc-list">
            {result.results.map((item, index) => <ResultItem key={index} item={item} />)}
          </ol>
        )
      )}
    </div>
  );
}

function Resolved({ label, input, name, how }: { label: string; input: string; name: string; how: string }) {
  return (
    <div className="qc-resolved__row">
      <span className="eyebrow eyebrow--xs">{label}</span>
      <code>{input}</code><span aria-hidden="true">→</span><code className="qc-resolved__name">{name}</code>
      <span className="dim">{humanize(how)}</span>
    </div>
  );
}

function Location({ file, start, end }: { file: string | null; start?: number | null; end?: number | null }) {
  const { openFile } = useActions();
  if (!file) return null;
  return (
    <button type="button" className="qc-loc mono" title="Open in Source" onClick={() => openFile(file, null, start ?? null)}>
      <Icon name="code" size={11} />{file}{start ? `:${formatLines(start, end)}` : ""}
    </button>
  );
}

function PathSteps({ steps }: { steps: PathStep[] }) {
  return (
    <span className="qc-path">
      {steps.map((step, index) => (
        <span key={index} className="qc-path__item">
          <code>{step.name}</code>
          {step.relationship && <span className="qc-path__rel">{humanize(step.relationship)} →</span>}
        </span>
      ))}
    </span>
  );
}

function Row({ kind, title, children, nodeId }: { kind: string; title: ReactNode; children?: ReactNode; nodeId?: string | null }) {
  const { model } = useRepoState();
  const { reveal } = useActions();
  const canReveal = !!nodeId && !!model?.byId.has(nodeId);
  return (
    <li className="qc-item">
      <div className="qc-item__head">
        <span className="qc-kind">{kind}</span>
        <span className="qc-item__title">{title}</span>
        {canReveal && <IconButton icon="graph" label="Reveal in Architecture" tip="Reveal in Architecture" onClick={() => reveal(nodeId!)} />}
      </div>
      {children && <div className="qc-item__body">{children}</div>}
    </li>
  );
}

function ResultItem({ item }: { item: QueryResultItem }) {
  switch (item.kind) {
    case "symbol":
      return (
        <Row kind={item.node_type} title={<code>{item.qualified_name}</code>} nodeId={item.node_id}>
          <Location file={item.file_path} start={item.start_line} end={item.end_line} />
          {item.signature && <code className="qc-item__sig">{item.signature}</code>}
          <p className="qc-item__reason">{item.reason}</p>
        </Row>
      );
    case "file":
      return (
        <Row kind="file" title={<code>{item.path}</code>} nodeId={item.node_id}>
          <Location file={item.path} />
          <span className="qc-item__facts">{item.language ?? "—"} · {formatNumber(item.line_count)} lines · {formatNumber(item.symbol_count)} symbols</span>
          <p className="qc-item__reason">{item.reason}</p>
        </Row>
      );
    case "relationship":
      return (
        <Row kind={item.node?.node_type ?? item.resolution} title={<code>{item.name}</code>} nodeId={item.node?.node_id}>
          <span className="qc-item__facts">{humanize(item.relationship)} · {item.direction} · {item.resolution}
            {item.confidence ? ` · ${item.confidence}` : ""}{item.depth ? ` · depth ${item.depth}` : ""}</span>
          {item.node?.file_path
            ? <Location file={item.node.file_path} start={item.node.start_line} end={item.node.end_line} />
            : item.location.file_path && <Location file={item.location.file_path} start={item.location.lines[0] ?? null} />}
          {item.path.length > 2 && <PathSteps steps={item.path} />}
          <p className="qc-item__reason">{item.reason}</p>
        </Row>
      );
    case "path":
      return (
        <Row kind="path" title={<span>{item.found ? `${item.depth} relationships` : "No path"}</span>}>
          <PathSteps steps={item.path} />
          <p className="qc-item__reason">{item.reason}</p>
        </Row>
      );
    case "impact":
      return (
        <Row kind={item.node.node_type} title={<code>{item.node.qualified_name}</code>} nodeId={item.node.node_id}>
          <span className="qc-item__facts">potential impact · depth {item.depth} · via {humanize(item.relationship)}
            {item.through ? ` · through ${item.through.qualified_name}` : ""}</span>
          <Location file={item.node.file_path} start={item.node.start_line} end={item.node.end_line} />
          <p className="qc-item__reason">{item.reason}</p>
        </Row>
      );
    case "cycle":
      return (
        <Row kind="cycle" title={<span>{item.cycle_kind} cycle · {item.size} nodes</span>}>
          <PathSteps steps={item.cycle} />
          <p className="qc-item__reason">{item.reason}</p>
        </Row>
      );
    case "orphan":
      return (
        <Row kind={item.node.node_type} title={<code>{item.node.qualified_name}</code>} nodeId={item.node.node_id}>
          <Location file={item.node.file_path} start={item.node.start_line} end={item.node.end_line} />
          <p className="qc-item__reason">{item.reason}</p>
        </Row>
      );
    case "code":
      return (
        <Row kind="code" title={<Location file={item.file_path} start={item.line} />}>
          {item.changed_since_analysis && <Notice tone="warn">Changed since the analysis.</Notice>}
          <pre className="qc-code mono">
            {item.context_before.map((line) => <span key={`b${line.line}`} className="qc-code__line"><span className="qc-code__n">{line.line}</span>{line.text}</span>)}
            <span className="qc-code__line is-hit"><span className="qc-code__n">{item.line}</span>{item.line_text}</span>
            {item.context_after.map((line) => <span key={`a${line.line}`} className="qc-code__line"><span className="qc-code__n">{line.line}</span>{line.text}</span>)}
          </pre>
        </Row>
      );
  }
}
