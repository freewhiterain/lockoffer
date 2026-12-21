from app.models import Resume
from app.services.interview_engine.sprint_evidence import extract_resume_metrics


def test_extract_whole_measurements_from_visible_claims_only():
    resume = Resume(
        content_json={
            "basics": {"phone": "13800000000", "headline": "随时到岗，预计 3 天"},
            "projects": [
                {
                    "id": "120人",
                    "name": "月湾",
                    "bullets": [
                        {"id": "7秒", "text": "AOF 演练 10,000 QPS，99.95% 的请求低于 12.5 ms。"},
                        {"text": "服务 2.5 万人，延迟下降 31%，延迟下降 31%。"},
                    ],
                }
            ],
            "internships": [{"bullets": [{"text": "恢复耗时 8 毫秒。"}]}],
            "skills": [{"items": "流量提升 60%"}],
            "metadata": {"notes": "9倍"},
        }
    )
    metrics = extract_resume_metrics(resume)
    assert metrics == ["10,000QPS", "99.95%", "12.5ms", "2.5万人", "31%", "8毫秒", "60%"]


def test_legacy_summary_and_malformed_numbers_never_emit_suffixes():
    resume = Resume(
        content_json={
            "summary": "延时从 100 ms 到 30 ms，非法 1,00 QPS 或 8.2.6 秒。并发 1，000 人。"
        }
    )
    assert extract_resume_metrics(resume) == ["100ms", "30ms", "1,000人"]
    assert not extract_resume_metrics(None)
