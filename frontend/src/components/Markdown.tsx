// Renders parsed Markdown as React elements (see utils/markdown.ts). No dangerouslySetInnerHTML:
// every string from the backend, the model or the repository ends up as a text node.

import { memo, useMemo, useState, type ReactNode } from "react";
import { highlight, languageFor } from "../utils/highlight";
import { type Block, type Inline, parseMarkdown } from "../utils/markdown";
import { Icon } from "./Icon";

interface MarkdownProps {
  source: string;
  /** Renders an [E1] citation. Without it, citations stay plain text. */
  renderCitation?: (id: string, key: string) => ReactNode;
  /** Renders an inline `code` span (e.g. as a link to the symbol it names). Null keeps plain code. */
  renderCode?: (text: string, key: string) => ReactNode | null;
  className?: string;
}

export const Markdown = memo(function Markdown({ source, renderCitation, renderCode, className = "" }: MarkdownProps) {
  const blocks = useMemo(() => parseMarkdown(source), [source]);
  return <div className={`md ${className}`}>{renderBlocks(blocks, { citation: renderCitation, code: renderCode }, "b")}</div>;
});

interface Renderers {
  citation?: MarkdownProps["renderCitation"];
  code?: MarkdownProps["renderCode"];
}


function renderBlocks(blocks: Block[], render: Renderers, prefix: string): ReactNode[] {
  return blocks.map((block, index) => renderBlock(block, render, `${prefix}${index}`));
}

function renderBlock(block: Block, render: Renderers, key: string): ReactNode {
  switch (block.type) {
    case "paragraph":
      return <p key={key}>{renderInlines(block.children, render, key)}</p>;
    case "heading": {
      const level = Math.min(6, Math.max(1, block.level));
      const Tag = `h${Math.min(6, level + 1)}` as "h2";
      return <Tag key={key} className={`md-h md-h${level}`}>{renderInlines(block.children, render, key)}</Tag>;
    }
    case "code":
      return <CodeBlock key={key} code={block.text} language={block.lang} />;
    case "list": {
      const items = block.items.map((item, index) => (
        <li key={`${key}i${index}`}>{renderBlocks(item, render, `${key}i${index}`)}</li>
      ));
      return block.ordered
        ? <ol key={key} start={block.start !== 1 ? block.start : undefined}>{items}</ol>
        : <ul key={key}>{items}</ul>;
    }
    case "blockquote":
      return <blockquote key={key}>{renderBlocks(block.children, render, `${key}q`)}</blockquote>;
    case "table":
      return (
        <div key={key} className="md-table-wrap">
          <table>
            <thead>
              <tr>{block.header.map((cell, column) => (
                <th key={column} style={{ textAlign: block.align[column] ?? undefined }}>
                  {renderInlines(cell, render, `${key}h${column}`)}
                </th>
              ))}</tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>{row.map((cell, column) => (
                  <td key={column} style={{ textAlign: block.align[column] ?? undefined }}>
                    {renderInlines(cell, render, `${key}r${rowIndex}c${column}`)}
                  </td>
                ))}</tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "hr":
      return <hr key={key} />;
  }
}

function renderInlines(nodes: Inline[], render: Renderers, prefix: string): ReactNode[] {
  return nodes.map((node, index) => renderInline(node, render, `${prefix}-${index}`));
}

function renderInline(node: Inline, render: Renderers, key: string): ReactNode {
  switch (node.type) {
    case "text":
      return node.text;
    case "code":
      return render.code?.(node.text, key) ?? <code key={key} className="md-code">{node.text}</code>;
    case "strong":
      return <strong key={key}>{renderInlines(node.children, render, key)}</strong>;
    case "em":
      return <em key={key}>{renderInlines(node.children, render, key)}</em>;
    case "break":
      return <br key={key} />;
    case "citation":
      return render.citation ? render.citation(node.id, key) : `[${node.id}]`;
    case "image":
      // Never loaded: an image URL in an answer could be used to send data to another host.
      return (
        <span key={key} className="md-image" title={node.src}>
          [image{node.alt ? `: ${node.alt}` : ""}] <span className="md-image__src">{node.src}</span>
        </span>
      );
    case "link":
      if (!node.href) {
        return <span key={key} className="md-link md-link--inert">{renderInlines(node.children, render, key)}</span>;
      }
      return (
        <a key={key} className="md-link" href={node.href} target="_blank" rel="noopener noreferrer nofollow"
           referrerPolicy="no-referrer" title={node.href}>
          {renderInlines(node.children, render, key)}
          <Icon name="ext" size={11} className="md-link__icon" />
        </a>
      );
  }
}

interface CodeBlockProps {
  code: string;
  language: string | null;
}

export function CodeBlock({ code, language }: CodeBlockProps) {
  const lines = useMemo(() => code.split("\n"), [code]);
  const tokens = useMemo(() => highlight(lines, languageFor(language)), [lines, language]);
  return (
    <div className="code-block">
      <div className="code-block__bar">
        <span className="label">{language || "code"}</span>
        <CopyCode text={code} />
      </div>
      <pre className="code-block__pre"><code>
        {tokens.map((line, index) => (
          <span className="code-line" key={index}>
            {line.length ? line.map((token, part) => (
              token.kind ? <span key={part} className={`tok-${token.kind}`}>{token.text}</span> : token.text
            )) : " "}
          </span>
        ))}
      </code></pre>
    </div>
  );
}

function CopyCode({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" className="code-block__copy" aria-label="Copy code"
            onClick={() => {
              navigator.clipboard?.writeText(text).then(() => {
                setDone(true);
                window.setTimeout(() => setDone(false), 1400);
              }, () => undefined);
            }}>
      <Icon name={done ? "check" : "copy"} size={12} />{done ? "Copied" : "Copy"}
    </button>
  );
}
