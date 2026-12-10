import React from "react";

interface MarkdownContentProps {
  content: string;
  className?: string;
}

function safeHref(value: string): string | null {
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

function inline(content: string, keyPrefix: string): React.ReactNode[] {
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
  const result: React.ReactNode[] = [];
  let cursor = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(content))) {
    if (match.index > cursor) result.push(content.slice(cursor, match.index));
    const token = match[0];
    const key = `${keyPrefix}-${match.index}`;
    if (token.startsWith("**")) result.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    else if (token.startsWith("`")) result.push(<code key={key}>{token.slice(1, -1)}</code>);
    else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      const href = link ? safeHref(link[2].trim()) : null;
      const label = link ? link[1].replace(/`([^`]+)`/g, "$1") : "";
      result.push(href && link
        ? <a href={href} key={key} rel="noopener noreferrer" target="_blank">{label}</a>
        : token);
    }
    cursor = match.index + token.length;
  }
  if (cursor < content.length) result.push(content.slice(cursor));
  return result;
}

function cells(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
}

function isTableDivider(line: string): boolean {
  const values = cells(line);
  return values.length > 0 && values.every((cell) => /^:?-{3,}:?$/.test(cell));
}

export default function MarkdownContent({ content, className }: MarkdownContentProps) {
  const normalized = content
    .replace(/\r\n?/g, "\n")
    .replace(/\[([^\]\[]+)\]\(\s*(https?:\/\/[^)]+?)\s*\)/g, (match, label: string, url: string) => {
      if (label.length > 200) return match;
      const cleanLabel = label
        .replace(/([A-Za-z0-9])\s*\n+\s*([A-Za-z0-9])/g, "$1 $2")
        .replace(/\s*\n+\s*/g, "")
        .trim();
      const cleanUrl = url.replace(/\s+/g, "");
      return `[${cleanLabel}](${cleanUrl})`;
    });
  const lines = normalized.split("\n");
  const blocks: React.ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) { index += 1; continue; }

    const fence = line.match(/^\s*```([^`]*)$/);
    if (fence) {
      index += 1;
      const code: string[] = [];
      while (index < lines.length && !/^\s*```\s*$/.test(lines[index])) code.push(lines[index++]);
      if (index < lines.length) index += 1;
      blocks.push(<pre key={`code-${index}`}><code className={fence[1].trim() ? `language-${fence[1].trim()}` : undefined}>{code.join("\n")}</code></pre>);
      continue;
    }

    if (index + 1 < lines.length && line.includes("|") && isTableDivider(lines[index + 1])) {
      const headers = cells(line);
      index += 2;
      const rows: string[][] = [];
      while (index < lines.length && lines[index].includes("|") && lines[index].trim()) rows.push(cells(lines[index++]));
      blocks.push(<table key={`table-${index}`}><thead><tr>{headers.map((cell, cellIndex) => <th key={cellIndex}>{inline(cell, `th-${index}-${cellIndex}`)}</th>)}</tr></thead><tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>{headers.map((_, cellIndex) => <td key={cellIndex}>{inline(row[cellIndex] ?? "", `td-${index}-${rowIndex}-${cellIndex}`)}</td>)}</tr>)}</tbody></table>);
      continue;
    }

    const heading = line.match(/^\s*(#{1,4})\s+(.+)$/);
    if (heading) {
      const Tag = `h${heading[1].length}` as "h1" | "h2" | "h3" | "h4";
      blocks.push(<Tag key={`heading-${index}`}>{inline(heading[2], `heading-${index}`)}</Tag>);
      index += 1;
      continue;
    }

    if (/^\s*>/.test(line)) {
      const quote: string[] = [];
      while (index < lines.length && /^\s*>/.test(lines[index])) quote.push(lines[index++].replace(/^\s*>\s?/, ""));
      blocks.push(<blockquote key={`quote-${index}`}>{quote.map((text, lineIndex) => <p key={lineIndex}>{inline(text, `quote-${index}-${lineIndex}`)}</p>)}</blockquote>);
      continue;
    }

    const listMatch = line.match(/^\s*(?:([-*])|(\d+)[.)])\s+(.+)$/);
    if (listMatch) {
      const ordered = Boolean(listMatch[2]);
      const items: string[] = [];
      while (index < lines.length) {
        const item = lines[index].match(/^\s*(?:([-*])|(\d+)[.)])\s+(.+)$/);
        if (!item || Boolean(item[2]) !== ordered) break;
        items.push(item[3]);
        index += 1;
      }
      const Tag = ordered ? "ol" : "ul";
      blocks.push(<Tag key={`list-${index}`}>{items.map((item, itemIndex) => <li key={itemIndex}>{inline(item, `list-${index}-${itemIndex}`)}</li>)}</Tag>);
      continue;
    }

    const paragraph: string[] = [];
    while (index < lines.length && lines[index].trim() && !/^\s*(?:#{1,4}\s|```|>|(?:[-*]|\d+[.)])\s)/.test(lines[index]) && !(index + 1 < lines.length && lines[index].includes("|") && isTableDivider(lines[index + 1]))) paragraph.push(lines[index++]);
    if (!paragraph.length) { index += 1; continue; }
    blocks.push(<p key={`paragraph-${index}`}>{inline(paragraph.join(" "), `paragraph-${index}`)}</p>);
  }

  return <div className={className ? `md-prose ${className}` : "md-prose"}>{blocks}</div>;
}
