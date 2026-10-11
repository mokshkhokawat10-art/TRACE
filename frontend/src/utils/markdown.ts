// A small Markdown parser for TRACE answers. It produces a syntax tree that components render as
// React elements, so there is no HTML string anywhere: raw HTML in an answer stays visible text,
// links are only clickable for http, https and mailto, and images are never loaded (a prompt
// injection could otherwise make the browser fetch a URL). Citations such as [E3] become their own
// nodes, so the UI can link them to the evidence TRACE returned (and only to that evidence).
//
// Supported: paragraphs, headings, fenced code, inline code, bold, italic, links, block quotes,
// ordered and unordered (nested) lists, GitHub-style tables and horizontal rules.

export type Inline =
  | { type: "text"; text: string }
  | { type: "code"; text: string }
  | { type: "strong"; children: Inline[] }
  | { type: "em"; children: Inline[] }
  | { type: "link"; href: string | null; children: Inline[] }
  | { type: "image"; alt: string; src: string }
  | { type: "citation"; id: string }
  | { type: "break" };

export type Align = "left" | "center" | "right" | null;

export type Block =
  | { type: "paragraph"; children: Inline[] }
  | { type: "heading"; level: number; children: Inline[] }
  | { type: "code"; lang: string | null; text: string }
  | { type: "list"; ordered: boolean; start: number; items: Block[][] }
  | { type: "blockquote"; children: Block[] }
  | { type: "table"; align: Align[]; header: Inline[][]; rows: Inline[][][] }
  | { type: "hr" };

const MAX_DEPTH = 8;

const FENCE = /^ {0,3}(`{3,}|~{3,})\s*([^`\s]*)[^`]*$/;
const HEADING = /^ {0,3}(#{1,6})(?:\s+(.*?))?\s*#*\s*$/;
const HR = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/;
const QUOTE = /^ {0,3}>\s?(.*)$/;
const LIST_ITEM = /^( {0,12})([-*+]|\d{1,9}[.)])(\s+)(.*)$/;
const TABLE_SEPARATOR = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

function isBlank(line: string): boolean {
  return line.trim() === "";
}

function indentOf(line: string): number {
  const match = /^ */.exec(line.replace(/\t/g, "    "));
  return match ? match[0].length : 0;
}

function isTableStart(lines: string[], index: number): boolean {
  const line = lines[index];
  const next = lines[index + 1];
  return line !== undefined && next !== undefined && line.includes("|") && TABLE_SEPARATOR.test(next) && next.includes("-");
}

function startsBlock(lines: string[], index: number): boolean {
  const line = lines[index] ?? "";
  return FENCE.test(line) || HEADING.test(line) || HR.test(line) || QUOTE.test(line) || LIST_ITEM.test(line)
    || isTableStart(lines, index);
}

export function parseMarkdown(source: string): Block[] {
  const lines = source.replace(/\r\n?/g, "\n").replace(/\t/g, "    ").split("\n");
  return parseBlocks(lines, 0);
}

function parseBlocks(lines: string[], depth: number): Block[] {
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    if (isBlank(line)) {
      i += 1;
      continue;
    }

    const fence = FENCE.exec(line);
    if (fence) {
      const marker = fence[1] ?? "```";
      const closing = new RegExp(`^ {0,3}${marker[0] === "`" ? "`" : "~"}{${marker.length},}\\s*$`);
      const body: string[] = [];
      i += 1;
      while (i < lines.length && !closing.test(lines[i] ?? "")) {
        body.push(lines[i] ?? "");
        i += 1;
      }
      i += 1; // the closing fence (or the end)
      blocks.push({ type: "code", lang: fence[2] ? fence[2].toLowerCase() : null, text: body.join("\n") });
      continue;
    }

    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({ type: "heading", level: heading[1]?.length ?? 1, children: parseInline(heading[2] ?? "", depth) });
      i += 1;
      continue;
    }

    if (HR.test(line)) {
      blocks.push({ type: "hr" });
      i += 1;
      continue;
    }

    if (QUOTE.test(line)) {
      const body: string[] = [];
      while (i < lines.length && QUOTE.test(lines[i] ?? "")) {
        body.push(QUOTE.exec(lines[i] ?? "")?.[1] ?? "");
        i += 1;
      }
      blocks.push({ type: "blockquote", children: depth < MAX_DEPTH ? parseBlocks(body, depth + 1) : [] });
      continue;
    }

    if (LIST_ITEM.test(line)) {
      const [list, next] = parseList(lines, i, depth);
      blocks.push(list);
      i = next;
      continue;
    }

    if (isTableStart(lines, i)) {
      const [table, next] = parseTable(lines, i, depth);
      blocks.push(table);
      i = next;
      continue;
    }

    const body: string[] = [line];
    i += 1;
    while (i < lines.length && !isBlank(lines[i] ?? "") && !startsBlock(lines, i)) {
      body.push(lines[i] ?? "");
      i += 1;
    }
    blocks.push({ type: "paragraph", children: parseInline(joinParagraph(body), depth) });
  }
  return blocks;
}

/** Paragraph lines: a trailing double space or backslash is a hard break, other line ends a space. */
function joinParagraph(lines: string[]): string {
  return lines
    .map((line, index) => {
      const last = index === lines.length - 1;
      const trimmed = line.trim();
      if (last) return trimmed;
      if (/ {2,}$/.test(line) || /\\$/.test(trimmed)) return `${trimmed.replace(/\\$/, "")}\u0000`;
      return `${trimmed} `;
    })
    .join("");
}

function parseList(lines: string[], start: number, depth: number): [Block, number] {
  const first = LIST_ITEM.exec(lines[start] ?? "");
  const baseIndent = first?.[1]?.length ?? 0;
  const ordered = /\d/.test(first?.[2] ?? "");
  const startNumber = ordered ? Number.parseInt(first?.[2] ?? "1", 10) : 1;
  const items: Block[][] = [];
  let i = start;

  while (i < lines.length) {
    const match = LIST_ITEM.exec(lines[i] ?? "");
    if (!match || (match[1]?.length ?? 0) !== baseIndent || /\d/.test(match[2] ?? "") !== ordered) break;
    const contentOffset = baseIndent + (match[2]?.length ?? 1) + (match[3]?.length ?? 1);
    const body: string[] = [match[4] ?? ""];
    i += 1;
    while (i < lines.length) {
      const line = lines[i] ?? "";
      if (isBlank(line)) {
        let next = i + 1;
        while (next < lines.length && isBlank(lines[next] ?? "")) next += 1;
        if (next < lines.length && indentOf(lines[next] ?? "") > baseIndent) {
          for (; i < next; i += 1) body.push("");
          continue;
        }
        break;
      }
      const indent = indentOf(line);
      if (indent > baseIndent) {
        body.push(line.slice(Math.min(indent, contentOffset)));
        i += 1;
        continue;
      }
      if (LIST_ITEM.test(line) || startsBlock(lines, i)) break;
      body.push(line.trim()); // lazy continuation of the item's paragraph
      i += 1;
    }
    items.push(depth < MAX_DEPTH ? parseBlocks(body, depth + 1) : []);
    // a blank line between items keeps the list going
    let next = i;
    while (next < lines.length && isBlank(lines[next] ?? "")) next += 1;
    const following = LIST_ITEM.exec(lines[next] ?? "");
    if (next !== i && following && (following[1]?.length ?? 0) === baseIndent) i = next;
  }
  return [{ type: "list", ordered, start: startNumber, items }, i];
}

function splitRow(line: string): string[] {
  let row = line.trim();
  if (row.startsWith("|")) row = row.slice(1);
  if (row.endsWith("|") && !row.endsWith("\\|")) row = row.slice(0, -1);
  const cells: string[] = [];
  let current = "";
  let inCode = false;
  for (let index = 0; index < row.length; index += 1) {
    const char = row[index];
    if (char === "\\" && row[index + 1] === "|") {
      current += "|";
      index += 1;
    } else if (char === "`") {
      inCode = !inCode;
      current += char;
    } else if (char === "|" && !inCode) {
      cells.push(current.trim());
      current = "";
    } else {
      current += char;
    }
  }
  cells.push(current.trim());
  return cells;
}

function parseTable(lines: string[], start: number, depth: number): [Block, number] {
  const header = splitRow(lines[start] ?? "");
  const align: Align[] = splitRow(lines[start + 1] ?? "").map((cell) => {
    const left = cell.startsWith(":");
    const right = cell.endsWith(":");
    return left && right ? "center" : right ? "right" : left ? "left" : null;
  });
  const rows: Inline[][][] = [];
  let i = start + 2;
  while (i < lines.length && !isBlank(lines[i] ?? "") && (lines[i] ?? "").includes("|")) {
    const cells = splitRow(lines[i] ?? "");
    rows.push(header.map((_, column) => parseInline(cells[column] ?? "", depth)));
    i += 1;
  }
  return [{ type: "table", align: header.map((_, column) => align[column] ?? null),
            header: header.map((cell) => parseInline(cell, depth)), rows }, i];
}

// -- inline -----------------------------------------------------------------------------------------

const CITATION = /^\[(E\d{1,4}(?:\s*,\s*E\d{1,4})*)\](?!\()/;
const ESCAPABLE = new Set("\\`*_{}[]()#+-.!|>~".split(""));

/** Only these URLs become clickable links. Everything else is shown as text. */
export function safeHref(raw: string): string | null {
  const url = raw.trim().replace(/^<|>$/g, "");
  if (/[\u0000-\u001f\s]/.test(url)) return null;
  if (/^https?:\/\/[^\s/]+/i.test(url)) return url;
  if (/^mailto:[^\s]+@[^\s]+$/i.test(url)) return url;
  return null;
}

function decodeEntities(text: string): string {
  return text.replace(/&(#x[0-9a-f]{1,6}|#\d{1,7}|lt|gt|amp|quot|apos|nbsp);/gi, (whole, entity: string) => {
    const lower = entity.toLowerCase();
    if (lower === "lt") return "<";
    if (lower === "gt") return ">";
    if (lower === "amp") return "&";
    if (lower === "quot") return '"';
    if (lower === "apos") return "'";
    if (lower === "nbsp") return " ";
    const code = lower.startsWith("#x") ? Number.parseInt(lower.slice(2), 16) : Number.parseInt(lower.slice(1), 10);
    return Number.isFinite(code) && code > 0 && code <= 0x10ffff && !(code >= 0xd800 && code <= 0xdfff)
      ? String.fromCodePoint(code) : whole;
  });
}

/** The index of the `]` that closes the `[` at `open`, or -1. */
function closingBracket(text: string, open: number): number {
  let level = 0;
  for (let index = open; index < text.length; index += 1) {
    const char = text[index];
    if (char === "\\") {
      index += 1;
    } else if (char === "[") {
      level += 1;
    } else if (char === "]") {
      level -= 1;
      if (level === 0) return index;
    }
  }
  return -1;
}

/** `(url "title")` right after a link's text: [end index, url] or null. */
function linkDestination(text: string, open: number): [number, string] | null {
  if (text[open] !== "(") return null;
  let level = 0;
  for (let index = open; index < text.length; index += 1) {
    const char = text[index];
    if (char === "(") level += 1;
    else if (char === ")") {
      level -= 1;
      if (level === 0) {
        const inside = text.slice(open + 1, index).trim();
        const url = inside.split(/\s+/)[0] ?? "";
        return [index, url];
      }
    }
  }
  return null;
}

function findClosing(text: string, from: number, delimiter: string): number {
  let index = text.indexOf(delimiter, from);
  while (index !== -1) {
    const before = text[index - 1];
    if (before !== "\\" && before !== " " && before !== undefined) {
      if (delimiter[0] !== "_" || !/[A-Za-z0-9]/.test(text[index + delimiter.length] ?? "")) return index;
    }
    index = text.indexOf(delimiter, index + 1);
  }
  return -1;
}

export function parseInline(text: string, depth = 0): Inline[] {
  const nodes: Inline[] = [];
  let buffer = "";
  const flush = () => {
    if (buffer) nodes.push({ type: "text", text: decodeEntities(buffer) });
    buffer = "";
  };

  let i = 0;
  while (i < text.length) {
    const char = text[i] ?? "";
    const rest = text.slice(i);

    if (char === "\u0000") {
      flush();
      nodes.push({ type: "break" });
      i += 1;
      continue;
    }

    if (char === "\\" && ESCAPABLE.has(text[i + 1] ?? "")) {
      buffer += text[i + 1];
      i += 2;
      continue;
    }

    if (char === "`") {
      const run = /^`+/.exec(rest)?.[0] ?? "`";
      const close = text.indexOf(run, i + run.length);
      let valid = close !== -1;
      while (valid && text[close + run.length] === "`") valid = false;
      if (valid) {
        let code = text.slice(i + run.length, close).replace(/\u0000/g, " ");
        if (code.length > 2 && code.startsWith(" ") && code.endsWith(" ")) code = code.slice(1, -1);
        flush();
        nodes.push({ type: "code", text: code });
        i = close + run.length;
        continue;
      }
      buffer += run;
      i += run.length;
      continue;
    }

    const citation = CITATION.exec(rest);
    if (citation) {
      flush();
      for (const id of (citation[1] ?? "").split(",")) nodes.push({ type: "citation", id: id.trim() });
      i += citation[0].length;
      continue;
    }

    if (char === "!" && text[i + 1] === "[") {
      const close = closingBracket(text, i + 1);
      const destination = close !== -1 ? linkDestination(text, close + 1) : null;
      if (destination) {
        flush();
        nodes.push({ type: "image", alt: decodeEntities(text.slice(i + 2, close)), src: destination[1] });
        i = destination[0] + 1;
        continue;
      }
    }

    if (char === "[") {
      const close = closingBracket(text, i);
      const destination = close !== -1 ? linkDestination(text, close + 1) : null;
      if (destination) {
        flush();
        const label = text.slice(i + 1, close);
        const children = depth < MAX_DEPTH ? parseInline(label, depth + 1).filter((node) => node.type !== "image") : [];
        nodes.push({ type: "link", href: safeHref(destination[1]), children: unlink(children) });
        i = destination[0] + 1;
        continue;
      }
    }

    if ((char === "*" || char === "_") && depth < MAX_DEPTH) {
      const double = text[i + 1] === char;
      const delimiter = double ? char + char : char;
      const opensWord = !/\s/.test(text[i + delimiter.length] ?? " ");
      const intraword = char === "_" && /[A-Za-z0-9]/.test(text[i - 1] ?? "");
      if (opensWord && !intraword) {
        const close = findClosing(text, i + delimiter.length, delimiter);
        if (close > i + delimiter.length) {
          flush();
          const children = parseInline(text.slice(i + delimiter.length, close), depth + 1);
          nodes.push(double ? { type: "strong", children } : { type: "em", children });
          i = close + delimiter.length;
          continue;
        }
      }
    }

    buffer += char;
    i += 1;
  }
  flush();
  return nodes;
}

/** Links inside a link label become their text. */
function unlink(nodes: Inline[]): Inline[] {
  return nodes.flatMap((node) => (node.type === "link" ? unlink(node.children) : [node]));
}

/** Plain text of inline nodes (titles, previews, accessible labels). */
export function inlineText(nodes: Inline[]): string {
  return nodes.map((node) => {
    switch (node.type) {
      case "text":
      case "code":
        return node.text;
      case "strong":
      case "em":
      case "link":
        return inlineText(node.children);
      case "image":
        return node.alt;
      case "citation":
        return `[${node.id}]`;
      case "break":
        return " ";
    }
  }).join("");
}

/** A one-line plain-text preview of Markdown (conversation list). */
export function markdownPreview(source: string, limit = 120): string {
  const text = parseMarkdown(source)
    .map((block) => {
      if (block.type === "paragraph" || block.type === "heading") return inlineText(block.children);
      if (block.type === "list") return block.items.map((item) => markdownPreviewOfBlocks(item)).join(" ");
      return "";
    })
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
  return text.length > limit ? `${text.slice(0, limit - 1).trimEnd()}…` : text;
}

function markdownPreviewOfBlocks(blocks: Block[]): string {
  return blocks.map((block) => (block.type === "paragraph" ? inlineText(block.children) : "")).join(" ");
}
