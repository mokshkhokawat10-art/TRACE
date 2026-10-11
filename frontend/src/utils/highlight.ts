// A small, dependency-free syntax highlighter for the source viewer and code blocks. It splits lines
// into tokens (keywords, strings, comments, numbers, calls, types, decorators) that components render
// as <span>s with text content: source code is never parsed as HTML. It is deliberately lexical and
// approximate; it keeps state across lines for block comments and multi-line strings.

export type TokenKind = "kw" | "str" | "com" | "num" | "fn" | "type" | "dec" | "lit" | "key";

export interface Token {
  text: string;
  kind: TokenKind | null;
}

interface LanguageSpec {
  keywords: Set<string>;
  literals: Set<string>;
  lineComments: string[];
  block: [string, string] | null;
  /** String delimiters; the ones in `multiline` may span lines. Longest first. */
  strings: string[];
  multiline: Set<string>;
  decorators: boolean;
  /** Identifiers before ':' or '=' at the start of a line are keys (YAML, TOML, INI). */
  keys?: boolean;
}

const words = (text: string) => new Set(text.split(/\s+/).filter(Boolean));

const C_LIKE_LITERALS = words("true false null nullptr NULL this super self");

const SPECS: Record<string, LanguageSpec> = {
  python: {
    keywords: words(`and as assert async await break class continue def del elif else except finally for from global if
      import in is lambda nonlocal not or pass raise return try while with yield match case type print`),
    literals: words("True False None self cls __name__ __init__"),
    lineComments: ["#"], block: null, strings: ['"""', "'''", '"', "'"], multiline: new Set(['"""', "'''"]), decorators: true,
  },
  javascript: {
    keywords: words(`abstract as async await break case catch class const continue debugger declare default delete do else
      enum export extends finally for from function get if implements import in instanceof interface keyof let module
      namespace new of private protected public readonly return satisfies set static switch throw try type typeof var
      void while with yield`),
    literals: words("true false null undefined this super NaN Infinity"),
    lineComments: ["//"], block: ["/*", "*/"], strings: ["`", '"', "'"], multiline: new Set(["`"]), decorators: true,
  },
  java: {
    keywords: words(`abstract assert boolean break byte case catch char class const continue default do double else enum
      extends final finally float for goto if implements import instanceof int interface long native new package private
      protected public record return short static strictfp switch synchronized throw throws transient try var void
      volatile while yield sealed permits`),
    literals: C_LIKE_LITERALS, lineComments: ["//"], block: ["/*", "*/"], strings: ['"""', '"', "'"],
    multiline: new Set(['"""']), decorators: true,
  },
  kotlin: {
    keywords: words(`abstract actual annotation as break by catch class companion const constructor continue crossinline
      data do else enum expect external final finally for fun get if import in infix init inline inner interface internal
      is lateinit noinline object open operator out override package private protected public reified return sealed set
      suspend tailrec throw try typealias val var vararg when where while`),
    literals: C_LIKE_LITERALS, lineComments: ["//"], block: ["/*", "*/"], strings: ['"""', '"', "'"],
    multiline: new Set(['"""']), decorators: true,
  },
  csharp: {
    keywords: words(`abstract as async await base bool break byte case catch char checked class const continue decimal
      default delegate do double else enum event explicit extern finally fixed float for foreach goto if implicit in int
      interface internal is lock long namespace new object operator out override params private protected public readonly
      record ref return sbyte sealed short sizeof stackalloc static string struct switch throw try typeof uint ulong
      unchecked unsafe ushort using var virtual void volatile while yield get set init`),
    literals: C_LIKE_LITERALS, lineComments: ["//"], block: ["/*", "*/"], strings: ['"', "'"], multiline: new Set(), decorators: false,
  },
  c: {
    keywords: words(`auto break case char const continue default do double else enum extern float for goto if inline int
      long register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while
      class namespace template typename public private protected virtual override new delete using operator friend
      constexpr noexcept nullptr bool include define ifdef ifndef endif pragma`),
    literals: C_LIKE_LITERALS, lineComments: ["//"], block: ["/*", "*/"], strings: ['"', "'"], multiline: new Set(), decorators: false,
  },
  go: {
    keywords: words(`break case chan const continue default defer else fallthrough for func go goto if import interface map
      package range return select struct switch type var`),
    literals: words("true false nil iota"), lineComments: ["//"], block: ["/*", "*/"], strings: ["`", '"', "'"],
    multiline: new Set(["`"]), decorators: false,
  },
  rust: {
    keywords: words(`as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move
      mut pub ref return static struct super trait type unsafe use where while`),
    literals: words("true false self Self None Some Ok Err"), lineComments: ["//"], block: ["/*", "*/"], strings: ['"'],
    multiline: new Set(['"']), decorators: false,
  },
  swift: {
    keywords: words(`actor as associatedtype async await break case catch class continue default defer deinit do else enum
      extension fallthrough fileprivate final for func guard if import in init inout internal is lazy let mutating open
      operator override private protocol public repeat rethrows return some static struct subscript switch throw throws
      try typealias var weak where while`),
    literals: words("true false nil self Self super"), lineComments: ["//"], block: ["/*", "*/"], strings: ['"""', '"'],
    multiline: new Set(['"""']), decorators: true,
  },
  php: {
    keywords: words(`abstract and array as break callable case catch class clone const continue declare default do echo
      else elseif empty enddeclare endfor endforeach endif endswitch endwhile enum extends final finally fn for foreach
      function global goto if implements include include_once instanceof insteadof interface isset list match namespace new
      or print private protected public readonly require require_once return static switch throw trait try unset use var
      while xor yield`),
    literals: words("true false null TRUE FALSE NULL this self parent"), lineComments: ["//", "#"], block: ["/*", "*/"],
    strings: ['"', "'"], multiline: new Set(), decorators: false,
  },
  ruby: {
    keywords: words(`alias and begin break case class def defined? do else elsif end ensure for if in module next not or redo
      rescue retry return super then undef unless until when while yield require require_relative attr_accessor
      attr_reader attr_writer private protected public`),
    literals: words("true false nil self"), lineComments: ["#"], block: null, strings: ['"', "'"], multiline: new Set(),
    decorators: false,
  },
  shell: {
    keywords: words("if then else elif fi for while until do done case esac in function return local export source exit"),
    literals: words("true false"), lineComments: ["#"], block: null, strings: ['"', "'"], multiline: new Set(), decorators: false,
  },
  json: {
    keywords: words(""), literals: words("true false null"), lineComments: [], block: null, strings: ['"'],
    multiline: new Set(), decorators: false,
  },
  yaml: {
    keywords: words(""), literals: words("true false null yes no on off True False"), lineComments: ["#"], block: null,
    strings: ['"', "'"], multiline: new Set(), decorators: false, keys: true,
  },
  css: {
    keywords: words("important media import supports keyframes font-face from to"), literals: words(""),
    lineComments: [], block: ["/*", "*/"], strings: ['"', "'"], multiline: new Set(), decorators: false,
  },
  sql: {
    keywords: words(`select from where and or not insert into values update set delete create table index view drop alter
      join left right inner outer on group by order having limit offset as distinct union all primary key foreign
      references null is in like between case when then else end SELECT FROM WHERE AND OR NOT INSERT INTO VALUES UPDATE
      SET DELETE CREATE TABLE JOIN ON GROUP BY ORDER LIMIT AS`),
    literals: words("true false NULL TRUE FALSE"), lineComments: ["--"], block: ["/*", "*/"], strings: ["'", '"'],
    multiline: new Set(), decorators: false,
  },
  markup: {
    keywords: words(""), literals: words(""), lineComments: [], block: ["<!--", "-->"], strings: ['"', "'"],
    multiline: new Set(), decorators: false,
  },
  plain: {
    keywords: words(""), literals: words(""), lineComments: [], block: null, strings: [], multiline: new Set(), decorators: false,
  },
};

const ALIASES: Record<string, string> = {
  py: "python", python: "python", pyi: "python",
  js: "javascript", jsx: "javascript", mjs: "javascript", cjs: "javascript", javascript: "javascript",
  ts: "javascript", tsx: "javascript", mts: "javascript", cts: "javascript", typescript: "javascript",
  java: "java", kt: "kotlin", kts: "kotlin", kotlin: "kotlin", cs: "csharp", csharp: "csharp", "c#": "csharp",
  c: "c", h: "c", cpp: "c", cc: "c", cxx: "c", hpp: "c", hh: "c", "c++": "c", go: "go", rs: "rust", rust: "rust",
  swift: "swift", php: "php", rb: "ruby", ruby: "ruby", sh: "shell", bash: "shell", zsh: "shell", shell: "shell",
  powershell: "shell", ps1: "shell", console: "shell", json: "json", yaml: "yaml", yml: "yaml", toml: "yaml",
  ini: "yaml", cfg: "yaml", css: "css", scss: "css", less: "css", sql: "sql", html: "markup", xml: "markup",
  svg: "markup", vue: "markup", md: "plain", markdown: "plain", text: "plain", txt: "plain",
};

/** The highlighter for a language name (backend's "Python", a fence's "ts") or a file path. */
export function languageFor(language: string | null | undefined, path?: string | null): string {
  const name = (language ?? "").trim().toLowerCase();
  if (name && ALIASES[name]) return ALIASES[name] ?? "plain";
  if (name === "c++" || name === "objective-c") return "c";
  const extension = (path ?? "").toLowerCase().split(".").pop() ?? "";
  return ALIASES[extension] ?? "plain";
}

const IDENT_START = /[A-Za-z_$]/;
const IDENT = /^[A-Za-z_$][\w$]*[?!]?/;
const NUMBER = /^(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)[a-zA-Z]*/;

interface State {
  block: boolean;
  string: string | null;
}

export function highlight(lines: string[], language: string): Token[][] {
  const spec = SPECS[language] ?? SPECS.plain!;
  const state: State = { block: false, string: null };
  return lines.map((line) => tokenizeLine(line, spec, state));
}

function push(tokens: Token[], text: string, kind: TokenKind | null): void {
  if (!text) return;
  const last = tokens[tokens.length - 1];
  if (last && last.kind === kind) last.text += text;
  else tokens.push({ text, kind });
}

function tokenizeLine(line: string, spec: LanguageSpec, state: State): Token[] {
  const tokens: Token[] = [];
  let i = 0;

  if (state.block && spec.block) {
    const end = line.indexOf(spec.block[1]);
    if (end === -1) return [{ text: line, kind: "com" }];
    push(tokens, line.slice(0, end + spec.block[1].length), "com");
    i = end + spec.block[1].length;
    state.block = false;
  } else if (state.string) {
    const end = findStringEnd(line, 0, state.string);
    if (end === -1) return [{ text: line, kind: "str" }];
    push(tokens, line.slice(0, end), "str");
    i = end;
    state.string = null;
  }

  if (spec.keys && i === 0) {
    const key = /^(\s*-?\s*)([\w.\-"'[\]]+)(\s*[:=])/.exec(line);
    if (key && !line.trimStart().startsWith("#")) {
      push(tokens, key[1] ?? "", null);
      push(tokens, key[2] ?? "", "key");
      push(tokens, key[3] ?? "", null);
      i = key[0].length;
    }
  }

  while (i < line.length) {
    const rest = line.slice(i);
    const char = line[i] ?? "";

    const comment = spec.lineComments.find((marker) => rest.startsWith(marker));
    if (comment) {
      push(tokens, rest, "com");
      break;
    }

    if (spec.block && rest.startsWith(spec.block[0])) {
      const end = line.indexOf(spec.block[1], i + spec.block[0].length);
      if (end === -1) {
        push(tokens, rest, "com");
        state.block = true;
        break;
      }
      push(tokens, line.slice(i, end + spec.block[1].length), "com");
      i = end + spec.block[1].length;
      continue;
    }

    const delimiter = spec.strings.find((quote) => rest.startsWith(quote));
    if (delimiter) {
      const end = findStringEnd(line, i + delimiter.length, delimiter);
      if (end === -1) {
        push(tokens, rest, "str");
        if (spec.multiline.has(delimiter)) state.string = delimiter;
        break;
      }
      push(tokens, line.slice(i, end), "str");
      i = end;
      continue;
    }

    if (/\d/.test(char) && !/[\w$]/.test(line[i - 1] ?? "")) {
      const number = NUMBER.exec(rest)?.[0] ?? char;
      push(tokens, number, "num");
      i += number.length;
      continue;
    }

    if (spec.decorators && char === "@" && IDENT_START.test(line[i + 1] ?? "")) {
      const decorator = /^@[\w$.]+/.exec(rest)?.[0] ?? "@";
      push(tokens, decorator, "dec");
      i += decorator.length;
      continue;
    }

    if (IDENT_START.test(char)) {
      const word = IDENT.exec(rest)?.[0] ?? char;
      const after = line.slice(i + word.length).trimStart()[0];
      let kind: TokenKind | null = null;
      if (spec.keywords.has(word)) kind = "kw";
      else if (spec.literals.has(word)) kind = "lit";
      else if (after === "(") kind = "fn";
      else if (/^[A-Z][a-z0-9]/.test(word) && spec !== SPECS.plain) kind = "type";
      push(tokens, word, kind);
      i += word.length;
      continue;
    }

    push(tokens, char, null);
    i += 1;
  }
  return tokens;
}

/** Index just past the closing delimiter, or -1 when the string does not end on this line. */
function findStringEnd(line: string, from: number, delimiter: string): number {
  for (let index = from; index < line.length; index += 1) {
    if (line[index] === "\\") {
      index += 1;
      continue;
    }
    if (line.startsWith(delimiter, index)) return index + delimiter.length;
  }
  return -1;
}
