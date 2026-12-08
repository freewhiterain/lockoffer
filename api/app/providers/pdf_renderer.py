from __future__ import annotations

import hmac
import math
import secrets
import time
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.config import get_settings

A4_TARGET_PX = 1122
PRINT_TOKEN_TTL_SECONDS = 60
COMPRESSION_STEPS: tuple[dict[str, float | int], ...] = (
    {"section_gap_px": 14, "line_height": 1.40, "margin_mm": 13, "font_pt": 10.0},
    {"section_gap_px": 11, "line_height": 1.35, "margin_mm": 12, "font_pt": 9.8},
    {"section_gap_px": 10, "line_height": 1.32, "margin_mm": 11, "font_pt": 9.5},
    {"section_gap_px": 9, "line_height": 1.29, "margin_mm": 10, "font_pt": 9.2},
    {"section_gap_px": 8, "line_height": 1.26, "margin_mm": 9, "font_pt": 8.9},
)


@dataclass(frozen=True)
class CompressionPlan:
    steps: tuple[dict[str, float | int], ...]
    pages: int


def compute_compression_plan(height_px: int | float) -> CompressionPlan:
    if not math.isfinite(height_px) or height_px <= 0:
        raise ValueError("height_px must be a positive finite number")
    if height_px <= A4_TARGET_PX:
        return CompressionPlan(steps=(), pages=1)
    pages = 1 if height_px <= A4_TARGET_PX * 1.8 else max(2, math.ceil(height_px / A4_TARGET_PX))
    return CompressionPlan(steps=COMPRESSION_STEPS, pages=pages)


def generate_print_signature(
    resume_id: str | UUID,
    *,
    now: int | None = None,
    lifetime_seconds: int = PRINT_TOKEN_TTL_SECONDS,
) -> str:
    expires_at = (int(time.time()) if now is None else now) + min(
        max(lifetime_seconds, 1), PRINT_TOKEN_TTL_SECONDS
    )
    payload = f"{resume_id}.{expires_at}"
    secret = get_settings().internal_render_token.get_secret_value().encode("utf-8")
    signature = hmac.new(secret, payload.encode("utf-8"), "sha256").hexdigest()
    return f"{expires_at}.{signature}"


def verify_print_signature(
    resume_id: str | UUID,
    token: str,
    *,
    now: int | None = None,
) -> bool:
    try:
        expiry_text, supplied_signature = token.split(".", maxsplit=1)
        expires_at = int(expiry_text)
    except (AttributeError, TypeError, ValueError):
        return False
    current_time = int(time.time()) if now is None else now
    if expires_at <= current_time or expires_at - current_time > PRINT_TOKEN_TTL_SECONDS:
        return False
    payload = f"{resume_id}.{expires_at}"
    secret = get_settings().internal_render_token.get_secret_value().encode("utf-8")
    expected_signature = hmac.new(secret, payload.encode("utf-8"), "sha256").hexdigest()
    return secrets.compare_digest(supplied_signature, expected_signature)


async def render_resume_pdf(
    resume_id: str | UUID,
    *,
    style_config: dict[str, Any],
) -> tuple[bytes, int]:
    """Render the shared frontend template to A4 using a short-lived print signature."""
    from playwright.async_api import async_playwright

    settings = get_settings()
    signature = generate_print_signature(resume_id)
    base_url = settings.frontend_internal_url.rstrip("/")
    url = f"{base_url}/print/resume/{resume_id}?token={signature}"
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 794, "height": A4_TARGET_PX})
            await page.goto(url, wait_until="networkidle", timeout=45_000)
            await page.evaluate("document.fonts.ready")
            await page.wait_for_selector('[data-resume-ready="true"]', timeout=15_000)
            height = await page.locator("#resume-paper").evaluate("element => element.scrollHeight")
            pages = max(1, math.ceil(height / A4_TARGET_PX))
            if style_config.get("smart_one_page"):
                for step in compute_compression_plan(height).steps:
                    await page.locator("#resume-paper").evaluate(
                        """(element, values) => {
                          for (const t of [document.documentElement, element]) {
                            t.style.setProperty('--resume-gap', `${values.section_gap_px}px`);
                            t.style.setProperty('--resume-line-height', `${values.line_height}`);
                            t.style.setProperty('--resume-margin', `${values.margin_mm}mm`);
                            t.style.setProperty('--resume-font-size', `${values.font_pt}pt`);
                          }
                        }""",
                        step,
                    )
                    height = await page.locator("#resume-paper").evaluate(
                        "element => element.scrollHeight"
                    )
                    if height <= A4_TARGET_PX:
                        break
                pages = 1 if height <= A4_TARGET_PX else max(2, math.ceil(height / A4_TARGET_PX))
            pdf_bytes = await page.pdf(
                format="A4",
                print_background=True,
                margin={"top": "0", "bottom": "0", "left": "0", "right": "0"},
            )
            return pdf_bytes, pages
        finally:
            await browser.close()
