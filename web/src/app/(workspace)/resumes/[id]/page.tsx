"use client";

import React, { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Download, Expand, History, Save } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import { Appearance, EditorFields } from "@/components/resumes/EditorFields";
import { Coach, type Selection } from "@/components/resumes/Coach";
import Preview from "@/components/resumes/Preview";
import { ImportButton, importFile, message, post } from "@/components/resumes/ResumeTools";
import {
  exportIssues,
  fieldPath,
  hasEditingPrompt,
  readField,
  type ExportIssue,
} from "@/components/resumes/resumeValidation";
import { useDocument } from "@/components/resumes/useDocument";
import { type DocumentRecord, type Revision } from "@/components/resumes/templates";
import css from "@/components/resumes/editor.module.css";
import { apiBlobRequest, apiRequest, ApiError } from "@/lib/api";
import { formatShortDate } from "@/lib/format";

export default function EditorPage() {
  return (
    <Suspense fallback={<Loading />}>
      <CurrentEditor />
    </Suspense>
  );
}

function CurrentEditor() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  return <Editor key={id} id={id} review={params.get("review") === "1"} />;
}

const tabs = ["内容", "排版", "诊断", "岗位对照"] as const;
function Editor({ id, review }: { id: string; review: boolean }) {
  const router = useRouter();
  const {
    document: draft,
    path,
    dirty,
    saving,
    problem,
    conflict,
    markConflict,
    edit,
    save,
    saved,
    replace,
    reload,
  } = useDocument(id);
  const [tab, setTab] = useState<(typeof tabs)[number]>(review ? "诊断" : "内容");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [issues, setIssues] = useState<ExportIssue[]>([]);
  const [target, setTarget] = useState<{ path: string }>();
  const [preview, setPreview] = useState(false);
  const [history, setHistory] = useState<Revision[]>();
  const [selection, select] = useState<Selection>();
  const [generation, reset] = useState(0);
  const pane = useRef<HTMLDivElement>(null);
  const header = useRef<HTMLElement>(null);

  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (!busy && !conflict && dirty) void save();
      }
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [busy, conflict, dirty, save]);

  if (!draft) return problem ? <Notice retry={() => void reload()}>{problem}</Notice> : <Loading />;

  function focusEditor() {
    pane.current?.focus({ preventScroll: true });
    pane.current?.scrollIntoView?.({ block: "nearest" });
  }
  function locate(path: string) {
    setTab("内容");
    setTarget({ path: fieldPath(path) });
  }
  function clearSession() {
    setIssues([]);
    setTarget(undefined);
    select(undefined);
    reset((n) => n + 1);
    setTab("内容");
  }
  async function run(label: string, action: (current: DocumentRecord) => Promise<void>) {
    if (busy || conflict) return;
    setError("");
    setBusy(label);
    try {
      if ((await save()) && saved.current) await action(saved.current);
      else header.current?.scrollIntoView?.();
    } catch (e) {
      setError(message(e));
      if (e instanceof ApiError && e.status === 409) setHistory(undefined);
      header.current?.scrollIntoView?.();
    } finally {
      setBusy("");
    }
  }
  async function exportPdf(current: DocumentRecord) {
    setIssues([]);
    let data: Blob;
    try {
      data = await apiBlobRequest(path + "/export-pdf", {
        method: "POST",
        body: JSON.stringify({ expected_version: current.version }),
      });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        markConflict(e);
        header.current?.scrollIntoView?.();
        return;
      }
      if (e instanceof ApiError && e.status === 422) {
        const fields = exportIssues(e.data, current.content_json);
        if (fields.length > 0) {
          setIssues(fields);
          header.current?.scrollIntoView?.();
          return;
        }
      }
      throw e;
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(data);
    link.download = current.title + ".pdf";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  const unresolved = issues.filter(({ path, original }) => {
    const text = readField(draft.content_json, path);
    return text !== undefined && (text === original || hasEditingPrompt(text));
  });
  const blocked = !!busy || conflict;
  const paper = {
    content: draft.content_json,
    templateId: draft.template_id,
    styleConfig: draft.style_config,
  };
  const suggestions = draft.pending_suggestions?.length ?? 0;
  const pick = (path: string, text: string) => {
    select({ path, text });
    setTab("诊断");
    setPreview(false);
    requestAnimationFrame(focusEditor);
  };

  return (
    <div className="page">
      <header className="stack" ref={header}>
        <div className="between">
          <div className="row">
            <Link className="icon-button" aria-label="我的简历" href="/resumes">
              <ArrowLeft size={19} />
            </Link>
            <h1>编辑简历</h1>
            <span className="muted" role="status">
              {busy || (saving ? "正在保存…" : dirty ? "未保存" : "已保存")} · v{draft.version}
            </span>
          </div>
          <div className="row">
            <ImportButton
              disabled={blocked}
              onFile={(file) =>
                void run("正在导入", async () => {
                  const next = await importFile(file);
                  router.push("/resumes/" + next.id);
                })
              }
            />
            <button
              className="button ghost"
              disabled={blocked}
              onClick={() =>
                void run("正在读取历史", async () => {
                  setHistory(await apiRequest<Revision[]>(path + "/revisions"));
                })
              }
            >
              <History size={16} />
              版本历史
            </button>
            <button
              className="button secondary"
              disabled={blocked || saving || !dirty}
              onClick={() => void save()}
            >
              <Save size={16} />
              保存
            </button>
            <button
              className="button"
              disabled={blocked}
              onClick={() => void run("正在生成 PDF", exportPdf)}
            >
              <Download size={16} />
              导出 PDF
            </button>
          </div>
        </div>
        {problem && <Notice retry={conflict ? undefined : () => void save()}>{problem}</Notice>}
        {conflict && (
          <div className="row">
            <span>当前草稿仍在本页，可先复制需要保留的内容。</span>
            <button
              className="button secondary"
              disabled={!!busy}
              onClick={async () => {
                if (!window.confirm("重新加载会丢弃本页未保存的修改，继续吗？")) return;
                setBusy("正在重新加载");
                await reload();
                clearSession();
                setBusy("");
              }}
            >
              重新加载最新版本
            </button>
          </div>
        )}
        {error && !history && <Notice>{error}</Notice>}
        {unresolved.length > 0 && (
          <section role="alert" className="panel stack">
            <strong>导出前，请核实以下 {unresolved.length} 处内容</strong>
            {unresolved.map(({ path, label, message }) => (
              <div key={path} className="between">
                <div>
                  <strong>{label}</strong>
                  <p className="muted">{message}</p>
                </div>
                <button
                  className="button secondary"
                  aria-label={"定位修改 " + label}
                  disabled={blocked}
                  onClick={() => locate(path)}
                >
                  定位修改
                </button>
              </div>
            ))}
          </section>
        )}
      </header>
      <div className={css.studio}>
        <div className={"panel stack " + css.pane} tabIndex={-1} ref={pane}>
          <div className="row">
            <input
              className={css.title}
              aria-label="简历标题"
              value={draft.title}
              maxLength={120}
              disabled={!!busy}
              onChange={(e) => edit({ title: e.target.value })}
            />
            <button
              className="icon-button"
              aria-label="放大预览"
              title="放大预览"
              onClick={() => setPreview(true)}
            >
              <Expand size={17} />
            </button>
          </div>
          <div className={css.tabs} role="group" aria-label="简历工具">
            {tabs.map((name) => (
              <button key={name} aria-pressed={tab === name} onClick={() => setTab(name)}>
                {name}
                {name === "诊断" && suggestions > 0 && <small> {suggestions}</small>}
              </button>
            ))}
          </div>
          <fieldset className={css.body} disabled={!!busy}>
            <div hidden={tab !== "内容"}>
              <EditorFields
                draft={draft}
                target={target}
                edit={(changes) => {
                  if (changes.content_json) select(undefined);
                  edit(changes);
                }}
              />
            </div>
            {tab === "排版" && <Appearance draft={draft} edit={edit} />}
            <Coach
              key={generation}
              tab={tab}
              draft={draft}
              path={path}
              selection={selection}
              locate={locate}
              clear={() => select(undefined)}
              showReview={() => {
                setTab("诊断");
                focusEditor();
              }}
              run={run}
              replace={replace}
              conflict={conflict}
            />
          </fieldset>
        </div>
        <section className={css.canvas} aria-label="实时预览">
          <div className="between">
            <p className="muted">点选项目或实习成果，单独改写这句话。</p>
            <button
              className="icon-button"
              title="全屏预览"
              aria-label="全屏预览"
              onClick={() => setPreview(true)}
            >
              <Expand size={17} />
            </button>
          </div>
          <Preview {...paper} selectedBulletPath={selection?.path} onSelectBullet={pick} />
        </section>
      </div>
      {preview && (
        <Dialog wide title="简历预览" onClose={() => setPreview(false)}>
          <div className={css.full}>
            <Preview
              {...paper}
              paperId="large-paper"
              onSelectBullet={pick}
              selectedBulletPath={selection?.path}
            />
          </div>
        </Dialog>
      )}
      {history && (
        <Dialog
          wide
          title="版本历史"
          onClose={() => {
            if (!busy) {
              setHistory(undefined);
              setError("");
            }
          }}
        >
          <div className="stack">
            <p className="muted">恢复会新增一个版本，保留当前关联的岗位。</p>
            {error && <Notice>{error}</Notice>}
            {!history.length && <p>暂无历史版本</p>}
            {history.map((item) => (
              <details className={css.revision} key={item.id}>
                <summary>
                  v{item.version} · {item.change_summary} · {formatShortDate(item.created_at)}
                </summary>
                <div className="between">
                  <strong>{item.title ?? "此版本仅记录了正文"}</strong>
                  <button
                    className="button secondary"
                    disabled={blocked || item.version === draft.version}
                    onClick={() => {
                      if (!window.confirm("确认恢复至 v" + item.version + "？")) return;
                      void run("正在恢复", async (current) => {
                        const restored = await post<DocumentRecord>(
                          path + "/revisions/" + item.id + "/restore",
                          { expected_version: current.version },
                        );
                        replace({ ...restored, pending_suggestions: current.pending_suggestions });
                        clearSession();
                        setHistory(undefined);
                      });
                    }}
                  >
                    {busy || "恢复至 v" + item.version}
                  </button>
                </div>
                <Preview
                  content={item.content_json}
                  paperId={"revision-" + item.id}
                  templateId={item.template_id ?? draft.template_id}
                  styleConfig={item.style_config ?? draft.style_config}
                />
              </details>
            ))}
          </div>
        </Dialog>
      )}
    </div>
  );
}
