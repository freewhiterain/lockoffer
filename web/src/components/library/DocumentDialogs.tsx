"use client";

import React, { useEffect, useState } from "react";
import { FileUp } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import MarkdownContent from "@/components/ui/MarkdownContent";
import { apiRequest } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import { endpoint, folders, message, type Folder, type Item, type Viewer } from "./catalog";
import css from "./library.module.css";

type Close = { onClose: () => void };
type PreviewData = {
  document?: Item;
  content: string;
  heading_path?: string | null;
  chunk_index?: number;
};

export function ReadDocument({ viewer, onClose }: Close & { viewer: Viewer }) {
  const [fragment, setFragment] = useState(viewer.chunk);
  const [data, setData] = useState<PreviewData>();
  const [failure, setFailure] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const tail = fragment ? "/chunks/" + encodeURIComponent(fragment) : "/preview";
    setFailure("");
    setData(undefined);
    apiRequest<PreviewData>(endpoint + "/" + encodeURIComponent(viewer.id) + tail, {
      signal: controller.signal,
    })
      .then((result) => {
        if (!controller.signal.aborted) setData(result);
      })
      .catch((error) => {
        if (!controller.signal.aborted) setFailure(message(error));
      });
    return () => controller.abort();
  }, [viewer.id, fragment, attempt]);

  return (
    <Dialog wide title={data?.document?.title ?? viewer.title ?? "资料预览"} onClose={onClose}>
      <div data-initial-focus tabIndex={-1} className={"stack " + css.reader}>
        {viewer.chunk && (
          <div className="row">
            <button
              className="button secondary"
              disabled={!!fragment}
              onClick={() => setFragment(viewer.chunk)}
            >
              匹配片段
            </button>
            <button
              className="button secondary"
              disabled={!fragment}
              onClick={() => setFragment(undefined)}
            >
              全文预览
            </button>
          </div>
        )}
        {failure ? (
          <Notice retry={() => retry((n) => n + 1)}>{failure}</Notice>
        ) : !data ? (
          <Loading />
        ) : (
          <>
            {data.chunk_index != null && (
              <p className="eyebrow">
                片段 {data.chunk_index + 1}　{data.heading_path}
              </p>
            )}
            {data.content ? (
              <MarkdownContent content={data.content} />
            ) : (
              <p className="empty">
                {data.document?.parse_status === "pending"
                  ? "文件仍在解析中，请稍后再打开。"
                  : "暂无可预览的文字。"}
              </p>
            )}
            {!fragment && data.content.length >= 120000 && (
              <p className="muted">预览最多显示前 12 万字。</p>
            )}
          </>
        )}
      </div>
    </Dialog>
  );
}

function validate(file: File) {
  if (!/\.(pdf|docx|md|markdown|txt)$/i.test(file.name))
    return "请选择 PDF、DOCX、Markdown 或 TXT 文件。";
  if (!file.size) return "文件没有内容，请换一份资料。";
  if (file.size > 20 * 1024 * 1024) return "文件大小不能超过 20 MiB。";
  return "";
}

export function Upload({
  initial,
  onClose,
  done,
}: Close & { initial: Folder; done: (item: Item) => void }) {
  const [folder, setFolder] = useState(initial);
  const [file, setFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function upload(event: React.FormEvent) {
    event.preventDefault();
    if (!file || busy || validate(file)) return;
    setBusy(true);
    setError("");
    const form = new FormData();
    form.append("file", file);
    form.append("folder", folder);
    try {
      const result = await apiRequest<{ document: Item }>(endpoint, { method: "POST", body: form });
      done(result.document);
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }
  return (
    <Dialog
      title="上传资料"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <form className="stack" onSubmit={upload}>
        <label className="field">
          保存到我的资料
          <select
            disabled={busy}
            value={folder}
            onChange={(e) => setFolder(e.target.value as Folder)}
          >
            {Object.entries(folders).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className={css.file}>
          <FileUp size={26} />
          选择文件
          <input
            data-initial-focus
            type="file"
            accept=".pdf,.docx,.md,.markdown,.txt"
            disabled={busy}
            aria-required="true"
            onChange={(e) => {
              const next = e.target.files?.[0];
              setFile(next);
              setError(next ? validate(next) : "");
            }}
          />
        </label>
        <p className="muted">
          {file
            ? file.name + " · " + formatBytes(file.size)
            : "支持 PDF、DOCX、Markdown 和 TXT，最大 20 MiB。"}
        </p>
        {error && <Notice>{error}</Notice>}
        <button className="button" disabled={!file || !!validate(file) || busy}>
          {busy ? "正在上传…" : "确认上传"}
        </button>
      </form>
    </Dialog>
  );
}

export function DeleteDocument({ item, onClose, done }: Close & { item: Item; done: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function remove() {
    setBusy(true);
    setError("");
    try {
      await apiRequest(endpoint + "/" + item.id, { method: "DELETE" });
      done();
    } catch (e) {
      setError(message(e));
      setBusy(false);
    }
  }
  return (
    <Dialog
      title="删除资料"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <div className="stack">
        <p className={css.wrap}>
          删除「{item.title}」会同时移除原文件、检索片段和关联的记忆来源。此操作无法撤销。
        </p>
        {error && <Notice>{error}</Notice>}
        <div className="row">
          <button className="button secondary" data-initial-focus disabled={busy} onClick={onClose}>
            取消
          </button>
          <button className="button danger" disabled={busy} onClick={() => void remove()}>
            {busy ? "正在删除…" : "确认删除"}
          </button>
        </div>
      </div>
    </Dialog>
  );
}
