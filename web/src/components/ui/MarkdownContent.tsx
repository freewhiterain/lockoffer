import React from "react";

interface MarkdownContentProps {
  content: string;
  className?: string;
}

function safeHref(raw: string): string | null {
  try {
    const parsed = new URL(raw);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function renderInline(text: string, prefix: string): React.ReactNode[] {
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
  const nodes: React.ReactNode[] = [];
  let cursor = 0;
  let match: RegExpExecArray | null;

  while ((match = pattern.exec(text))) {
    if (match.index > cursor) {
      nodes.push(text.slice(cursor, match.index));
    }
    const token = match[0];
    const key = `${prefix}-${match.index}`;
    if (token.startsWith("**")) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("`")) {
      nodes.push(<code key={key}>{token.slice(1, -1)}</code>);
    } else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      const href = link ? safeHref(link[2].trim()) : null;
      const label = link ? link[1].replace(/`([^`]+)`/g, "$1") : "";
      nodes.push(
        href && link ? (
          <a href={href} key={key} rel="noopener noreferrer" target="_blank">
            {label}
          </a>
        ) : (
          token
        ),
      );
    }
    cursor = match.index + token.length;
  }

  if (cursor < text.length) {
    nodes.push(text.slice(cursor));
  }
  return nodes;
}

function splitCells(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((cell) => cell.trim());
}

function isDividerRow(line: string): boolean {
  const cells = splitCells(line);
  return cells.length > 0 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
}

export default function MarkdownContent({ content, className = "" }: MarkdownContentProps) {
  const normalized = content
    .replace(/\r\n?/g, "\n")
    .replace(/\[([^\]\[]+)\]\(\s*(https?:\/\/[^)]+?)\s*\)/g, (full, label: string, url: string) => {
      if (label.length > 200) return full;
      const cleanLabel = label
        .replace(/([A-Za-z0-9])\s*\n+\s*([A-Za-z0-9])/g, "$1 $2")
        .replace(/\s*\n+\s*/g, "")
        .trim();
      const cleanUrl = url.replace(/\s+/g, "");
      return `[${cleanLabel}](${cleanUrl})`;
    });

  const lines = normalized.split("\n");
  const blocks: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }

    const fence = line.match(/^\s*```([^`]*)$/);
    if (fence) {
      i += 1;
      const codeLines: string[] = [];
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
        codeLines.push(lines[i++]);
      }
      if (i < lines.length) i += 1;
      blocks.push(
        <pre key={`code-${i}`}>
          <code className={fence[1].trim() ? `language-${fence[1].trim()}` : undefined}>
            {codeLines.join("\n")}
          </code>
        </pre>,
      );
      continue;
    }

    if (i + 1 < lines.length && line.includes("|") && isDividerRow(lines[i + 1])) {
      const headers = splitCells(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitCells(lines[i++]));
      }
      blocks.push(
        <div className="my-3 overflow-x-auto" key={`tbl-${i}`}>
          <table>
            <thead>
              <tr>
                {headers.map((cell, ci) => (
                  <th key={ci}>{renderInline(cell, `th-${i}-${ci}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, ri) => (
                <tr key={ri}>
                  {headers.map((_, ci) => (
                    <td key={ci}>{renderInline(row[ci] ?? "", `td-${i}-${ri}-${ci}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    const heading = line.match(/^\s*(#{1,4})\s+(.+)$/);
    if (heading) {
      const Tag = `h${heading[1].length}` as "h1" | "h2" | "h3" | "h4";
      blocks.push(<Tag key={`h-${i}`}>{renderInline(heading[2], `h-${i}`)}</Tag>);
      i += 1;
      continue;
    }

    if (/^\s*>/.test(line)) {
      const quoteLines: string[] = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) {
        quoteLines.push(lines[i++].replace(/^\s*>\s?/, ""));
      }
      blocks.push(
        <blockquote key={`q-${i}`}>
          {quoteLines.map((q, qi) => (
            <p key={qi}>{renderInline(q, `q-${i}-${qi}`)}</p>
          ))}
        </blockquote>,
      );
      continue;
    }

    const listMatch = line.match(/^\s*(?:([-*])|(\d+)[.)])\s+(.+)$/);
    if (listMatch) {
      const ordered = Boolean(listMatch[2]);
      const items: string[] = [];
      while (i < lines.length) {
        const item = lines[i].match(/^\s*(?:([-*])|(\d+)[.)])\s+(.+)$/);
        if (!item || Boolean(item[2]) !== ordered) break;
        items.push(item[3]);
        i += 1;
      }
      const Tag = ordered ? "ol" : "ul";
      blocks.push(
        <Tag key={`l-${i}`}>
          {items.map((item, li) => (
            <li key={li}>{renderInline(item, `l-${i}-${li}`)}</li>
          ))}
        </Tag>,
      );
      continue;
    }

    const paraLines: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^\s*(?:#{1,4}\s|```|>|(?:[-*]|\d+[.)])\s)/.test(lines[i]) &&
      !(i + 1 < lines.length && lines[i].includes("|") && isDividerRow(lines[i + 1]))
    ) {
      paraLines.push(lines[i++]);
    }
    if (!paraLines.length) {
      i += 1;
      continue;
    }
    blocks.push(<p key={`p-${i}`}>{renderInline(paraLines.join(" "), `p-${i}`)}</p>);
  }

  return <div className={`md-prose ${className}`}>{blocks}</div>;
}
