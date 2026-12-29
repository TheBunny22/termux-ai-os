import { memo, useMemo, useState, type ReactNode } from "react";
import { CheckIcon, CopyIcon } from "../../components/ui/Icons";
import { ArtifactViewer } from "./ArtifactViewer";
import { highlightCode } from "./codeHighlight";
import { MermaidDiagram } from "./MermaidDiagram";
import { VideoWidget, isSafeVideoUrl } from "../../components/ui/VideoWidget";

interface ChatMarkdownProps {
  content: string;
}

type Align = "left" | "center" | "right" | undefined;

interface ListItemNode {
  text: string;
  checked?: boolean;
  children: ListNode[];
}

interface ListNode {
  kind: "list";
  ordered: boolean;
  items: ListItemNode[];
}

type Block =
  | { kind: "code"; language: string; code: string; streaming: boolean }
  | { kind: "heading"; level: 1 | 2 | 3 | 4 | 5 | 6; text: string }
  | { kind: "hr" }
  | { kind: "blockquote"; lines: string[] }
  | { kind: "table"; headers: string[]; aligns: Align[]; rows: string[][] }
  | ListNode
  | { kind: "paragraph"; lines: string[] };

const SAFE_URL_PATTERN = /^https?:\/\//i;
const BARE_URL_PATTERN = /^https?:\/\/[^\s<>]+/;

function CodeBlock({
  language,
  code,
  streaming,
}: {
  language: string;
  code: string;
  streaming: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const [artifactOpen, setArtifactOpen] = useState(false);
  const highlighted = useMemo(() => highlightCode(code, language), [code, language]);
  const isArtifact =
    !streaming &&
    (["html", "htm", "svg", "markdown", "md"].includes(language.toLowerCase()) ||
      code.split("\n").length >= 10);

  const handleCopy = async () => {
    try {
      await navigator.clipboard?.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard may be restricted on non-HTTPS origins; fail gracefully.
    }
  };

  return (
    <div className="chat-codeblock">
      <div className="chat-codeblock-header">
        <span className="chat-codeblock-lang mono">
          {language || "code"}
          {streaming ? " · streaming…" : ""}
        </span>
        <div className="action-group">
          {isArtifact ? (
            <button
              type="button"
              className="chat-micro-btn"
              onClick={() => setArtifactOpen(true)}
              aria-label="Open artifact viewer"
            >
              <span>Artifact</span>
            </button>
          ) : null}
          <button
            type="button"
            className="chat-micro-btn"
            onClick={handleCopy}
            aria-label={copied ? "Code copied" : "Copy code"}
          >
            {copied ? <CheckIcon /> : <CopyIcon />}
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>
        </div>
      </div>
      <pre className="chat-codeblock-pre">
        <code className="mono">{highlighted}</code>
      </pre>
      {isArtifact ? (
        <ArtifactViewer
          open={artifactOpen}
          language={language}
          code={code}
          onClose={() => setArtifactOpen(false)}
        />
      ) : null}
    </div>
  );
}

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const tokenRegex =
    /(\\[\\`*_{}[\]()#+\-.!~>|]|`[^`\n]+`|!\[([^\]\n]*)\]\(([^)\s]+)\)|\*\*[^*\n]+\*\*|~~[^~\n]+~~|\*[^*\n]+\*|(?<!\w)_[^_\n]+_(?!\w)|\$([^\s$][^$\n]*?)\$|\[([^\]\n]+)\]\(([^)\s]+)\)|https?:\/\/[^\s<>)]+)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let seq = 0;

  while ((match = tokenRegex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-${seq++}`;

    if (token.startsWith("\\") && token.length === 2) {
      nodes.push(token[1]);
    } else if (token.startsWith("`") && token.endsWith("`") && token.length > 2) {
      nodes.push(
        <code key={key} className="chat-inline-code mono">
          {token.slice(1, -1)}
        </code>,
      );
    } else if (token.startsWith("**") && token.endsWith("**") && token.length > 4) {
      nodes.push(<strong key={key}>{renderInline(token.slice(2, -2), key)}</strong>);
    } else if (token.startsWith("~~") && token.endsWith("~~") && token.length > 4) {
      nodes.push(<del key={key}>{renderInline(token.slice(2, -2), key)}</del>);
    } else if (
      ((token.startsWith("*") && token.endsWith("*")) ||
        (token.startsWith("_") && token.endsWith("_"))) &&
      token.length > 2
    ) {
      nodes.push(<em key={key}>{renderInline(token.slice(1, -1), key)}</em>);
    } else if (match[2] !== undefined && match[3]) {
      const alt = match[2];
      const src = match[3];
      if (SAFE_URL_PATTERN.test(src) || src.startsWith("/")) {
        nodes.push(
          <img
            key={key}
            src={src}
            alt={alt}
            loading="lazy"
            className="chat-md-img"
          />,
        );
      } else {
        nodes.push(`${alt || "image"} (${src})`);
      }
    } else if (match[4]) {
      nodes.push(
        <code key={key} className="chat-math-inline mono" aria-label={`Math: ${match[4]}`}>
          {match[4]}
        </code>,
      );
    } else if (match[5] && match[6]) {
      const label = match[5];
      const href = match[6];
      if (SAFE_URL_PATTERN.test(href)) {
        nodes.push(
          <a
            key={key}
            href={href}
            className="chat-link"
            target="_blank"
            rel="noopener noreferrer"
          >
            {label}
          </a>,
        );
      } else {
        // Reject javascript:, data:, vbscript:, or other unsafe URL schemes.
        nodes.push(`${label} (${href})`);
      }
    } else if (BARE_URL_PATTERN.test(token)) {
      nodes.push(
        <a
          key={key}
          href={token}
          className="chat-link"
          target="_blank"
          rel="noopener noreferrer"
        >
          {token}
        </a>,
      );
    } else {
      nodes.push(token);
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function splitTableRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

function isTableSeparator(line: string): boolean {
  const cells = splitTableRow(line);
  return cells.length > 0 && cells.every((cell) => /^:?-{2,}:?$/.test(cell));
}

function parseAligns(line: string): Align[] {
  return splitTableRow(line).map((cell) => {
    const left = cell.startsWith(":");
    const right = cell.endsWith(":");
    if (left && right) return "center";
    if (right) return "right";
    if (left) return "left";
    return undefined;
  });
}

function matchListLine(
  line: string,
): { indent: number; ordered: boolean; text: string; checked?: boolean } | null {
  const ul = line.match(/^(\s*)[-*+]\s+(.*)$/);
  if (ul) {
    const indent = (ul[1] ?? "").replace(/\t/g, "  ").length;
    const rawText = ul[2] ?? "";
    const task = rawText.match(/^\[([ xX])\]\s+(.*)$/);
    if (task) {
      return {
        indent,
        ordered: false,
        text: task[2] ?? "",
        checked: (task[1] ?? "").toLowerCase() === "x",
      };
    }
    return { indent, ordered: false, text: rawText };
  }
  const ol = line.match(/^(\s*)\d+[.)]\s+(.*)$/);
  if (ol) {
    const indent = (ol[1] ?? "").replace(/\t/g, "  ").length;
    return { indent, ordered: true, text: ol[2] ?? "" };
  }
  return null;
}

function parseListBlock(lines: string[], startIndex: number): { node: ListNode; nextIndex: number } {
  const first = matchListLine(lines[startIndex] ?? "");
  const root: ListNode = { kind: "list", ordered: first?.ordered ?? false, items: [] };
  const stack: Array<{ indent: number; list: ListNode }> = [
    { indent: first?.indent ?? 0, list: root },
  ];

  let i = startIndex;
  while (i < lines.length) {
    const m = matchListLine(lines[i] ?? "");
    if (!m) break;

    const item: ListItemNode = { text: m.text, checked: m.checked, children: [] };
    let top = stack[stack.length - 1]!;

    if (m.indent > top.indent && top.list.items.length > 0) {
      const parentItem = top.list.items[top.list.items.length - 1]!;
      const nested: ListNode = { kind: "list", ordered: m.ordered, items: [item] };
      parentItem.children.push(nested);
      stack.push({ indent: m.indent, list: nested });
    } else {
      while (stack.length > 1 && m.indent < stack[stack.length - 1]!.indent) {
        stack.pop();
      }
      top = stack[stack.length - 1]!;
      if (top.list.ordered !== m.ordered && stack.length === 1) {
        break;
      }
      top.list.items.push(item);
    }
    i += 1;
  }

  return { node: root, nextIndex: i };
}

function parseBlocks(content: string): Block[] {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i] ?? "";

    // Fenced code block (handles unclosed fences safely during streaming)
    const fenceMatch = line.match(/^```([\w.+-]*)\s*$/);
    if (fenceMatch) {
      const language = fenceMatch[1] ?? "";
      const codeLines: string[] = [];
      let closed = false;
      i += 1;
      while (i < lines.length) {
        const cur = lines[i] ?? "";
        if (/^```\s*$/.test(cur)) {
          closed = true;
          i += 1;
          break;
        }
        codeLines.push(cur);
        i += 1;
      }
      blocks.push({ kind: "code", language, code: codeLines.join("\n"), streaming: !closed });
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    // Horizontal rule
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      blocks.push({ kind: "hr" });
      i += 1;
      continue;
    }

    // Headings H1–H6
    const headingMatch = line.match(/^(#{1,6})\s+(.+)$/);
    if (headingMatch) {
      const level = Math.min(6, (headingMatch[1] ?? "#").length) as 1 | 2 | 3 | 4 | 5 | 6;
      blocks.push({ kind: "heading", level, text: headingMatch[2] ?? "" });
      i += 1;
      continue;
    }

    // GFM Table (handles incomplete trailing rows during streaming)
    const nextLine = lines[i + 1] ?? "";
    if (line.includes("|") && nextLine && isTableSeparator(nextLine)) {
      const headers = splitTableRow(line);
      const aligns = parseAligns(nextLine);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length) {
        const rowLine = lines[i] ?? "";
        if (!rowLine.trim() || !rowLine.includes("|")) break;
        rows.push(splitTableRow(rowLine));
        i += 1;
      }
      blocks.push({ kind: "table", headers, aligns, rows });
      continue;
    }

    // Blockquote
    if (line.trimStart().startsWith(">")) {
      const quoteLines: string[] = [];
      while (i < lines.length && (lines[i] ?? "").trimStart().startsWith(">")) {
        quoteLines.push((lines[i] ?? "").replace(/^\s*>\s?/, ""));
        i += 1;
      }
      blocks.push({ kind: "blockquote", lines: quoteLines });
      continue;
    }

    // Ordered / unordered / nested / task list
    if (matchListLine(line)) {
      const parsed = parseListBlock(lines, i);
      blocks.push(parsed.node);
      i = parsed.nextIndex;
      continue;
    }

    // Paragraph
    const paraLines: string[] = [];
    while (i < lines.length) {
      const cur = lines[i] ?? "";
      const ahead = lines[i + 1] ?? "";
      if (
        !cur.trim() ||
        /^```/.test(cur) ||
        cur.trimStart().startsWith(">") ||
        /^(#{1,6})\s+/.test(cur) ||
        /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(cur) ||
        matchListLine(cur) !== null ||
        (cur.includes("|") && ahead && isTableSeparator(ahead))
      ) {
        break;
      }
      paraLines.push(cur);
      i += 1;
    }
    blocks.push({ kind: "paragraph", lines: paraLines });
  }

  return blocks;
}

function renderList(list: ListNode, keyPrefix: string): ReactNode {
  const Tag = list.ordered ? "ol" : "ul";
  const isTaskList = list.items.some((it) => it.checked !== undefined);
  return (
    <Tag
      key={keyPrefix}
      className={`chat-md-list ${isTaskList ? "chat-md-tasklist" : ""}`}
    >
      {list.items.map((item, idx) => (
        <li key={`${keyPrefix}-${idx}`} className={item.checked !== undefined ? "chat-md-task-li" : undefined}>
          {item.checked !== undefined ? (
            <div className="chat-md-task-item">
              <input
                type="checkbox"
                className="chat-md-checkbox"
                checked={item.checked}
                readOnly
                aria-label={item.checked ? "Completed task" : "Incomplete task"}
              />
              <span>{renderInline(item.text, `${keyPrefix}-${idx}`)}</span>
            </div>
          ) : (
            <span>{renderInline(item.text, `${keyPrefix}-${idx}`)}</span>
          )}
          {item.children.map((child, ci) => renderList(child, `${keyPrefix}-${idx}-c${ci}`))}
        </li>
      ))}
    </Tag>
  );
}

const _HTML_VIDEO_BLOCK_RE =
  /<div[^>]*class=["'][^"']*video-block[^"']*["'][^>]*data-video-src=["']([^"']+)["'][^>]*>/i;
const _BARE_VIDEO_FILE_RE = /^[\w.-]+\.(mp4|webm|mov)$/i;

function parseHtmlVideoBlock(
  text: string,
): { src: string; downloadUrl?: string; title?: string } | null {
  const m = text.match(_HTML_VIDEO_BLOCK_RE);
  if (!m?.[1]) return null;
  const rawSrc = m[1].trim();
  const titleMatch = text.match(/data-title=["']([^"']+)["']/i);
  if (isSafeVideoUrl(rawSrc)) {
    return { src: rawSrc, title: titleMatch?.[1] || undefined };
  }
  if (_BARE_VIDEO_FILE_RE.test(rawSrc)) {
    const base = `/api/v1/agents/videos/stream?path=${encodeURIComponent(rawSrc)}`;
    return { src: base, downloadUrl: `${base}&download=1`, title: titleMatch?.[1] || rawSrc };
  }
  return null;
}

export const ChatMarkdown = memo(function ChatMarkdown({ content }: ChatMarkdownProps) {
  const blocks = useMemo(() => parseBlocks(content), [content]);
  if (blocks.length === 0) return null;

  return (
    <div className="chat-markdown">
      {blocks.map((block, idx) => {
        if (block.kind === "code") {
          const langLower = block.language.toLowerCase();
          if (langLower === "mermaid" && !block.streaming && block.code.trim()) {
            return <MermaidDiagram key={`b-${idx}`} code={block.code} />;
          }
          if (langLower === "video" && !block.streaming && block.code.trim()) {
            const raw = block.code.trim();
            let src = raw;
            let title: string | undefined;
            let downloadUrl: string | undefined;
            if (raw.startsWith("{")) {
              try {
                const parsed = JSON.parse(raw) as {
                  src?: string;
                  url?: string;
                  title?: string;
                  downloadUrl?: string;
                };
                src = parsed.src || parsed.url || "";
                title = parsed.title;
                downloadUrl = parsed.downloadUrl;
              } catch {
                src = "";
              }
            }
            if (isSafeVideoUrl(src)) {
              return (
                <VideoWidget
                  key={`b-${idx}`}
                  src={src}
                  title={title}
                  downloadUrl={downloadUrl}
                />
              );
            }
          }
          if (langLower === "html" && !block.streaming) {
            const hv = parseHtmlVideoBlock(block.code);
            if (hv) {
              return (
                <VideoWidget
                  key={`b-${idx}`}
                  src={hv.src}
                  downloadUrl={hv.downloadUrl}
                  title={hv.title}
                />
              );
            }
          }
          return (
            <CodeBlock
              key={`b-${idx}`}
              language={block.language}
              code={block.code}
              streaming={block.streaming}
            />
          );
        }
        if (block.kind === "hr") {
          return <hr key={`b-${idx}`} className="chat-md-hr" />;
        }
        if (block.kind === "heading") {
          const Tag = (["h1", "h2", "h3", "h4", "h5", "h6"] as const)[block.level - 1] ?? "h3";
          return (
            <Tag key={`b-${idx}`} className={`chat-md-heading chat-md-h${block.level}`}>
              {renderInline(block.text, `h-${idx}`)}
            </Tag>
          );
        }
        if (block.kind === "table") {
          return (
            <div key={`b-${idx}`} className="chat-md-table-wrap">
              <table className="chat-md-table">
                <thead>
                  <tr>
                    {block.headers.map((header, hi) => (
                      <th
                        key={`th-${idx}-${hi}`}
                        style={block.aligns[hi] ? { textAlign: block.aligns[hi] } : undefined}
                      >
                        {renderInline(header, `th-${idx}-${hi}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((row, ri) => (
                    <tr key={`tr-${idx}-${ri}`}>
                      {block.headers.map((_, ci) => (
                        <td
                          key={`td-${idx}-${ri}-${ci}`}
                          style={block.aligns[ci] ? { textAlign: block.aligns[ci] } : undefined}
                        >
                          {renderInline(row[ci] ?? "", `td-${idx}-${ri}-${ci}`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        if (block.kind === "blockquote") {
          return (
            <blockquote key={`b-${idx}`} className="chat-md-quote">
              <ChatMarkdown content={block.lines.join("\n")} />
            </blockquote>
          );
        }
        if (block.kind === "list") {
          return renderList(block, `l-${idx}`);
        }
        const paraText = block.lines.join("\n");
        const htmlVid = parseHtmlVideoBlock(paraText);
        if (htmlVid) {
          return (
            <VideoWidget
              key={`b-${idx}`}
              src={htmlVid.src}
              downloadUrl={htmlVid.downloadUrl}
              title={htmlVid.title}
            />
          );
        }
        return (
          <p key={`b-${idx}`} className="chat-md-p">
            {block.lines.map((line, li) => (
              <span key={`p-${idx}-${li}`}>
                {renderInline(line, `p-${idx}-${li}`)}
                {li < block.lines.length - 1 ? <br /> : null}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
});
