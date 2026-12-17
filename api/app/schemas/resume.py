from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator

TEMPLATE_IDS = (
    "atelier-clean",
    "swiss-editorial",
    "pine-banner",
    "compact-tech",
    "executive-split",
    "academic-minimal",
)

ResumeTemplateId = Literal[
    "atelier-clean",
    "swiss-editorial",
    "pine-banner",
    "compact-tech",
    "executive-split",
    "academic-minimal",
]
ResumeSectionId = Literal["education", "internships", "projects", "skills", "awards"]
ShortText = Annotated[str, Field(max_length=240)]
ItemId = Annotated[str, Field(min_length=1, max_length=64)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResumeLink(StrictModel):
    label: ShortText = ""
    url: Annotated[str, Field(max_length=2048)] = ""

    @field_validator("url")
    @classmethod
    def require_http_url_when_present(cls, value: str) -> str:
        if value:
            AnyHttpUrl(value)
        return value


class ResumeBasics(StrictModel):
    name: Annotated[str, Field(max_length=80)] = ""
    headline: Annotated[str, Field(max_length=160)] = ""
    phone: Annotated[str, Field(max_length=40)] = ""
    email: Annotated[str, Field(max_length=254)] = ""
    city: Annotated[str, Field(max_length=80)] = ""
    links: list[ResumeLink] = Field(default_factory=list, max_length=8)
    avatar_url: Annotated[str, Field(max_length=2048)] | None = None


class EducationEntry(StrictModel):
    id: ItemId
    school: ShortText = ""
    degree: ShortText = ""
    start_date: Annotated[str, Field(max_length=32)] = ""
    end_date: Annotated[str, Field(max_length=32)] = ""
    gpa: ShortText = ""
    highlights: list[ShortText] = Field(default_factory=list, max_length=12)


class ResumeBullet(StrictModel):
    id: ItemId
    text: Annotated[str, Field(max_length=1600)] = ""


class InternshipEntry(StrictModel):
    id: ItemId
    company: ShortText = ""
    role: ShortText = ""
    start_date: Annotated[str, Field(max_length=32)] = ""
    end_date: Annotated[str, Field(max_length=32)] = ""
    city: ShortText = ""
    bullets: list[ResumeBullet] = Field(default_factory=list, max_length=20)


class ProjectEntry(StrictModel):
    id: ItemId
    name: ShortText = ""
    role: ShortText = ""
    start_date: Annotated[str, Field(max_length=32)] = ""
    end_date: Annotated[str, Field(max_length=32)] = ""
    tech_stack: list[ShortText] = Field(default_factory=list, max_length=30)
    bullets: list[ResumeBullet] = Field(default_factory=list, max_length=20)


class SkillEntry(StrictModel):
    id: ItemId
    category: ShortText = ""
    items: Annotated[str, Field(max_length=1000)] = ""


class AwardEntry(StrictModel):
    id: ItemId
    title: ShortText = ""
    date: Annotated[str, Field(max_length=32)] = ""
    detail: Annotated[str, Field(max_length=500)] = ""


class ResumeContent(StrictModel):
    basics: ResumeBasics = Field(default_factory=ResumeBasics)
    section_order: list[ResumeSectionId] = Field(
        default_factory=lambda: ["education", "internships", "projects", "skills", "awards"],
        min_length=5,
        max_length=5,
    )
    education: list[EducationEntry] = Field(default_factory=list, max_length=30)
    internships: list[InternshipEntry] = Field(default_factory=list, max_length=30)
    projects: list[ProjectEntry] = Field(default_factory=list, max_length=30)
    skills: list[SkillEntry] = Field(default_factory=list, max_length=30)
    awards: list[AwardEntry] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def section_order_is_permutation(self) -> ResumeContent:
        if set(self.section_order) != {"education", "internships", "projects", "skills", "awards"}:
            raise ValueError("section_order must contain each resume section exactly once")
        return self


class ResumeStyleConfig(StrictModel):
    font_family: Literal["noto-sans", "noto-serif"] = "noto-sans"
    font_size_pt: float = Field(default=10.0, ge=8.8, le=14.0)
    line_height: float = Field(default=1.42, ge=1.15, le=1.8)
    page_margin_mm: int = Field(default=14, ge=8, le=24)
    accent_color: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] = "#0F3D3E"
    smart_one_page: bool = True


class ResumeCreateBody(StrictModel):
    title: Annotated[str, Field(min_length=1, max_length=120)] = "我的简历"
    template_id: ResumeTemplateId = "atelier-clean"
    target_job_id: UUID | None = None
    content_json: ResumeContent = Field(default_factory=ResumeContent)
    style_config: ResumeStyleConfig = Field(default_factory=ResumeStyleConfig)


class ResumeEditPrecondition(StrictModel):
    expected_version: int | None = Field(
        default=None,
        ge=1,
        strict=True,
        description="编辑所依据的简历版本号，仅允许在首次保存时省略。",
    )


class ResumePatchBody(ResumeEditPrecondition):
    title: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    template_id: ResumeTemplateId | None = None
    target_job_id: UUID | None = None
    content_json: ResumeContent | None = None
    style_config: ResumeStyleConfig | None = None
