// Source: the analyzed files as a tree, open files as tabs, the file's text from GET /api/source
// (redacted, bounded, only files of the analysis), its outline and the selected symbol's inspector.
// Names that resolve to a symbol of the analysis are links. URL: #/source?file=…&sym=…&line=…

import { useEffect, useMemo, useRef, useState } from "react";
import { CodeView, useCodeLines } from "../components/CodeView";
import { Button, EmptyState, IconButton, Notice, SearchField, Spinner } from "../components/controls";
import { Icon } from "../components/Icon";
import { EntityHeader, RelationGroups, Signature } from "../components/Inspector";
import { FILE_STATUS, KIND, fileStatus, languageColor } from "../components/kinds";
import type { FileEntry, RepoModel } from "../model/repoModel";
import { useActions } from "../state/actions";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useSourceFile } from "../state/source";
import { isTyping, useUi } from "../state/ui";
import { formatBytes, formatNumber } from "../utils/format";
import { MOD } from "../shell/nav";

const LINE_HEIGHT = 20;
const tabMemory = new Map<string, string[]>();
const dirMemory = new Map<string, Record<string, boolean>>();

export function SourcePage() {
  const { model, repository } = useRepoState();
  return model && repository ? <Source model={model} scope={repository.analysis?.analysis_id ?? repository.analyzed_at ?? ""} /> : null;
}

interface TreeRow {
  key: string;
  name: string;
  path: string;
  depth: number;
  dir: boolean;
  open: boolean;
  file: FileEntry | null;
}

function defaultFile(model: RepoModel): string | null {
  const modules = model.entities.filter((entity) => entity.kind === "module" && !entity.isTest);
  const best = modules.sort((a, b) => (model.symbolsByFile.get(b.qual)?.length ?? 0) - (model.symbolsByFile.get(a.qual)?.length ?? 0))[0];
  return best?.file ?? model.files[0]?.path ?? null;
}

function Source({ model, scope }: { model: RepoModel; scope: string }) {
  const { route, navigate } = useRouter();
  const { layout, leftOpen, setLeftOpen, rightOpen, setRightOpen } = useUi();
  const actions = useActions();
  const repositoryId = model.repositoryId;
  const fileParam = route.params.get("file");
  const file = fileParam && model.fileByPath.has(fileParam) ? fileParam : null;
  const symParam = route.params.get("sym");
  const sym = symParam && model.byId.get(symParam)?.file === file ? symParam : null;
  const lineParam = Number(route.params.get("line") ?? "") || null;
  const symbol = sym ? model.byId.get(sym)! : null;
  const entry = file ? model.fileByPath.get(file)! : null;

  // Open a sensible file when none is given (the module with the most symbols).
  useEffect(() => {
    if (!file) {
      const fallback = (fileParam && !model.fileByPath.has(fileParam)) ? null : defaultFile(model);
      if (fallback) navigate("source", { params: { file: fallback }, replace: true });
    }
  }, [file, fileParam, model, navigate]);

  const [tabs, setTabs] = useState<string[]>(() => tabMemory.get(repositoryId) ?? []);
  useEffect(() => {
    if (!file) return;
    setTabs((current) => (current.includes(file) ? current : [...current, file].slice(-6)));
  }, [file]);
  useEffect(() => { tabMemory.set(repositoryId, tabs); }, [repositoryId, tabs]);

  const [dirs, setDirs] = useState<Record<string, boolean>>(() => dirMemory.get(repositoryId) ?? {});
  useEffect(() => {
    if (!file) return;
    const parts = file.split("/");
    setDirs((current) => {
      const next = { ...current };
      for (let i = 1; i < parts.length; i += 1) next[parts.slice(0, i).join("/")] = true;
      return next;
    });
  }, [file]);
  useEffect(() => { dirMemory.set(repositoryId, dirs); }, [repositoryId, dirs]);

  const [treeQuery, setTreeQuery] = useState("");
  const rows = useMemo(() => buildTree(model.files, dirs, treeQuery.trim().toLowerCase()), [model.files, dirs, treeQuery]);

  const target = symbol?.line ?? lineParam ?? 0;
  const source = useSourceFile(repositoryId, file, scope, target ? target + 40 : 0);
  const [findOpen, setFindOpen] = useState(false);
  const [find, setFind] = useState("");
  const findInput = useRef<HTMLInputElement | null>(null);
  const code = useCodeLines(source.lines, source.language ?? entry?.language ?? null, file, model, sym, findOpen ? find : "");
  const scroller = useRef<HTMLDivElement | null>(null);
  const [flash, setFlash] = useState<number | null>(null);

  // Scroll to the selected symbol or line once its lines are loaded.
  const scrolled = useRef<string>("");
  useEffect(() => {
    const goal = target || 1;
    const key = `${file}|${sym}|${lineParam}`;
    if (scrolled.current === key || !source.lines.length) return;
    if (goal > source.lines.length && source.status === "loading") return;
    scrolled.current = key;
    const element = scroller.current;
    if (element) element.scrollTop = Math.max(0, (goal - 7) * LINE_HEIGHT);
    if (lineParam && !sym) {
      setFlash(lineParam);
      window.setTimeout(() => setFlash(null), 1800);
    }
  }, [file, sym, lineParam, target, source.lines.length, source.status]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && (event.key === "f" || event.key === "F")) {
        event.preventDefault();
        setFindOpen(true);
        window.setTimeout(() => { findInput.current?.focus(); findInput.current?.select(); }, 30);
      } else if (event.key === "Escape" && findOpen && !event.defaultPrevented) {
        setFindOpen(false);
        setFind("");
      } else if (!isTyping(event) && event.key === "Escape" && sym && !event.defaultPrevented) {
        navigate("source", { params: { file }, replace: true });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [file, findOpen, navigate, sym]);

  const openFile = (path: string, symbolId?: string | null) => navigate("source", { params: { file: path, sym: symbolId ?? null } });
  const selectSymbol = (id: string) => {
    const entity = model.byId.get(id);
    if (!entity?.file) return;
    if (entity.file === file) {
      navigate("source", { params: { file, sym: id }, replace: true });
      scrolled.current = "";
    } else openFile(entity.file, id);
    setRightOpen(true);
  };
  const closeTab = (path: string) => {
    const remaining = tabs.filter((tab) => tab !== path);
    setTabs(remaining);
    if (path === file) {
      const next = remaining[remaining.length - 1] ?? defaultFile(model);
      if (next) navigate("source", { params: { file: next }, replace: true });
    }
  };

  const outline = (file ? model.symbolsByFile.get(file) ?? [] : []);
  const status = entry ? FILE_STATUS[fileStatus(entry)] : FILE_STATUS.indexed;
  const leftOverlay = !layout.leftDock;
  const rightOverlay = !layout.dock;
  const withheld = source.error?.code === "source_withheld";

  return (
    <div className="screen" data-screen-label="Source">
      <aside aria-label="Files" className={`panel-left ${leftOverlay ? "is-overlay" : ""} ${leftOverlay && leftOpen ? "is-open" : ""} panel-left--tree`}>
        <div className="tree-head">
          <div className="tree-head__row"><span className="panel-label" style={{ padding: 0 }}>EXPLORER</span><span className="mono dim" style={{ fontSize: 10.5 }}>{formatNumber(model.files.length)} files</span></div>
          <SearchField value={treeQuery} onChange={setTreeQuery} placeholder="Filter files" aria-label="Filter files" data-search="1" mono size="sm" />
        </div>
        <div role="tree" aria-label="Repository files" className="tree">
          {rows.map((row) => (
            <button key={row.key} type="button" role="treeitem" aria-expanded={row.dir ? row.open : undefined} aria-selected={row.path === file || undefined}
                    className={`tree__row ${row.path === file ? "is-active" : ""}`} style={{ paddingLeft: 8 + row.depth * 14 }}
                    onClick={() => (row.dir ? setDirs((current) => ({ ...current, [row.path]: !row.open })) : openFile(row.path))}
                    onContextMenu={(event) => { if (!row.dir) { event.preventDefault(); actions.fileMenu(row.path, event.clientX, event.clientY); } }}>
              <Icon name={row.open ? "chev-d" : "chev-r"} size={11} style={{ flex: "none", opacity: row.dir ? 1 : 0, color: "var(--t7)" }} />
              <Icon name={row.dir ? (row.open ? "folder-open" : "folder") : "file"} size={14}
                    style={{ flex: "none", color: row.dir ? "var(--t7)" : languageColor(row.file?.language) }} />
              <span className="tree__name">{row.name}</span>
              {row.file && !row.file.isSource && <span className="tree__dot" data-tip="Indexed only: not a source file" />}
            </button>
          ))}
          {rows.length === 0 && <div className="tree__empty">No files match. <button type="button" className="link-btn" onClick={() => setTreeQuery("")}>Clear</button></div>}
        </div>
      </aside>

      <section className="code-area">
        <div role="tablist" aria-label="Open files" className="tabs">
          {leftOverlay && <button type="button" className="tabs__side" aria-label="Show files" onClick={() => setLeftOpen(!leftOpen)}><Icon name="sidebar" size={16} /></button>}
          {tabs.map((tab) => {
            const tabEntry = model.fileByPath.get(tab);
            const active = tab === file;
            return (
              <div key={tab} role="tab" aria-selected={active} tabIndex={0} className={`tab ${active ? "is-active" : ""}`}
                   onClick={() => openFile(tab)} onKeyDown={(event) => { if (event.key === "Enter") openFile(tab); }}
                   onContextMenu={(event) => { event.preventDefault(); actions.fileMenu(tab, event.clientX, event.clientY); }} title={tab}>
                <span className="tab__bar" />
                <Icon name="file" size={13} style={{ color: languageColor(tabEntry?.language) }} />
                {tab.split("/").pop()}
                <button type="button" className="tab__close" aria-label={`Close ${tab}`} onClick={(event) => { event.stopPropagation(); closeTab(tab); }}><Icon name="x" size={11} /></button>
              </div>
            );
          })}
          <div style={{ flex: 1 }} />
          {rightOverlay && <button type="button" className="tabs__side tabs__side--right" aria-label="Show inspector" onClick={() => setRightOpen(!rightOpen)}><Icon name="panel-r" size={16} /></button>}
        </div>
        <div className="pathbar">
          <span className="pathbar__path">{file ?? "—"}</span>
          {entry && <span className="pathbar__status"><span className="dot" style={{ background: status.color }} />{status.label}</span>}
          {entry && !layout.sm && (
            <span className="pathbar__meta">{entry.lines !== null ? `${formatNumber(entry.lines)} lines` : ""} · {formatBytes(entry.size)} · {entry.language}</span>
          )}
          <IconButton icon="search" label="Find in file" tip={`Find in file · ${MOD} F`} onClick={() => { setFindOpen(true); window.setTimeout(() => findInput.current?.focus(), 30); }} />
        </div>
        {findOpen && (
          <div className="findbar">
            <Icon name="search" size={13} style={{ color: "var(--t24)" }} />
            <input ref={findInput} value={find} onChange={(event) => setFind(event.target.value)} placeholder="Find in file" aria-label="Find in file"
                   onKeyDown={(event) => { if (event.key === "Escape") { setFindOpen(false); setFind(""); } }} />
            <span className="findbar__n">{find.trim().length > 1 ? `${code.matches} ${code.matches === 1 ? "match" : "matches"}` : ""}
              {source.hasMore && find.trim().length > 1 ? " in loaded lines" : ""}</span>
            <div style={{ flex: 1 }} />
            <IconButton icon="x" label="Close find" size={24} iconSize={12} onClick={() => { setFindOpen(false); setFind(""); }} />
          </div>
        )}
        {source.changed && <div className="strip strip--warn"><Icon name="alert" size={13} />This file changed after the analysis: lines and symbols may not match. Re-analyze to refresh.</div>}
        {source.redactions > 0 && <div className="strip strip--info"><Icon name="lock" size={13} />{source.redactions} {source.redactions === 1 ? "value looks like a secret and is" : "values look like secrets and are"} redacted by the backend.</div>}

        {source.lines.length > 0 && (
          <div ref={scroller} role="region" aria-label="Source code" className="code-scroll" tabIndex={0}>
            <CodeView lines={code.lines} range={symbol?.line ? [symbol.line, symbol.end ?? symbol.line] : null} defLine={symbol?.line ?? null}
                      flashLine={flash} onJump={selectSymbol} describeLink={(id) => `Go to ${model.byId.get(id)?.qual ?? id}`} />
            {source.hasMore && (
              <div className="code-more">
                Showing lines 1–{formatNumber(source.lines.length)} of {formatNumber(source.total)}.
                <Button size="sm" onClick={source.loadMore}>Load more</Button>
              </div>
            )}
            {source.status === "loading" && <div className="code-more"><Spinner size={12} />Reading lines…</div>}
          </div>
        )}
        {source.lines.length === 0 && (
          <div className="code-empty">
            {source.status === "loading" || (source.status === "idle" && file) ? (
              <div className="loading"><Spinner size={16} />Reading {file?.split("/").pop()}…</div>
            ) : source.error ? (
              withheld ? (
                <EmptyState icon="lock" title="Source withheld">{source.error.reason} TRACE never shows files that usually hold credentials.</EmptyState>
              ) : (
                <EmptyState icon={source.error.code === "file_not_found" ? "file" : "error"} title={source.error.title}
                            action={source.error.retryable ? <Button icon="refresh" onClick={source.retry}>Retry</Button> : undefined}>
                  {source.error.reason}{source.error.hint ? ` ${source.error.hint}` : ""}
                </EmptyState>
              )
            ) : file ? (
              <EmptyState icon="file" title="Empty file">{file.split("/").pop()} has no lines.</EmptyState>
            ) : (
              <EmptyState icon="code" title="No file open">Choose a file in the explorer.</EmptyState>
            )}
          </div>
        )}
      </section>

      <aside aria-label="Symbol inspector" className={`panel-right ${rightOverlay ? "is-overlay" : ""} ${rightOverlay && rightOpen ? "is-open" : ""}`}>
        <div className="panel-bar panel-bar--plain">
          <span className="panel-label" style={{ padding: 0 }}>OUTLINE</span>
          {rightOverlay && <IconButton icon="x" label="Close inspector" onClick={() => setRightOpen(false)} />}
        </div>
        <div className="outline">
          {outline.map((item) => (
            <button key={item.id} type="button" className={`outline__row ${item.id === sym ? "is-active" : ""}`}
                    style={{ paddingLeft: item.kind === "method" || item.parent ? 26 : 10 }} onClick={() => selectSymbol(item.id)}
                    onContextMenu={(event) => { event.preventDefault(); actions.entityMenu(item, event.clientX, event.clientY); }}>
              <Icon name={KIND[item.kind].icon} size={12} style={{ flex: "none", color: KIND[item.kind].color }} />
              <span className="outline__label">{item.label}</span>
              <span className="outline__line">{item.line ? `:${item.line}` : ""}</span>
            </button>
          ))}
          {outline.length === 0 && <div className="outline__empty">{entry?.isSource ? "TRACE extracted no symbols from this file." : "Not a source file: TRACE indexes it without extracting symbols."}</div>}
        </div>
        {!symbol && <div className="ins-hint">Select a symbol in the outline or click an underlined name in the code to inspect it.</div>}
        {symbol && (
          <div className="ins-body" key={symbol.id}>
            <EntityHeader entity={symbol} size="sm" />
            <Signature entity={symbol} />
            <div className="btn-row">
              <Button size="sm" icon="target" className="btn--grow" onClick={() => actions.reveal(symbol.id)}>Graph</Button>
              <Button size="sm" icon="deps" className="btn--grow" onClick={() => actions.showDeps(symbol.id)}>Impact</Button>
              <Button variant="ai" size="sm" icon="ai" className="btn--grow" onClick={() => actions.ask(symbol.id)}>Ask</Button>
            </div>
            <RelationGroups model={model} entity={symbol} direction="in" onPick={selectSymbol} />
            <RelationGroups model={model} entity={symbol} direction="out" onPick={selectSymbol} />
          </div>
        )}
        {source.changed === false && source.status === "ready" && entry && !entry.isSource && (
          <Notice className="ins-notice">This file is indexed for search and source viewing, but it is not parsed for symbols.</Notice>
        )}
      </aside>
    </div>
  );
}

function buildTree(files: readonly FileEntry[], dirs: Record<string, boolean>, query: string): TreeRow[] {
  interface Dir { name: string; path: string; dirs: Map<string, Dir>; files: FileEntry[] }
  const root: Dir = { name: "", path: "", dirs: new Map(), files: [] };
  for (const file of files) {
    if (query && !file.path.toLowerCase().includes(query)) continue;
    const parts = file.path.split("/");
    let node = root;
    for (let i = 0; i < parts.length - 1; i += 1) {
      const path = parts.slice(0, i + 1).join("/");
      let next = node.dirs.get(parts[i]!);
      if (!next) { next = { name: parts[i]!, path, dirs: new Map(), files: [] }; node.dirs.set(parts[i]!, next); }
      node = next;
    }
    node.files.push(file);
  }
  const rows: TreeRow[] = [];
  const walk = (node: Dir, depth: number) => {
    for (const dir of [...node.dirs.values()].sort((a, b) => a.name.localeCompare(b.name))) {
      const open = query ? true : !!dirs[dir.path];
      rows.push({ key: `d:${dir.path}`, name: dir.name, path: dir.path, depth, dir: true, open, file: null });
      if (open) walk(dir, depth + 1);
    }
    for (const file of [...node.files].sort((a, b) => a.name.localeCompare(b.name))) {
      rows.push({ key: file.path, name: file.name, path: file.path, depth, dir: false, open: false, file });
    }
  };
  walk(root, 0);
  return rows;
}
