import json
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.response import addinfourl

import pytest


@pytest.fixture
def smoke(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import smoke_test

    monkeypatch.setattr(smoke_test, "urlopen", Mock())
    return smoke_test


def job_response(status, data, *, code=0):
    payload = json.dumps({"code": code, "data": data}).encode()
    return addinfourl(BytesIO(payload), {}, "http://smoke/api/v1/jobs/parse", status)


def test_smoke_parses_the_same_job_on_consecutive_runs(smoke):
    smoke.urlopen.side_effect = [
        job_response(201, {"id": "job-1", "cached": False}),
        job_response(200, {"id": "job-1", "cached": True}),
    ]
    for _ in range(2):
        client = smoke.LockOfferSmokeTest("http://smoke", use_seeded_job=False)
        assert client.choose_job() == "job-1"

    first, second = (call.args[0] for call in smoke.urlopen.call_args_list)
    assert first.full_url == second.full_url == "http://smoke/api/v1/jobs/parse"
    assert first.get_method() == second.get_method() == "POST"
    assert first.data == second.data


@pytest.mark.parametrize(
    ("status", "data", "code"),
    [
        (200, {"id": "job-1"}, 0),
        (200, {"cached": True}, 0),
        (200, {"id": "job-1", "cached": False}, 0),
        (200, {"id": "job-1", "cached": "true"}, 0),
        (201, {"id": "job-1", "cached": True}, 0),
        (202, {"id": "job-1", "cached": True}, 0),
        (200, {"id": "job-1", "cached": True}, 40001),
    ],
)
def test_smoke_rejects_invalid_job_parse_responses(smoke, status, data, code):
    smoke.urlopen.return_value = job_response(status, data, code=code)
    client = smoke.LockOfferSmokeTest("http://smoke", use_seeded_job=False)
    with pytest.raises(smoke.SmokeFailure, match="/jobs/parse"):
        client.choose_job()


def test_smoke_other_creation_endpoints_still_require_201(smoke):
    smoke.urlopen.return_value = job_response(200, {"id": "job-1", "cached": True})
    client = smoke.LockOfferSmokeTest("http://smoke", use_seeded_job=False)
    with pytest.raises(smoke.SmokeFailure, match="HTTP 200"):
        client.api("POST", "/resumes", expected_status=201)
