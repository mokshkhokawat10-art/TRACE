// Source text from GET /api/source: bounded (400 lines a request), redacted by the backend, and only
// for files the analysis discovered. Files are read page by page; excerpts are cached per repository
// and analysis so switching tabs or selections does not re-read them.

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../services/api";
import type { SourceExcerpt, SourceLine } from "../types/api";
import { describeError, type FriendlyError } from "../utils/errors";

const PAGE = 400;
/** Lines read automatically; longer files offer "Load more". */
const AUTO_LIMIT = 2400;

interface FileState {
  lines: SourceLine[];
  total: number | null;
  language: string | null;
  changed: boolean;
  redactions: number;
  truncated: boolean;
}

const cache = new Map<string, FileState>();
const MAX_CACHED = 40;

function remember(key: string, value: FileState) {
  cache.delete(key);
  cache.set(key, value);
  while (cache.size > MAX_CACHED) cache.delete(cache.keys().next().value!);
}

function merge(state: FileState | undefined, excerpt: SourceExcerpt): FileState {
  const byNumber = new Map((state?.lines ?? []).map((line) => [line.number, line]));
  for (const line of excerpt.lines) byNumber.set(line.number, line);
  return {
    lines: [...byNumber.values()].sort((a, b) => a.number - b.number),
    total: excerpt.total_lines ?? state?.total ?? null,
    language: excerpt.language ?? state?.language ?? null,
    changed: excerpt.changed_since_analysis || !!state?.changed,
    redactions: Math.max(state?.redactions ?? 0, excerpt.redactions),
    truncated: excerpt.truncated,
  };
}

export interface SourceView extends FileState {
  status: "idle" | "loading" | "ready" | "error";
  error: FriendlyError | null;
  /** Lines 1…n are loaded contiguously and more exist. */
  hasMore: boolean;
  loadMore: () => void;
  retry: () => void;
}

const EMPTY: FileState = { lines: [], total: null, language: null, changed: false, redactions: 0, truncated: false };

/** The lines 1…n present without a gap (a cached preview range elsewhere in the file does not count). */
function prefix(state: FileState): SourceLine[] {
  let end = 0;
  while (end < state.lines.length && state.lines[end]!.number === end + 1) end += 1;
  return end === state.lines.length ? state.lines : state.lines.slice(0, end);
}

/** A whole file (first AUTO_LIMIT lines, then on request). `scope` separates analyses in the cache. */
export function useSourceFile(repositoryId: string | null, path: string | null, scope: string, until = 0): SourceView {
  const key = repositoryId && path ? `${repositoryId}|${scope}|${path}` : null;
  const [state, setState] = useState<FileState>(() => (key && cache.get(key)) || EMPTY);
  const [status, setStatus] = useState<SourceView["status"]>("idle");
  const [error, setError] = useState<FriendlyError | null>(null);
  const [limit, setLimit] = useState(AUTO_LIMIT);
  const [nonce, setNonce] = useState(0);
  const current = useRef(key);
  current.current = key;

  useEffect(() => {
    setLimit(AUTO_LIMIT);
    setState((key && cache.get(key)) || EMPTY);
    setError(null);
  }, [key]);

  useEffect(() => {
    if (!key || !repositoryId || !path) { setStatus("idle"); return; }
    const abort = new AbortController();
    let cancelled = false;
    (async () => {
      let known = cache.get(key);
      const loadedUntil = () => (known ? prefix(known).length : 0);
      const target = Math.max(limit, until);
      const needMore = () => !known || (loadedUntil() < target && (known.total === null || loadedUntil() < known.total));
      if (!needMore()) { setState(known!); setStatus("ready"); return; }
      setStatus("loading");
      try {
        while (needMore()) {
          const start = loadedUntil() + 1;
          const excerpt = await api.source(repositoryId, path, start, start + PAGE - 1, abort.signal);
          known = merge(known, excerpt);
          remember(key, known);
          if (cancelled || current.current !== key) return;
          setState(known);
          if (!excerpt.lines.length) break;
        }
        if (!cancelled) setStatus("ready");
      } catch (reason) {
        if (cancelled || abort.signal.aborted) return;
        setError(describeError(reason));
        setStatus("error");
      }
    })();
    return () => {
      cancelled = true;
      abort.abort();
    };
  }, [key, repositoryId, path, limit, until, nonce]);

  const lines = prefix(state);
  const last = lines.length;
  const hasMore = state.total !== null && last < state.total && status !== "loading";
  const loadMore = useCallback(() => setLimit((value) => value + AUTO_LIMIT), []);
  const retry = useCallback(() => { setError(null); setNonce((value) => value + 1); }, []);
  return { ...state, lines, status, error, hasMore, loadMore, retry };
}

/** A line range (evidence previews, symbol previews). At most 400 lines. */
export function useSourceRange(repositoryId: string | null, path: string | null, start: number | null, end: number | null,
                               scope: string): { lines: SourceLine[]; status: SourceView["status"]; error: FriendlyError | null; total: number | null; changed: boolean } {
  const first = Math.max(1, start ?? 1);
  const last = Math.max(first, Math.min(end ?? first + 20, first + PAGE - 1));
  const key = repositoryId && path ? `${repositoryId}|${scope}|${path}` : null;
  const cached = key ? cache.get(key) : undefined;
  const covered = (state: FileState | undefined) => !!state && state.lines.some((line) => line.number === first)
    && (state.lines.some((line) => line.number === last) || (state.total !== null && last > state.total));
  const pick = (state: FileState | undefined) => (state ? state.lines.filter((line) => line.number >= first && line.number <= last) : []);
  const [lines, setLines] = useState<SourceLine[]>(() => (covered(cached) ? pick(cached) : []));
  const [meta, setMeta] = useState({ total: cached?.total ?? null, changed: cached?.changed ?? false });
  const [status, setStatus] = useState<SourceView["status"]>(covered(cached) ? "ready" : "idle");
  const [error, setError] = useState<FriendlyError | null>(null);

  useEffect(() => {
    if (!key || !repositoryId || !path) { setStatus("idle"); setLines([]); return; }
    const known = cache.get(key);
    if (covered(known)) {
      setLines(pick(known));
      setMeta({ total: known!.total, changed: known!.changed });
      setStatus("ready");
      return;
    }
    const abort = new AbortController();
    setStatus("loading");
    setError(null);
    api.source(repositoryId, path, first, last, abort.signal).then((excerpt) => {
      const next = merge(cache.get(key), excerpt);
      remember(key, next);
      setLines(excerpt.lines);
      setMeta({ total: next.total, changed: next.changed });
      setStatus("ready");
    }).catch((reason) => {
      if (abort.signal.aborted) return;
      setError(describeError(reason));
      setStatus("error");
    });
    return () => abort.abort();
    // covered/pick read the cache; they are not dependencies.
  }, [key, repositoryId, path, first, last]);

  return { lines, status, error, total: meta.total, changed: meta.changed };
}
