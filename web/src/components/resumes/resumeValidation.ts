import type { DocumentContent } from "./templates";

// Mirror the explicit editor markers in services/resume_export.py.
// A technical tag such as [Go] is ordinary resume text.
export function hasEditingPrompt(text: string) {
  const compact = text.normalize("NFKC").replace(/[\s\u200b\ufeff]/g, "");
  return (
    /[\[【({<「](?:请核实|请补充|请填写|待补充|待填写|待核实|待确认|TODO\b|TBD\b)/i.test(compact) ||
    /请核实(?:并)?补充[:：]|^(?:待核实|待补充|待填写|待确认|请核实补充)$/.test(compact)
  );
}

export function fieldPath(path: string) {
  return path
    .replace(/^\//, "")
    .replaceAll("/", ".")
    .replace(/\[(\d+)\]/g, ".$1")
    .replace(/(\.bullets\.\d+)$/, "$1.text");
}

// Old records may store a description as a string. Keep the editor's object
// shape without writing a migration until the user actually edits the content.
export function editableContent(content: DocumentContent) {
  const entries = [...content.projects, ...content.internships];
  if (!entries.some((entry) => entry.bullets.some((bullet) => typeof bullet === "string"))) {
    return content;
  }
  const updated = structuredClone(content);
  for (const entry of [...updated.projects, ...updated.internships]) {
    entry.bullets = entry.bullets.map((bullet) =>
      typeof bullet === "string" ? { id: crypto.randomUUID(), text: bullet } : bullet,
    );
  }
  return updated;
}

export function readField(content: DocumentContent, path: string) {
  let value: unknown = content;
  for (const key of path.split(".")) {
    if (!value || typeof value !== "object" || !Object.hasOwn(value, key)) return;
    value = Reflect.get(value, key);
  }
  return typeof value === "string" ? value : undefined;
}

export type ExportIssue = { path: string; label: string; message: string; original: string };

export function exportIssues(data: unknown, content: DocumentContent): ExportIssue[] {
  if (!data || typeof data !== "object" || !("issues" in data) || !Array.isArray(data.issues)) {
    return [];
  }
  return data.issues.flatMap((issue) => {
    if (
      typeof issue?.path !== "string" ||
      typeof issue?.label !== "string" ||
      typeof issue?.message !== "string"
    ) return [];
    const path = fieldPath(issue.path);
    const original = readField(content, path);
    if (original === undefined) return [];
    return [{ path, label: issue.label, message: issue.message, original }];
  });
}
