from contextlib import nullcontext
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pymupdf
import pytest

from app.providers.pdf_renderer import (
    compute_compression_plan,
    generate_print_signature,
    render_resume_pdf,
    verify_print_signature,
)


def test_print_signature_expires_at_the_expiry_boundary() -> None:
    resume_id = "94f17e45-e12e-4c31-9650-32491174bf13"
    now = 1_800_000_000
    token = generate_print_signature(resume_id, now=now)

    assert verify_print_signature(resume_id, token, now=now + 59)
    assert not verify_print_signature(resume_id, token, now=now + 60)


def test_print_signature_rejects_malformed_and_resume_swapped_tokens() -> None:
    resume_id = "94f17e45-e12e-4c31-9650-32491174bf13"
    token = generate_print_signature(resume_id, now=1_800_000_000)

    assert not verify_print_signature(resume_id, "not-a-signature", now=1_800_000_001)
    assert not verify_print_signature("not-the-signed-resume", token, now=1_800_000_001)


def test_compression_plan_has_readable_floor_and_page_fallback() -> None:
    assert compute_compression_plan(1122).steps == ()
    assert compute_compression_plan(2019).pages == 1
    assert compute_compression_plan(2020).pages == 2


@pytest.mark.parametrize("compress", [False, True])
async def test_render_counts_printed_pages_instead_of_continuous_height(monkeypatch, compress):
    # The continuous layout fits two sheets, but per-page padding and line
    # breaks can move the last lines onto a third sheet during printing.
    with pymupdf.open() as document:
        for n in range(3):
            document.new_page().insert_text((60, 60), f"Page {n + 1}")
        rendered = document.tobytes()

    page = AsyncMock()
    page.locator = MagicMock(return_value=AsyncMock())
    page.locator.return_value.evaluate.return_value = 2220
    page.pdf.return_value = rendered
    playwright = AsyncMock()
    browser = playwright.chromium.launch.return_value
    browser.new_page.return_value = page
    monkeypatch.setattr("playwright.async_api.async_playwright", lambda: nullcontext(playwright))

    result = await render_resume_pdf(uuid4(), style_config={"smart_one_page": compress})

    assert result == (rendered, 3)
    browser.close.assert_awaited_once()
