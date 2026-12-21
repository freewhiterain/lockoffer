"""Keep a confirmed application document independent of subsequent edits."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.responses import APIError
from app.models import Application, Resume, ResumeRevision
from app.services.resume_revisions import make_revision, restore_revision


async def bind_application_resume(
    db: AsyncSession,
    *,
    application: Application,
    resume_id: UUID | None,
    expected_version: int | None,
) -> None:
    if resume_id is None:
        application.resume_id = application.resume_revision_id = None
        return

    # Editors use the same row lock. Check the version and fix its revision in
    # one transaction, including for legacy resumes with no revision history.
    resume = await db.scalar(
        select(Resume)
        .where(Resume.id == resume_id, Resume.user_id == application.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if resume is None:
        raise APIError(404, 40401, "所选简历不存在")
    if expected_version is None and application.resume_id == resume_id:
        # Older clients submit the same resume ID on every follow-up, even
        # when the version originally used for this application is unknown.
        return
    if expected_version is not None and resume.version != expected_version:
        raise APIError(
            409,
            40902,
            "简历已更新，请刷新后重新确认投递版本",
            data={"expected_version": expected_version, "current_version": resume.version},
        )
    revision_id = await db.scalar(
        select(ResumeRevision.id)
        .where(ResumeRevision.resume_id == resume.id, ResumeRevision.version == resume.version)
        .order_by(ResumeRevision.created_at.desc(), ResumeRevision.id)
        .limit(1)
    )
    if revision_id is None:
        revision = make_revision(resume, "关联投递时保存当前版本")
        db.add(revision)
        await db.flush()
        revision_id = revision.id
    application.resume_id = resume.id
    application.resume_revision_id = revision_id


async def load_application_resume(
    db: AsyncSession, *, application: Application, user_id: UUID
) -> Resume | None:
    """Return a separate document. Never restore a revision onto the live ORM row."""
    if (
        application.user_id != user_id
        or application.resume_revision_id is None
        or application.resume_id is None
    ):
        return None
    revision = await db.scalar(
        select(ResumeRevision)
        .join(Resume, Resume.id == ResumeRevision.resume_id)
        .where(
            ResumeRevision.id == application.resume_revision_id,
            Resume.id == application.resume_id,
            Resume.user_id == user_id,
        )
    )
    if revision is None:
        return None
    document = Resume(id=revision.resume_id, user_id=user_id, version=revision.version)
    restore_revision(document, revision)
    return document


async def lock_current_binding(db: AsyncSession, application: Application) -> None:
    """Recheck the binding after generation without overwriting the original ORM snapshot."""
    binding = (
        await db.execute(
            select(Application.job_id, Application.resume_id, Application.resume_revision_id)
            .where(Application.id == application.id, Application.user_id == application.user_id)
            .with_for_update()
        )
    ).one_or_none()
    if binding is None:
        raise APIError(404, 40401, "投递记录不存在")
    if binding != (application.job_id, application.resume_id, application.resume_revision_id):
        raise APIError(409, 40902, "生成期间投递关联已变化，请刷新后重新生成")
