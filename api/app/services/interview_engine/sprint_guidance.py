"""Turn a practice topic into a short, verifiable rehearsal outline."""

from app.services.memory_engine.taxonomy import TAXONOMY

# Each pair is a decision to explain and a way to check it, never a claim about the applicant.
_PROMPTS = {
    "redis.persistence": (
        "沿着一次写入，比较快照与追加日志各自在什么时候落盘。",
        "假设写入后突然断电，说明会丢哪段数据，再设计一次恢复演练。",
    ),
    "database.index_design": (
        "写一条带筛选和排序的查询，说明联合索引各列的先后顺序。",
        "对照执行计划里的扫描行数和排序方式，再评估写入代价。",
    ),
    "mysql.index": (
        "按查询路径讲清哪些列可以直接读出，什么时候还要回表。",
        "对比两次执行计划，解释哪一步减少了扫描或回表。",
    ),
    "mysql.transaction": (
        "画出两个事务交替读写的顺序，说明各自能看到什么。",
        "换一个隔离级别重跑，指出结果或锁等待在哪一步改变。",
    ),
    "kafka.idempotency": (
        "沿着一条消息说明业务写入和提交消费位点的先后顺序。",
        "在两步之间模拟宕机，检查重复消费与最终写入次数。",
    ),
    "network.tcp": (
        "按时间顺序画出两端发送和确认的报文，标出状态变化。",
        "选一个报文丢失的时刻，说明抓包时怎样验证你的判断。",
    ),
    "beh.project_ownership": (
        "分开讲自己做出的决定和同事负责的环节，说明你们如何交接。",
        "用一次验收或一次复盘说明结果如何被确认。",
    ),
    "beh.conflict": (
        "复述双方的判断依据，说明分歧影响了哪项决定。",
        "说明如何达成共识，最后用什么标准检验决定。",
    ),
    "beh.motivation": (
        "选一项岗位职责，把它和一段真实的学习或工作经历联系起来。",
        "说明希望在前几个月独立完成什么，以及如何衡量进展。",
    ),
}


def outline(key: str, question: str, excerpt: str | None) -> list[str]:
    topic = TAXONOMY[key]
    label = topic.topic_label
    if excerpt:
        start = f"从下方经历中挑一个与{label}相关的动作，交代当时的约束。"
    elif topic.role_category == "behavior":
        start = f"回想一个能说明「{label}」的具体片段，交代你当时的角色。"
    else:
        start = f"先界定题目中「{label}」要解决的问题，明确成立条件。"
    if key in _PROMPTS:
        decision, check = _PROMPTS[key]
    elif any(term in question for term in ("故障", "异常", "排查", "定位", "超时", "失败")):
        decision = "按出现顺序列出症状，先用一条证据排除最可能的原因。"
        check = f"设计一个最小复现，说明如何确认{label}相关的问题已解决。"
    elif any(term in question for term in ("区别", "对比", "选择", "取舍", "优先", "比较")):
        decision = "用相同的约束比较两种做法，明确你的选择和代价。"
        check = "改变一个关键条件，说明在什么情况下你会改选另一个方案。"
    elif topic.technical:
        decision = f"用一个具体输入走一遍{label}的关键步骤，解释中间状态。"
        check = "举一个边界情况，说明预期结果和观察方法。"
    else:
        decision = f"围绕{label}说清你会先做哪件事，依据是什么。"
        check = "给出一个可观察的结果，并说明不符合预期时怎样调整。"
    return [start, decision, check]
