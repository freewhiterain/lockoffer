from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class SmokeFailure(RuntimeError):
    pass


class LockOfferSmokeTest:
    def __init__(self, base_url: str, *, use_seeded_job: bool) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_url = f"{self.base_url}/api/v1"
        self.use_seeded_job = use_seeded_job
        self.token = ""

    def request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        expected_status: int | tuple[int, ...] = 200,
        timeout: int = 45,
        pdf: bool = False,
    ) -> tuple[int, str | bytes, dict[str, str]]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        encoded_body = None
        if body is not None:
            encoded_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = Request(
            f"{self.api_url}{path}",
            data=encoded_body,
            headers=headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                status = response.status
                payload = response.read()
                response_headers = {key.lower(): value for key, value in response.headers.items()}
        except HTTPError as error:
            status = error.code
            payload = error.read()
            response_headers = {key.lower(): value for key, value in error.headers.items()}
        except (TimeoutError, URLError, OSError) as error:
            raise SmokeFailure(f"{method} {path} could not reach the service: {error}") from error

        allowed = (expected_status,) if isinstance(expected_status, int) else expected_status
        if status not in allowed:
            detail = payload[:600].decode("utf-8", errors="replace")
            raise SmokeFailure(
                f"{method} {path} returned HTTP {status}, expected {expected_status}: {detail}"
            )
        if pdf:
            if not payload.startswith(b"%PDF-") or len(payload) < 100:
                raise SmokeFailure("Resume export did not return a valid PDF")
            return status, payload, response_headers
        return status, payload.decode("utf-8", errors="replace"), response_headers

    def api(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        expected_status: int = 200,
        expected_code: int = 0,
        allow_cached: bool = False,
        timeout: int = 45,
    ) -> Any:
        status, payload, _ = self.request(
            method,
            path,
            body=body,
            expected_status=(expected_status, 200) if allow_cached else expected_status,
            timeout=timeout,
        )
        try:
            envelope = json.loads(payload)
        except json.JSONDecodeError as error:
            raise SmokeFailure(f"{method} {path} did not return JSON") from error
        if envelope.get("code") != expected_code:
            raise SmokeFailure(
                f"{method} {path} returned application code {envelope.get('code')}, "
                f"expected {expected_code}: {envelope.get('message', '')}"
            )
        data = envelope.get("data")
        if allow_cached and (
            not isinstance(data, dict) or data.get("cached") is not (status == 200)
        ):
            raise SmokeFailure(f"{method} {path} expected cached={status == 200} for HTTP {status}")
        return data

    def wait_until_ready(self, timeout_seconds: int = 180) -> None:
        deadline = time.monotonic() + timeout_seconds
        last_error = "no response"
        while time.monotonic() < deadline:
            try:
                _, page, _ = self.request("GET", "/health", timeout=5)
                health = json.loads(page)
                if health.get("data", {}).get("status") == "healthy":
                    root = Request(self.base_url, headers={"Accept": "text/html"})
                    with urlopen(root, timeout=5) as response:
                        if response.status == 200:
                            print("[ok] Nginx, API health, and web homepage are ready")
                            return
                        last_error = f"homepage returned HTTP {response.status}"
            except (SmokeFailure, HTTPError, URLError, OSError, json.JSONDecodeError) as error:
                last_error = str(error)
            time.sleep(2)
        raise SmokeFailure(f"Stack did not become ready within {timeout_seconds}s: {last_error}")

    def login_demo(self) -> None:
        data = self.api(
            "POST",
            "/auth/login",
            body={"email": "demo@lockoffer.ai", "password": "Demo123456!"},
        )
        self.token = data["access_token"]
        profile = self.api("GET", "/auth/me")
        if profile.get("email") != "demo@lockoffer.ai":
            raise SmokeFailure("Demo account login returned the wrong profile")
        print("[ok] Demo account login")

    def edit_and_export_resume(self) -> str:
        content = {
            "basics": {
                "name": "林知远",
                "headline": "后端研发工程师",
                "phone": "138-0000-2026",
                "email": "demo@lockoffer.ai",
                "city": "上海",
                "links": [],
                "avatar_url": None,
            },
            "section_order": ["education", "internships", "projects", "skills", "awards"],
            "education": [],
            "internships": [],
            "projects": [
                {
                    "id": "smoke-project",
                    "name": "交易缓存稳定性改造",
                    "role": "后端开发",
                    "start_date": "2025.01",
                    "end_date": "2025.06",
                    "tech_stack": ["Python", "Redis"],
                    "bullets": [
                        {
                            "id": "smoke-bullet",
                            "text": "为热点查询增加缓存和回源保护，并通过线上指标验证延迟变化。",
                        }
                    ],
                }
            ],
            "skills": [
                {"id": "smoke-skills", "category": "服务端", "items": "Python、Redis、PostgreSQL"}
            ],
            "awards": [],
        }
        resume = self.api(
            "POST",
            "/resumes",
            expected_status=201,
            body={
                "title": "M9 部署冒烟简历",
                "template_id": "atelier-clean",
                "content_json": content,
            },
        )
        content["basics"]["headline"] = "后端研发工程师（部署验收）"
        updated = self.api(
            "PATCH",
            f"/resumes/{resume['id']}",
            body={"content_json": content},
        )
        if updated["content_json"]["basics"]["headline"] != content["basics"]["headline"]:
            raise SmokeFailure("Resume edit did not persist")
        _, pdf, headers = self.request(
            "POST",
            f"/resumes/{resume['id']}/export-pdf",
            timeout=180,
            pdf=True,
        )
        if headers.get("content-type", "").split(";")[0] != "application/pdf":
            raise SmokeFailure("Resume export did not set the PDF content type")
        print(f"[ok] Resume edit and PDF export ({len(pdf)} bytes)")
        return resume["id"]

    def choose_job(self) -> str:
        if self.use_seeded_job:
            data = self.api("GET", "/jobs?page=1&page_size=50")
            items = data.get("items", [])
            if not items:
                raise SmokeFailure("Demo seed did not create a job for the seeded-job smoke mode")
            job_id = items[0]["id"]
            print("[ok] Reusing a seeded job (JD parsing is skipped in seeded-job mode)")
            return job_id

        data = self.api(
            "POST",
            "/jobs/parse",
            expected_status=201,
            allow_cached=True,
            body={
                "raw_text": (
                    "示例科技招聘后端开发工程师，负责交易服务和缓存稳定性建设；"
                    "要求熟悉 Python、PostgreSQL、Redis，并能使用线上指标验证技术方案。"
                )
            },
            timeout=90,
        )
        if not isinstance(data.get("id"), str) or not data["id"].strip():
            raise SmokeFailure("POST /jobs/parse did not return a job ID")
        print("[ok] JD parsing (cached)" if data["cached"] else "[ok] JD parsing")
        return data["id"]

    def create_application_and_check_schedule(self, job_id: str, resume_id: str) -> str:
        now = datetime.now(UTC)
        window_start = now + timedelta(hours=42)
        window_end = now + timedelta(hours=68)
        query = urlencode({"from": window_start.isoformat(), "to": window_end.isoformat()})
        schedules = self.api("GET", f"/schedules?{query}")
        current = (now + timedelta(hours=48)).replace(second=0, microsecond=0)
        for _ in range(80):
            end = current + timedelta(hours=1)
            if not any(
                event.get("status") == "upcoming"
                and datetime.fromisoformat(event["start_at"].replace("Z", "+00:00")) < end
                and datetime.fromisoformat(event["end_at"].replace("Z", "+00:00")) > current
                for event in schedules
            ):
                break
            current += timedelta(minutes=15)
        else:
            raise SmokeFailure("Could not find a free one-hour interview slot near 48 hours")

        application = self.api(
            "POST",
            "/applications",
            expected_status=201,
            body={
                "job_id": job_id,
                "resume_id": resume_id,
                "stage": "interview_1",
                "deadline_at": current.isoformat(),
            },
        )
        schedule = {
            "application_id": application["id"],
            "title": "M9 冒烟：一面",
            "event_type": "interview",
            "start_at": current.isoformat(),
            "end_at": (current + timedelta(hours=1)).isoformat(),
            "status": "upcoming",
            "force_overlap": False,
        }
        self.api("POST", "/schedules", expected_status=201, body=schedule)
        self.api(
            "POST",
            "/schedules",
            body={**schedule, "title": "M9 冒烟：重复冲突时段"},
            expected_status=409,
            expected_code=40901,
        )
        board = self.api("GET", "/applications/board")
        app_ids = [item["id"] for column in board["columns"] for item in column["items"]]
        if application["id"] not in app_ids:
            raise SmokeFailure("Created application was not visible on the board")
        print("[ok] JD-linked application, schedule creation, and overlap rejection")
        return application["id"]

    def interview_report_retry(self, application_id: str, resume_id: str) -> None:
        created = self.api(
            "POST",
            "/interviews/sessions",
            expected_status=201,
            body={
                "application_id": application_id,
                "resume_id": resume_id,
                "interview_type": "tech_1",
                "mode": "text",
                "total_questions": 1,
                "days_until_interview": 2,
            },
        )
        session_id = created["session"]["id"]
        turn_id = created["turns"][0]["id"]
        answers = ["Redis 用于缓存。", "我会用 Redis 保存数据。", "这次经验比较有限。"]
        completed = False
        for answer in answers:
            _, stream, headers = self.request(
                "POST",
                f"/interviews/sessions/{session_id}/turns/{turn_id}/answer",
                body={"answer_text": answer},
                timeout=60,
            )
            if "text/event-stream" not in headers.get("content-type", ""):
                raise SmokeFailure("Interview answer endpoint did not return an SSE stream")
            if "event: turn_complete" in stream:
                completed = True
                break
            if "event: followup" not in stream:
                raise SmokeFailure("Interview answer stream omitted its expected event")
        if not completed:
            raise SmokeFailure("Interview turn did not complete after its two follow-ups")

        self.api("POST", f"/interviews/sessions/{session_id}/finish")
        report = self.api("GET", f"/interviews/sessions/{session_id}/report")
        if report["session"]["status"] != "completed":
            raise SmokeFailure("Interview report did not show a completed session")
        session = self.api("GET", f"/interviews/sessions/{session_id}")
        turn = session["turns"][0]
        if turn.get("score") is None or turn["score"] >= 75:
            raise SmokeFailure("Smoke answer did not produce a retry-eligible initial score")

        retry = self.api("POST", f"/interviews/turns/{turn_id}/retry/start")
        if not retry.get("retry_question_text"):
            raise SmokeFailure("Retry question was not generated")
        self.api(
            "POST",
            f"/interviews/turns/{turn_id}/retry/submit",
            body={
                "answer_text": (
                    "在一次交易缓存改造中，我先用线上监控确认热点查询集中在库存读取；"
                    "方案采用 Redis 缓存并设置失效与回源保护。上线后比较 P95 延迟与命中率，"
                    "结果是 P95 从 180ms 降到 92ms，同时通过故障演练核对回源限流，"
                    "确保缓存失效时不会把数据库打满。"
                )
            },
        )
        print("[ok] Mock interview, report, and retry answer")

    def dashboard_and_sprint(self, application_id: str) -> None:
        self.api("GET", "/dashboard/overview")
        graph = self.api("GET", "/dashboard/graph")
        if not graph.get("nodes"):
            raise SmokeFailure("Dashboard memory graph did not contain any knowledge nodes")
        pack = self.api("POST", f"/sprint/{application_id}/generate")
        hours = pack["content"].get("hours_until_interview")
        if hours is None or not 0 <= hours <= 72:
            raise SmokeFailure(f"Sprint pack did not target the next 48-hour interview: {hours}")
        fetched = self.api("GET", f"/sprint/{application_id}")
        if fetched["content"]["application_id"] != application_id:
            raise SmokeFailure("Sprint pack reload returned the wrong application")
        print(
            f"[ok] Dashboard memory graph ({len(graph['nodes'])} nodes) and sprint pack ({hours}h)"
        )

    def run(self) -> None:
        self.wait_until_ready()
        self.login_demo()
        resume_id = self.edit_and_export_resume()
        job_id = self.choose_job()
        application_id = self.create_application_and_check_schedule(job_id, resume_id)
        self.interview_report_retry(application_id, resume_id)
        self.dashboard_and_sprint(application_id)
        print("Smoke test passed")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Exercise the deployed LockOffer API through Nginx"
    )
    parser.add_argument("--base-url", default="http://localhost", help="Public Nginx URL")
    parser.add_argument(
        "--use-seeded-job",
        action="store_true",
        help="Use a demo-seeded job instead of calling the configured LLM to parse a JD",
    )
    args = parser.parse_args()
    try:
        LockOfferSmokeTest(args.base_url, use_seeded_job=args.use_seeded_job).run()
    except SmokeFailure as error:
        print(f"Smoke test failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
