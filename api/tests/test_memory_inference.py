from app.services.memory_engine.quotes import verify_quote
from app.services.memory_engine.taxonomy import TAXONOMY, normalize_topic


def test_taxonomy_normalization_and_dirty_node_blocking() -> None:
    topic = normalize_topic("RDB 和 AOF")

    assert topic is not None
    assert topic.topic_key == "redis.persistence"
    assert len(TAXONOMY) >= 150
    assert normalize_topic("好公司") is None
    assert normalize_topic("大厂") is None
    assert normalize_topic("工作经验") is None
    assert normalize_topic("综合素质") is None


def test_verify_quote_exact_and_fuzzy_asr() -> None:
    source = "项目里通过 Redis AOF 重写降低写放大，确保高峰期服务稳定。"

    assert verify_quote("通过 Redis AOF 重写降低写放大", source)
    assert verify_quote("通过 Redis AOF 重写降低写放长", source)
    assert not verify_quote("独立设计了全球金融交易核心系统", source)
    assert not verify_quote("短", source)
