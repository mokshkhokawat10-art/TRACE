// Source lines in the design's code style: line numbers, the selected symbol's range marked, find
// matches highlighted, and names that resolve to a symbol of the analysis underlined (click to jump).
// The text is rendered as text nodes: source code is never interpreted as HTML.

import { memo, useMemo } from "react";
import { resolveName, type RepoModel } from "../model/repoModel";
import type { SourceLine } from "../types/api";
import { highlight, languageFor, type TokenKind } from "../utils/highlight";

const COLORS: Record<TokenKind, string> = {
  kw: "var(--t186)", str: "var(--t188)", com: "var(--t190)", num: "var(--t189)", fn: "var(--t187)", type: "var(--t61)",
  dec: "var(--t189)", lit: "var(--t189)", key: "var(--t176)",
};
const SELF = new Set(["self", "cls", "this"]);
const LINKABLE: ReadonlySet<TokenKind | null> = new Set<TokenKind | null>([null, "fn", "type"]);

interface Piece {
  text: string;
  color: string;
  italic: boolean;
  link: string | null;
  match: boolean;
}

function splitPlain(text: string): Array<{ text: string; ident: boolean }> {
  const out: Array<{ text: string; ident: boolean }> = [];
  const re = /[A-Za-z_$][\w$]*|[^A-Za-z_$]+/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) out.push({ text: m[0], ident: /^[A-Za-z_$]/.test(m[0]) });
  return out;
}

/** Highlight every case-insensitive occurrence of `query` in the line, across token boundaries. */
function markMatches(pieces: Piece[], query: string): { pieces: Piece[]; count: number } {
  if (query.length < 2) return { pieces, count: 0 };
  const q = query.toLowerCase();
  const line = pieces.map((piece) => piece.text).join("").toLowerCase();
  const ranges: Array<[number, number]> = [];
  for (let index = line.indexOf(q); index >= 0; index = line.indexOf(q, index + q.length)) ranges.push([index, index + q.length]);
  if (!ranges.length) return { pieces, count: 0 };
  const out: Piece[] = [];
  let offset = 0;
  for (const piece of pieces) {
    const start = offset;
    const end = offset + piece.text.length;
    offset = end;
    let cursor = start;
    for (const [from, to] of ranges) {
      if (to <= cursor || from >= end) continue;
      const hitStart = Math.max(from, cursor);
      const hitEnd = Math.min(to, end);
      if (hitStart > cursor) out.push({ ...piece, text: piece.text.slice(cursor - start, hitStart - start) });
      out.push({ ...piece, text: piece.text.slice(hitStart - start, hitEnd - start), match: true, link: null });
      cursor = hitEnd;
    }
    if (cursor < end) out.push({ ...piece, text: piece.text.slice(cursor - start) });
  }
  return { pieces: out, count: ranges.length };
}

export interface CodeLineView {
  number: number;
  pieces: Piece[];
}

/** Tokenize lines once per text; links and find matches are layered on top. */
export function useCodeLines(lines: readonly SourceLine[], language: string | null, path: string | null,
                             model: RepoModel | null, selfId: string | null, find: string) {
  const tokens = useMemo(() => highlight(lines.map((line) => line.text), languageFor(language, path)), [lines, language, path]);
  return useMemo(() => {
    let matches = 0;
    const out: CodeLineView[] = lines.map((line, index) => {
      const pieces: Piece[] = [];
      for (const token of tokens[index] ?? []) {
        if (token.kind && !LINKABLE.has(token.kind)) {
          pieces.push({ text: token.text, color: COLORS[token.kind], italic: token.kind === "com", link: null, match: false });
          continue;
        }
        for (const part of splitPlain(token.text)) {
          if (!part.ident) {
            pieces.push({ text: part.text, color: token.kind ? COLORS[token.kind] : "var(--t192)", italic: false, link: null, match: false });
            continue;
          }
          const self = SELF.has(part.text);
          const target = model && !self ? resolveName(model, part.text, path) : null;
          const color = self ? "var(--t191)" : token.kind ? COLORS[token.kind] : /^[A-Z]/.test(part.text) ? "var(--t61)" : "var(--t146)";
          pieces.push({ text: part.text, color, italic: self, link: target && target !== selfId ? target : null, match: false });
        }
      }
      const marked = markMatches(pieces, find);
      matches += marked.count;
      return { number: line.number, pieces: marked.pieces };
    });
    return { lines: out, matches };
  }, [lines, tokens, model, path, selfId, find]);
}

interface CodeViewProps {
  lines: CodeLineView[];
  range?: [number, number] | null;
  defLine?: number | null;
  compact?: boolean;
  onJump?: (id: string) => void;
  describeLink?: (id: string) => string;
  flashLine?: number | null;
}

export const CodeView = memo(function CodeView({ lines, range = null, defLine = null, compact = false, onJump, describeLink, flashLine = null }: CodeViewProps) {
  return (
    <div className={`code ${compact ? "code--compact" : ""}`}>
      {lines.map((line) => {
        const inRange = !!range && line.number >= range[0] && line.number <= range[1];
        const isDef = defLine === line.number;
        return (
          <div key={line.number} data-line={line.number}
               className={`code__line ${inRange ? "is-range" : ""} ${isDef ? "is-def" : ""} ${flashLine === line.number ? "is-flash" : ""}`}>
            <span className="code__n">{line.number}</span>
            <span className="code__text">
              {line.pieces.length === 0 ? " " : line.pieces.map((piece, index) => (
                piece.link && onJump ? (
                  <span key={index} role="link" tabIndex={-1} className="code__link" style={{ color: piece.color }}
                        data-tip={describeLink ? describeLink(piece.link) : undefined}
                        onClick={() => onJump(piece.link!)}>{piece.text}</span>
                ) : (
                  <span key={index} className={piece.match ? "code__match" : undefined}
                        style={piece.match ? undefined : { color: piece.color, fontStyle: piece.italic ? "italic" : undefined }}>{piece.text}</span>
                )
              ))}
            </span>
          </div>
        );
      })}
    </div>
  );
});
