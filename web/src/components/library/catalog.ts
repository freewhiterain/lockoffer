export const endpoint = "/library/documents";
export function formatFileType(raw: string) {
  const mime = raw.split(";")[0].trim().toLowerCase();
  const names: Record<string, string> = {
    "text/markdown": "Markdown",
    md: "Markdown",
    "text/plain": "TXT",
    "application/pdf": "PDF",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
      "DOCX",
  };
  return names[mime] ?? mime.split("/").at(-1)?.toUpperCase();
}
export const folders = {
  project: "项目文档",
  interview_exp: "面经",
  notes: "学习笔记",
  jd: "职位描述",
  audio: "录音整理",
};
export const statuses = {
  pending: "解析中",
  indexed: "已索引",
  completed: "已完成",
  failed: "解析失败",
};
export const scopes = {
  private: "我的资料",
  system: "系统知识库",
  all: "全部来源",
};
export type Folder = keyof typeof folders;
export type Scope = keyof typeof scopes;
export type Hit = {
  field: "title" | "heading" | "content";
  excerpt: string;
  start: number;
  end: number;
  chunk_id?: string | null;
  chunk_index?: number | null;
  heading_path?: string | null;
};
export type Item = {
  id: string;
  title: string;
  visibility: "private" | "system";
  folder: Folder;
  file_type: string;
  file_size_bytes: number;
  parse_status: keyof typeof statuses;
  chunk_count: number;
  created_at: string;
  updated_at: string;
  match?: Hit | null;
};
export type Catalog = {
  items: Item[];
  total: number;
  page: number;
  page_size: number;
  folder_counts?: Partial<Record<Folder, number>>;
};
export type Viewer = { id: string; title?: string; chunk?: string };
export function message(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}
