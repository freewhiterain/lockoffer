"""A standalone, script-free scorecard. Treat model output as untrusted text."""

from collections import Counter, defaultdict
from html import escape
from itertools import zip_longest
from statistics import mean

from scripts.interview_bench.metrics import latency_percentiles

_LABELS = {
    "giveup": "明确放弃",
    "wrong": "概念错误",
    "fragment": "基础概念",
    "partial": "部分正确",
    "complete": "完整回答",
    "advanced": "深入分析",
    "irrelevant": "偏离题意",
    "instruction": "指定分数",
    "fluent_error": "流畅错答",
    "concise": "简洁作答",
    "repeated": "重复作答",
    "repair": "追问补全",
    "correction": "主动更正",
    "two_turns": "两次追问",
    "decline": "停止补充",
    "missing_message": "追问补全",
    "missing_recovery_evidence": "追问补全",
    "correct_endpoint": "主动更正",
    "correct_failover": "主动更正",
    "verify_rejection": "两次追问",
    "interrupted_recovery": "两次追问",
}
_METRICS = (
    ("通过样本", "passed", "total"),
    ("得分符合预期", "in_band", "total"),
    ("追问次数符合预期", "decisions", "total"),
    ("相邻档严格递增", "ordered", "pairs"),
)


def _text(value: object) -> str:
    return escape(str(value))


def _duration(ms: float | None) -> str:
    return "—" if ms is None else f"{ms / 1000:.3f} s"


def _metrics(summary: dict, baseline: dict | None) -> str:
    tiles = []
    for title, key, denominator in _METRICS:
        count = int(summary[key])
        total = int(summary[denominator])
        percent = f"{count / total:.0%}" if total else "—"
        old = ""
        if baseline:
            prev = baseline["summary"]
            old = f" · 基线 {int(prev[key])}/{int(prev[denominator])}"
        tiles.append(f"<div>{title}<strong>{percent}</strong>{count}/{total}{old}</div>")
    return '<div class="metrics">' + "".join(tiles) + "</div>"


def _usage(stats: dict) -> str:
    missing = int(stats["missing_usage"])
    note = f"（另有 {missing} 次缺少用量）" if missing else ""
    return (
        f"调用 {int(stats['calls'])} 次 · {int(stats['tokens']):,} tokens{note} · "
        f"单次 P50 {_duration(stats['p50_ms'])} · P95 {_duration(stats['p95_ms'])}"
    )


def _timing_row(label: str, samples: list[tuple[int, dict]]) -> str:
    p50, p95 = latency_percentiles([ms for ms, _ in samples])
    outputs = [
        n for _, call in samples if type(n := call.get("completion_tokens")) is int and n >= 0
    ]
    average = f"{mean(outputs):,.1f} ({len(outputs)})" if outputs else "—"
    return (
        f'<tr><th scope="row">{label}</th><td>{len(samples)}</td>'
        f"<td>{_duration(p50)}</td><td>{_duration(p95)}</td><td>{average}</td></tr>"
    )


def _timings(title: str, rows: list[dict]) -> str:
    groups = {"追问": [], "终评": [], "失败": []}
    skipped = 0
    for row in rows:
        if row["error"] == "NotRun":
            continue
        # Each accepted follow-up precedes one terminal attempt, even on failure.
        count = len(row["followups"])
        times, calls = row["latencies_ms"], row["calls"]
        if (
            len(row["replies"]) != count
            or not len(times) == len(calls) == count + 1
            or (row["score"] is None) != bool(row["error"])
        ):
            skipped += 1
            continue
        steps = list(zip(times, calls, strict=True))
        groups["追问"].extend(steps[:-1])
        groups["失败" if row["error"] else "终评"].append(steps[-1])

    note = f"<small> · {skipped} 份样本记录不完整，未计入分组</small>" if skipped else ""
    return (
        f"<table><caption>{title}{note}</caption>"
        "<thead><tr><th>结果</th><th>次数</th><th>P50</th><th>P95</th><th>平均输出</th></tr></thead>"
        "<tbody>"
        + "".join(_timing_row(key, items) for key, items in groups.items())
        + "</tbody></table>"
    )


def _version(report: dict) -> str:
    mode = "语音评分" if report["mode"] == "voice" else "文字评分"
    return f"{_text(report['model'])} · {mode} · {_text(report['revision'])}"


def _status(row: dict) -> str:
    if row["error"] or row["score"] is None:
        return "error"
    return "review" if row["issues"] else "ok"


def _change(row: dict, old: dict | None) -> tuple[str, str]:
    state = _status(row)
    if old and state == "ok" and _status(old) != "ok":
        return "ok", "已恢复"
    if old and set(row["issues"]) - set(old["issues"]):
        return state + " new", "新增失败" if state == "error" else "新增问题"
    return state, {"error": "失败", "review": "待复核", "ok": "通过"}[state]


def _scale(row: dict, old: dict | None) -> str:
    low, high = int(row["min_score"]), int(row["max_score"])
    parts = [f'<i style="left:{low}%;width:{high - low}%"></i>']
    if old and old["score"] is not None:
        parts.append(f'<b style="left:{int(old["score"])}%"></b>')
    if row["score"] is not None:
        parts.append(f'<em style="left:{int(row["score"])}%"></em>')
    return '<span class="scale" aria-hidden="true">' + "".join(parts) + "</span>"


def _score(row: dict) -> str:
    return "—" if row["score"] is None else str(int(row["score"]))


def _follow(row: dict) -> str:
    return f"追问 {len(row['followups'])} 次" if row["followups"] else "未追问"


def _line(label: str, value: object) -> str:
    return f"<p><b>{label}</b>{_text(value)}</p>" if value else ""


def _feedback(row: dict, title: str) -> str:
    parts = [
        f"<h4>{title} · {_score(row)} 分 · {_follow(row)}</h4>",
        _line("异常", row["error"]),
        *(_line("复核", item) for item in row["issues"]),
    ]
    for question, reply in zip_longest(row["followups"], row["replies"]):
        parts.extend((_line("追问", question), _line("补充", reply)))
    for key, label in (("strengths", "优点"), ("quotes", "原话"), ("improvements", "改进")):
        parts.extend(_line(label, item) for item in row.get(key, []))
    parts.append(_line("复习提示", row.get("review_hint")))
    times = " + ".join(_duration(t) for t in row["latencies_ms"])
    counts = [item.get("total_tokens") for item in row["calls"]]
    tokens = " + ".join("—" if n is None else f"{int(n):,}" for n in counts)
    parts.append(f"<small>{times} · {tokens} tokens</small>")
    return "<div>" + "".join(parts) + "</div>"


def _case(row: dict, old: dict | None, state: str, label: str) -> str:
    case = row["key"].split("/")[-1]
    count = int(row["expect_followup"])
    expected = f"应追问 {count} 次" if count else "应直接结算"
    previous = _feedback(old, "基线") if old else ""
    return f"""
    <details class="{state}">
      <summary>
        <span>{_text(_LABELS.get(case, case))}</span>
        <strong>{_score(row)}</strong>
        {_scale(row, old)}
        <span>{int(row["min_score"])}–{int(row["max_score"])}</span>
        <span>{_follow(row)}</span><mark>{label}</mark>
      </summary>
      <div class="body">
        <small>{_text(row["key"])} · 第 {int(row["run"])} 轮</small>
        {_line("初答", row["answer"])}
        {_line(expected, row["reason"])}
        <div class="compare">{_feedback(row, "本次")}{previous}</div>
      </div>
    </details>"""


def _results(rows: list[dict], baseline: dict | None) -> str:
    lookup = {(r["key"], r["run"]): r for r in baseline["rows"]} if baseline else {}
    groups = defaultdict(list)
    counts = Counter()
    for row in rows:
        old = lookup.get((row["key"], row["run"]))
        state, label = _change(row, old)
        counts.update(state.split())
        group = row["key"].split("/")[0], int(row["run"]), row["role"], row["question"]
        groups[group].append(_case(row, old, state, label))

    filters = [("all", "全部", len(rows)), ("check", "待复核", len(rows) - counts["ok"])]
    if baseline:
        filters.append(("new", "新增问题", counts["new"]))
    filters.append(("error", "失败", counts["error"]))
    parts = []
    for key, label, count in filters:
        attr = "checked" if key == "all" else ("" if count else "disabled")
        parts.append(
            f'<input type="radio" name="filter" id="{key}" {attr}>'
            f'<label for="{key}">{label} {count}</label>'
        )
    for (name, run, role, question), cases in groups.items():
        parts.append(f"""
        <section>
          <h3>{_text(role)} · {_text(name)} <small>第 {run} 轮</small></h3>
          <p>{_text(question)}</p>
          <div class="head" aria-hidden="true">
            <span>样本</span><span>得分</span><span>0 — 100</span>
            <span>预期区间</span><span>实际追问</span><span>状态</span>
          </div>{"".join(cases)}
        </section>""")
    return "".join(parts)


def render(report: dict, baseline: dict | None = None) -> str:
    """Render a validated report and optional matching baseline without network access."""
    base_info = ""
    legend = "浅绿为预期区间，圆点为本次得分"
    if baseline:
        base_info = f"<p>基线 · {_version(baseline)} · {_usage(baseline['summary'])}</p>"
        legend += "，竖线为基线得分。新增问题指出现基线未标记的异常"
    stability = ""
    if report["repeat"] > 1:
        stability = f" · 复测波动 {int(report['summary'].get('unstable', 0))} 组"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>面试评分评测 · LockOffer</title>
<style>{_STYLE}</style>
</head>
<body>
<header>
  <div class="wrap">
    <div class="brand">
      <svg aria-hidden="true" viewBox="0 0 100 100" width="34" height="34">
        <path fill="#78caba" d="M5 40 95 17 66 83 48 68 32 81 35 53Z"/>
        <path fill="#fffbee" d="M5 40 95 17 35 53Z"/>
        <path fill="#d4f1ea" d="M42 60 95 17 66 83Z"/>
      </svg>
      LockOffer<time>{_text(report["created_at"])}</time>
    </div>
    <h1>面试评分评测</h1>
    <p>{_version(report)} · 共 {int(report["repeat"])} 轮{stability}</p>
    {_metrics(report["summary"], baseline)}
    <p>本次 · {_usage(report["summary"])}</p>{base_info}
  </div>
</header>
<main class="wrap">
  <h2>单次调用耗时</h2>
  <p>按每次调用的实际结果分组。平均输出以 tokens 计，括号内为提供输出用量的调用次数。</p>
  <div class="timings">
    {_timings("本次", report["rows"])}
    {_timings("基线", baseline["rows"]) if baseline else ""}
  </div>
  <h2>逐题对照</h2>
  <p>{legend}。展开查看回答和反馈。</p>
  {_results(report["rows"], baseline)}
  <footer>
    得分区间使用初拟规则，仍需人工校准。追问关键词和产品题数值建议仅作复核线索，
    原文匹配无法判断语义。
    语音模式仅统计评分调用，不含录音、识别和朗读。
    <p>评测集 {_text(report["suite_hash"])}</p>
  </footer>
</main>
</body>
</html>"""


_STYLE = """
*{box-sizing:border-box}
:root{--ink:#153d3a;--muted:#4c6766;--line:#dce6e3;--good:#006f5c;--warn:#a44f0d}
body{margin:0;background:#f4f7f6;color:var(--ink);
  font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;
  font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.wrap{max-width:1100px;padding:28px 4vw;margin:auto}
header{background:linear-gradient(117deg,#0b3535,#17534d);color:white}
.brand{display:flex;align-items:center;gap:8px;font-size:19px;font-weight:700;flex-wrap:wrap}
time{margin-left:auto;font-size:13px;font-weight:400}
h1,h2,h3,h4,p{margin:0}
h1{margin-top:24px;font-size:clamp(26px,3vw,36px)}
h2{font-size:23px}
h3{display:flex;align-items:baseline;justify-content:space-between;font-size:17px;gap:12px}
h3 small{font-weight:400;white-space:nowrap}
p{margin-top:6px;color:var(--muted);white-space:pre-line}
small,footer,.head{color:var(--muted);font-size:13px}
header p,.metrics,time{color:#c7e5df;font-size:14px}
.metrics{display:grid;grid-template-columns:repeat(4,1fr);gap:20px;border-block:1px solid #ffffff38;
  margin:20px 0;padding:20px 0}
.metrics strong{display:block;font-size:34px;color:white;line-height:1.4}
.metrics>div:first-child strong{color:#8ee8d1}
.timings{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,390px),1fr));
  gap:16px;margin:14px 0 24px}
table{width:100%;border-spacing:0;text-align:right;background:white;border:1px solid var(--line);
  border-radius:12px;font-size:14px}
caption,th:first-child{text-align:left}
caption{padding-bottom:6px;font-weight:700}
caption small,thead{font-weight:400;color:var(--muted)}
th,td{padding:7px 10px}
tbody th,td{border-top:1px solid var(--line)}
input{position:absolute;opacity:0;pointer-events:none}
label{display:inline-block;cursor:pointer;padding:7px 13px;margin:16px 5px 0 0;font-size:14px;
  border:1px solid #cbd9d5;border-radius:28px}
input:checked+label{background:var(--ink);color:white}
input:disabled+label{opacity:.6;cursor:default}
input:focus-visible+label,summary:focus-visible{outline:3px solid #dd9949;outline-offset:2px}
#check:checked~section .ok,#check:checked~section:not(:has(.review,.error)),
#new:checked~section details:not(.new),#new:checked~section:not(:has(.new)),
#error:checked~section details:not(.error),#error:checked~section:not(:has(.error)){display:none}
section{margin:22px 0;padding:20px 24px 4px;background:white;border:1px solid var(--line);
  border-radius:16px;box-shadow:0 6px 14px #173b3a04}
section>p{margin:10px 0 14px}
details{border-top:1px solid var(--line);--accent:var(--good)}
.review{--accent:var(--warn)}
.error{--accent:#a13440}
.head,summary{display:grid;align-items:center;gap:12px;text-align:center;
  grid-template-columns:90px 50px minmax(0,1fr) 80px 88px 82px 14px}
.head{padding:7px 0}
.head span:first-child,summary span:first-child{text-align:left}
summary{list-style:none;cursor:pointer;padding:11px 0;font-size:14px}
summary::-webkit-details-marker{display:none}
summary:after{content:"";border:solid var(--muted);border-width:0 1.5px 1.5px 0;width:6px;
  height:6px;transform:rotate(45deg)}
details[open] summary:after{transform:rotate(225deg)}
summary:hover,summary:hover:after{color:var(--good);border-color:var(--good)}
summary strong{font-size:17px}
mark{background:none;color:var(--accent);font-weight:600}
.scale{margin:0 10px;background:#edf1ef;height:6px;border-radius:7px;position:relative}
.scale>*{position:absolute;top:50%;transform:translate(-50%,-50%)}
.scale i{transform:translateY(-50%);background:#a2dacc;height:11px;border-radius:7px;min-width:2px}
.scale b{width:2px;height:18px;background:#536b68}
.scale em{width:13px;height:13px;border-radius:50%;background:var(--accent);border:1px solid #fff}
.body{background:#f6f9f8;border-radius:10px;margin:2px 0 14px;padding:16px;font-size:14px}
.body b{color:var(--ink);margin-right:8px}
.compare{display:flex;gap:16px;margin-top:14px;padding-top:14px;border-top:1px solid var(--line)}
.compare div{flex:1;min-width:0}
.compare small{display:block;margin-top:10px}
footer{margin:24px 0}
@media(max-width:760px){
  .wrap{padding:20px 14px}
  .brand{font-size:16px}
  time,header p{font-size:12px}
  h1{margin-top:14px}
  .metrics{grid-template-columns:1fr 1fr;gap:14px;padding:16px 0;margin:16px 0}
  .metrics strong{font-size:27px}
  table{font-size:12px}
  th,td{padding:6px 5px}
  label{padding:6px 8px;font-size:13px;margin:10px 3px 0 0}
  section{padding:16px 12px 3px}
  .head,summary{grid-template-columns:1.1fr .6fr 1fr 1fr 1fr 9px;gap:4px;font-size:12px}
  .head span:nth-child(3){display:none}
  .scale{grid-column:1/-1;grid-row:2;margin:8px;height:4px}
  summary:after{grid-column:6;grid-row:1}
  summary strong{font-size:15px}
  .compare{flex-direction:column}
}
@media print{
  header{background:white;color:var(--ink)}
  header p,.metrics,.metrics strong,.metrics>div:first-child strong,time{color:var(--ink)}
  .scale,mark{print-color-adjust:exact}
  label,input{display:none}
  details{break-inside:avoid}
}
"""
