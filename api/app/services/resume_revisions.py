"""Keep the document and its presentation together without changing older revisions."""

from copy import deepcopy
from typing import Any

from app.models import Resume, ResumeRevision

_SNAPSHOT_FORMAT = "resume-document/v1"
_DOCUMENT_FIELDS = ("content_json", "title", "template_id", "style_config")


def make_revision(resume: Resume, summary: str) -> ResumeRevision:
    # Associations (target vacancy, primary flag) belong to the account, not the document.
    document = {key: deepcopy(getattr(resume, key)) for key in _DOCUMENT_FIELDS}
    return ResumeRevision(
        resume_id=resume.id,
        version=resume.version,
        content_json={"format": _SNAPSHOT_FORMAT, **document},
        change_summary=summary,
    )


def _document(revision: ResumeRevision) -> dict[str, Any]:
    snapshot = revision.content_json
    if snapshot.get("format") == _SNAPSHOT_FORMAT:
        return {key: snapshot[key] for key in _DOCUMENT_FIELDS}
    # Old records stored only the content. A restore must keep the current layout.
    return {"content_json": snapshot}


def revision_data(revision: ResumeRevision) -> dict[str, Any]:
    fields = _document(revision)
    return {
        "id": str(revision.id),
        "version": revision.version,
        "restores": list(fields),
        **fields,
        "change_summary": revision.change_summary,
        "created_at": revision.created_at,
    }


def restore_revision(resume: Resume, revision: ResumeRevision) -> None:
    for key, value in _document(revision).items():
        setattr(resume, key, deepcopy(value))
