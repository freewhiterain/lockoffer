from app.providers.pdf_renderer import (
    compute_compression_plan,
    generate_print_signature,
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
