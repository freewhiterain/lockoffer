"""Only a short, explicit public job label can leave the service."""

import re
import unicodedata
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


class QuestionDiscovery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_title: str = Field(
        min_length=2, max_length=48, description="公开岗位名称，请勿填写个人信息"
    )
    allow_web: StrictBool = Field(default=False, description="本地缺题时允许向搜索服务发送岗位词")
    limit: int = Field(default=5, ge=1, le=10)

    @field_validator("role_title")
    @classmethod
    def public_role_only(cls, value: str) -> str:
        label = unicodedata.normalize("NFKC", value).strip()
        check = re.sub(
            r"(?<![a-z0-9.])(?:node|vue|next|nuxt|nest|react)\.js(?![a-z0-9.])",
            "framework",
            label,
            flags=re.I,
        )
        if (
            not re.fullmatch(r"[a-zA-Z0-9\u4e00-\u9fff +#().-]{2,48}", label)
            or not re.search(r"[a-zA-Z\u4e00-\u9fff]", label)
            # Apply the existing digit limit across permitted phone separators too.
            or re.search(r"\d{5}", re.sub(r"[\s()+.-]", "", label))
            or re.search(
                r"(?:[a-z0-9-]+\.)+[a-z]{2,}\b|简历|机密|密码|微信|邮箱|电话|"
                r"身份证|联系方式|密钥|https?|token|password",
                check,
                re.I,
            )
        ):
            raise ValueError("请仅填写公开岗位名称")
        return " ".join(label.split())


Feedback = Literal["useful", "irrelevant", "incorrect"]


class CandidateFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feedback: Feedback | None = Field(description="有用、不相关或有误，传 null 撤销")


class CandidateContribution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = Field(description="贡献该题、来源域名和当前评价供汇总审核，可撤回")


class DiscoveredItem(BaseModel):
    source_type: Literal["question_bank", "library_doc", "reviewed_practice", "web"]
    source_id: UUID
    title: str
    question_text: str
    document_id: UUID | None = None
    topic_key: str | None = None
    url: str | None = None
    fetched_at: datetime | None = None
    feedback: Feedback | None = None


class DiscoveryResult(BaseModel):
    role_title: str
    items: list[DiscoveredItem]
    web_status: Literal[
        "covered", "cached", "not_requested", "disabled", "searched", "no_match", "unavailable"
    ]
    note: str
