// The command palette (Ctrl/⌘ K): screens, actions, repositories, files and symbols of the analyzed
// graph (fuzzy, in the browser), and text matches in the source from the backend's query engine
// (POST /api/query SEARCH_CODE, debounced and cancelled as you type).

import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { Icon, type IconName } from "../components/Icon";
import { KIND, languageColor } from "../components/kinds";
import { fuzzy, segments, type Segment } from "../model/fuzzy";
import { SYMBOL_KINDS } from "../model/repoModel";
import { api } from "../services/api";
import { useActions } from "../state/actions";
import { useRepoState } from "../state/repoState";
import { useRouter } from "../state/router";
import { useSettings } from "../state/settings";
import { useUi } from "../state/ui";
import { useWorkspace } from "../state/workspace";
import type { CodeMatch } from "../types/api";
import { emit } from "../utils/events";
import { NAV, NEEDS_REPOSITORY, TITLES } from "./nav";

interface Item {
  cat: "Navigate" | "Actions" | "Repositories" | "Files" | "Symbols" | "Text matches";
  label: string;
  sub: string;
  icon: IconName;
  color?: string;
  mono?: boolean;
  kbd?: string;
  run: () => void;
}

interface Shown extends Item {
  segs: Segment[];
  score: number;
}

const LIMITS: Record<Item["cat"], number> = { Navigate: 4, Actions: 4, Symbols: 6, Files: 6, Repositories: 4, "Text matches": 6 };
const ORDER: Array<Item["cat"]> = ["Navigate", "Actions", "Symbols", "Files", "Repositories", "Text matches"];

export function Palette() {
  const { paletteOpen, setPaletteOpen, setDialog, toggleSidebar } = useUi();
  if (!paletteOpen) return null;
  return <PaletteDialog close={() => setPaletteOpen(false)} openDialog={setDialog} toggleSidebar={toggleSidebar} />;
}

function PaletteDialog({ close, openDialog, toggleSidebar }: {
  close: () => void; openDialog: ReturnType<typeof useUi>["setDialog"]; toggleSidebar: () => void;
}) {
  const { navigate } = useRouter();
  const repo = useRepoState();
  const { repositories, select } = useWorkspace();
  const { settings, update } = useSettings();
  const actions = useActions();
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const [text, setText] = useState<{ q: string; matches: CodeMatch[]; busy: boolean }>({ q: "", matches: [], busy: false });
  const input = useRef<HTMLInputElement | null>(null);
  const list = useRef<HTMLDivElement | null>(null);
  const model = repo.model;

  useEffect(() => { window.setTimeout(() => input.current?.focus(), 20); }, []);

  const all = useMemo<Item[]>(() => {
    const items: Item[] = [];
    const run = (fn: () => void) => () => { close(); fn(); };
    for (const { items: navItems } of NAV) {
      for (const item of navItems) {
        if (NEEDS_REPOSITORY.has(item.page) && !repo.ready) continue;
        items.push({ cat: "Navigate", label: TITLES[item.page], sub: "", icon: item.icon, kbd: `G ${item.key.toUpperCase()}`, run: run(() => navigate(item.page)) });
      }
    }
    if (repo.ready && repo.repository && !repo.job) items.push({ cat: "Actions", label: "Re-analyze repository", sub: "", icon: "refresh", run: run(() => openDialog({ kind: "reanalyze" })) });
    if (repo.ready) {
      items.push({ cat: "Actions", label: "New investigation", sub: "", icon: "ai", run: run(() => navigate("ai", { params: { new: "1" } })) });
      items.push({ cat: "Actions", label: "Fit architecture graph", sub: "", icon: "fit", run: run(() => { navigate("arch"); window.setTimeout(() => emit("graph-fit"), 120); }) });
    }
    items.push({ cat: "Actions", label: settings.theme === "light" ? "Switch to dark theme" : "Switch to light theme", sub: "", icon: "contrast",
                 run: run(() => update({ theme: settings.theme === "light" ? "obsidian" : "light" })) });
    items.push({ cat: "Actions", label: "Open repository…", sub: "", icon: "folder-plus", run: run(() => openDialog({ kind: "openRepo" })) });
    items.push({ cat: "Actions", label: "Toggle sidebar", sub: "", icon: "sidebar", kbd: "[", run: run(toggleSidebar) });
    items.push({ cat: "Actions", label: "Keyboard shortcuts", sub: "", icon: "keyboard", kbd: "?", run: run(() => openDialog({ kind: "shortcuts" })) });
    for (const repository of repositories) {
      items.push({ cat: "Repositories", label: repository.name, sub: repository.path, icon: "repo",
                   run: run(() => { select(repository.repository_id); navigate("overview"); }) });
    }
    if (model) {
      for (const file of model.files) {
        items.push({ cat: "Files", label: file.name, sub: file.path, icon: "file", mono: true, color: languageColor(file.language),
                     run: run(() => actions.openFile(file.path)) });
      }
      for (const entity of model.entities) {
        if (!SYMBOL_KINDS.has(entity.kind)) continue;
        items.push({ cat: "Symbols", label: entity.qual, sub: `${entity.file ?? ""}${entity.line ? `:${entity.line}` : ""}`, icon: KIND[entity.kind].icon,
                     color: KIND[entity.kind].color, mono: true, run: run(() => actions.openSource(entity.id)) });
      }
    }
    return items;
  }, [actions, close, model, navigate, openDialog, repo.job, repo.ready, repo.repository, repositories, select, settings.theme, toggleSidebar, update]);

  // Text search in the analyzed source (backend query engine), debounced.
  const trimmed = query.trim();
  const repositoryId = repo.ready ? repo.repository?.repository_id ?? null : null;
  useEffect(() => {
    if (!repositoryId || trimmed.length < 3) {
      setText({ q: "", matches: [], busy: false });
      return;
    }
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      setText((current) => ({ ...current, busy: true }));
      api.query(repositoryId, { type: "SEARCH_CODE", target: trimmed, max_results: 8, options: { context_lines: 0 } }, abort.signal)
        .then((response) => setText({ q: trimmed, busy: false,
                                      matches: response.results.filter((item): item is CodeMatch => item.kind === "code") }))
        .catch(() => { if (!abort.signal.aborted) setText({ q: trimmed, matches: [], busy: false }); });
    }, 260);
    return () => {
      window.clearTimeout(timer);
      abort.abort();
    };
  }, [repositoryId, trimmed]);

  const groups = useMemo(() => {
    let result: Array<{ label: string; items: Shown[] }> = [];
    if (!trimmed) {
      result.push({ label: "Navigate", items: all.filter((item) => item.cat === "Navigate").map((item) => ({ ...item, segs: segments(item.label), score: 0 })) });
      result.push({ label: "Actions", items: all.filter((item) => item.cat === "Actions").slice(0, 6).map((item) => ({ ...item, segs: segments(item.label), score: 0 })) });
    } else {
      const scored: Shown[] = [];
      for (const item of all) {
        let match = fuzzy(trimmed, item.label);
        if (!match && (item.cat === "Files" || item.cat === "Symbols")) {
          const alt = fuzzy(trimmed, item.sub);
          if (alt) match = { score: alt.score - 25, idx: [] };
        }
        if (match) scored.push({ ...item, score: match.score, segs: segments(item.label, match.idx) });
      }
      const textItems: Shown[] = text.q === trimmed ? text.matches.map((match) => ({
        cat: "Text matches" as const, label: match.line_text.trim().slice(0, 120), sub: `${match.file_path}:${match.line}`, icon: "search" as const,
        mono: true, color: "var(--t24)", run: () => { close(); actions.openFile(match.file_path, null, match.line); },
        segs: segments(match.line_text.trim().slice(0, 120)), score: 0,
      })) : [];
      for (const cat of ORDER) {
        const items = (cat === "Text matches" ? textItems : scored.filter((item) => item.cat === cat).sort((a, b) => b.score - a.score))
          .slice(0, LIMITS[cat]);
        if (items.length) result.push({ label: cat, items });
      }
    }
    result = result.filter((group) => group.items.length);
    return result;
  }, [actions, all, close, text, trimmed]);

  const flat = groups.flatMap((group) => group.items);
  useEffect(() => setIndex(0), [trimmed]);
  const current = Math.min(index, Math.max(0, flat.length - 1));

  useEffect(() => {
    const element = list.current?.querySelector(`[data-pal-idx="${current}"]`) as HTMLElement | null;
    element?.scrollIntoView({ block: "nearest" });
  }, [current]);

  const onKey = (event: ReactKeyboardEvent) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setIndex(flat.length ? (current + step + flat.length) % flat.length : 0);
    } else if (event.key === "Enter") {
      event.preventDefault();
      flat[current]?.run();
    } else if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  };

  let position = 0;
  return (
    <>
      <div className="pal-scrim" onClick={close} />
      <div className="pal-wrap">
        <div role="dialog" aria-modal="true" aria-label="Command palette" className="pal">
          <div className="pal__head">
            <Icon name="search" size={18} style={{ flex: "none", color: "var(--t5)" }} />
            <input ref={input} value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={onKey}
                   placeholder="Search screens, files, symbols and actions" autoComplete="off" spellCheck={false}
                   aria-label="Command palette search" aria-controls="palette-list" aria-activedescendant={flat.length ? `pal-${current}` : undefined}
                   className="pal__input" />
            {text.busy && <span className="spinner" style={{ width: 12, height: 12 }} aria-label="Searching source" />}
            <span className="kbd">esc</span>
          </div>
          <div ref={list} id="palette-list" role="listbox" className="pal__list">
            {groups.map((group) => (
              <div key={group.label} role="group" aria-label={group.label}>
                <div className="pal__group">{group.label}</div>
                {group.items.map((item) => {
                  const i = position++;
                  const selected = i === current;
                  return (
                    <button key={`${group.label}${i}`} id={`pal-${i}`} type="button" role="option" aria-selected={selected}
                            data-pal-idx={i} className={`pal__item ${selected ? "is-sel" : ""}`}
                            onMouseEnter={() => setIndex(i)} onClick={item.run}>
                      <span className="pal__icon" style={{ color: item.color ?? "var(--t8)" }}><Icon name={item.icon} size={14} /></span>
                      <span className="pal__text">
                        <span className={`pal__label ${item.mono ? "mono" : ""}`}>
                          {item.segs.map((seg, k) => <span key={k} className={seg.hit ? "hit" : undefined}>{seg.text}</span>)}
                        </span>
                        {item.sub && <span className="pal__sub">{item.sub}</span>}
                      </span>
                      {item.kbd && <span className="kbd">{item.kbd}</span>}
                      {selected && <Icon name="arrow-r" size={14} style={{ flex: "none", color: "var(--t5)" }} />}
                    </button>
                  );
                })}
              </div>
            ))}
            {trimmed && flat.length === 0 && !text.busy && (
              <div className="empty empty--palette">
                <span className="empty__icon empty__icon--neutral"><Icon name="search" size={18} /></span>
                <div className="empty__title">No matches for “{trimmed}”</div>
                <div className="empty__body">Try a file path like <span className="mono">services/</span> or a symbol name.
                  {repo.ready ? " Text matches in the source appear for 3 or more characters." : " Open a repository to search its files and symbols."}</div>
              </div>
            )}
          </div>
          <div className="pal__foot">
            <span><span className="kbd">↑↓</span>navigate</span>
            <span><span className="kbd">↵</span>open</span>
            <span className="pal__spacer" />
            <span>{flat.length} results</span>
          </div>
        </div>
      </div>
    </>
  );
}
