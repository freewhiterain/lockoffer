"""Short-lived reuse of a verified match without storing another copy of the resume."""

import hmac
import json
from time import time

from app.core.config import get_settings
from app.models import JobDescription, Resume, User
from app.schemas.resume_ai import JdMatchOutput, PreviousMatch

LIFETIME_SECONDS = 15 * 60


def issue_proof(
    user: User,
    resume: Resume,
    job: JobDescription,
    result: JdMatchOutput,
    *,
    issued: int | None = None,
) -> str:
    issued = int(time()) if issued is None else issued
    # Bind the validated fields, not the browser's serialization or suggestion IDs.
    payload = [
        "lockoffer:jd-copy:v1",
        issued,
        str(user.id),
        str(resume.id),
        resume.version,
        str(resume.target_job_id),
        str(job.id),
        job.raw_text,
        (user.preferences or {}).get("_llm_config"),
        result.model_dump(mode="json", exclude={"copy_proof"}),
    ]
    data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    digest = hmac.digest(get_settings().secret_key.get_secret_value().encode(), data, "sha256")
    return f"{issued}.{digest.hex()}"


def valid_proof(user: User, resume: Resume, job: JobDescription, result: PreviousMatch) -> bool:
    issued = int(result.copy_proof.split(".")[0])
    return 0 <= time() - issued <= LIFETIME_SECONDS and hmac.compare_digest(
        result.copy_proof, issue_proof(user, resume, job, result, issued=issued)
    )
