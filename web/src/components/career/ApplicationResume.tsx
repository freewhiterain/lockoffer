import Link from "next/link";
import { ArrowUpRight, FileText } from "lucide-react";
import type { ApplicationCard } from "@/lib/types";
import { Dialog, Loading, Notice } from "@/components/kit";
import Preview from "@/components/resumes/Preview";
import type { Revision } from "@/components/resumes/templates";
import { useResource } from "./workflow";
import css from "./career.module.css";

function hasSnapshot(card: ApplicationCard) {
  return !!card.resume_revision_id && card.resume_version != null;
}

export function resumeLabel(card: ApplicationCard, includeDraft = false) {
  const title = card.resume_title || "历史简历";
  if (!hasSnapshot(card)) return title + " · 版本未确认";
  const label = title + " · 固定 v" + card.resume_version;
  const latest = card.latest_resume_version;
  return includeDraft && latest != null && latest !== card.resume_version
    ? label + " · 编辑稿 v" + latest
    : label;
}

export function ApplicationResume({
  card,
  draftVersion = card.latest_resume_version,
  preview,
}: {
  card: ApplicationCard;
  draftVersion?: number | null;
  preview: () => void;
}) {
  if (!card.resume_id) return null;
  return (
    <div className={"row " + css.content}>
      {hasSnapshot(card) ? (
        <button type="button" className="badge" onClick={preview}>
          <FileText size={14} />
          查看投递版 {resumeLabel(card)}
        </button>
      ) : (
        <span className={css.amber}>{resumeLabel(card)}</span>
      )}
      {draftVersion != null && (
        <Link className="badge" href={"/resumes/" + card.resume_id}>
          编辑稿 v{draftVersion}
          <ArrowUpRight size={14} />
        </Link>
      )}
    </div>
  );
}

export function ApplicationResumePreview({
  card,
  close,
}: {
  card: ApplicationCard;
  close: () => void;
}) {
  const history = useResource<Revision[]>("/resumes/" + card.resume_id + "/revisions");
  const snapshot = history.data?.find(
    (item) => item.id === card.resume_revision_id && item.version === card.resume_version,
  );
  return (
    <Dialog wide title={"只读预览 · " + resumeLabel(card)} onClose={close}>
      {history.pending ? (
        <Loading />
      ) : history.error || !snapshot?.content_json ? (
        <Notice retry={history.reload}>
          {history.error || "找不到对应的投递版本，请刷新后重试。"}
        </Notice>
      ) : (
        <>
          {(!snapshot.template_id || !snapshot.style_config) && (
            <p className="muted">此版本未保存完整排版，缺少的样式使用默认设置。</p>
          )}
          <Preview
            paperId={"application-revision-" + snapshot.id}
            content={snapshot.content_json}
            templateId={snapshot.template_id}
            styleConfig={snapshot.style_config}
          />
        </>
      )}
    </Dialog>
  );
}
