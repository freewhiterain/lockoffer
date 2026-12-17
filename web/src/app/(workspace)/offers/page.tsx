"use client";

import { useState, type FormEvent } from "react";
import { Plus, Scale, Trash2 } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import type { OfferItem, OfferWeights } from "@/lib/types";
import { ConfirmRemoval, save, Status, useAction, useResource } from "@/components/career/workflow";
import css from "@/components/career/career.module.css";

type Options = { items: OfferItem[]; weights: OfferWeights };
type Advice = {
  recommended_company: string;
  summary: string;
  tradeoffs: string[];
  negotiation_tips: string[];
  used_fallback: boolean;
};
const weights = {
  compensation: "首年总包",
  growth: "成长空间",
  wlb: "工作节奏",
  team: "团队氛围",
  brand: "平台影响",
};
const keys = Object.keys(weights) as (keyof OfferWeights)[];
const scores = ["growth", "wlb", "team", "brand"] as const;
const money = [
  ["base_monthly_k", "月薪（千元）", 0, 500, undefined],
  ["months", "薪资月数", 12, 30, 12],
  ["sign_on_k", "签字费（千元）", 0, 2000, 0],
  ["equity_annual_k", "年化股票（千元）", 0, 5000, 0],
] as const;
const samples = [
  {
    company: "晴川科技（示例）",
    role: "客户端开发",
    city: "上海",
    base_monthly_k: 25,
    months: 14,
    growth_score: 85,
    wlb_score: 85,
  },
  {
    company: "新枝网络（示例）",
    role: "客户端开发",
    city: "杭州",
    base_monthly_k: 28,
    months: 15,
    growth_score: 87,
    wlb_score: 62,
  },
];
function yuan(value: number) {
  return (value / 10).toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + " 万";
}

function OfferForm({ close, added }: { close: () => void; added: () => void }) {
  const action = useAction();
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const payload = Object.fromEntries(
      [...data].map(([key, val]) => [
        key,
        ["company", "role", "city", "notes"].includes(key) ? String(val).trim() : Number(val),
      ]),
    );
    void action.run(async () => {
      if (!payload.company || !payload.role) throw new Error("请填写公司与职位名称");
      await save("/offers", "POST", payload);
      added();
    });
  }
  return (
    <Dialog title="录入 Offer" onClose={() => !action.busy && close()} wide>
      <form className="stack" onSubmit={submit}>
        <div className={css.grid}>
          <label className="field">
            公司
            <input data-initial-focus required name="company" maxLength={100} />
          </label>
          <label className="field">
            职位
            <input required name="role" maxLength={100} />
          </label>
          <label className="field">
            城市
            <input name="city" maxLength={40} />
          </label>
        </div>
        <div className={css.grid}>
          {money.map(([key, title, min, max, value]) => (
            <label className="field" key={key}>
              {title}
              <input
                required
                name={key}
                type="number"
                min={min}
                max={max}
                step="0.1"
                defaultValue={value}
              />
            </label>
          ))}
        </div>
        <p className="muted">给下列四项各打 0 到 100 分，分数越高表示越满意。</p>
        <div className={css.grid}>
          {scores.map((key) => (
            <label className="field" key={key}>
              {weights[key]}
              <input required name={key + "_score"} type="number" min="0" max="100" defaultValue={75} />
            </label>
          ))}
        </div>
        <label className="field">
          备注
          <textarea name="notes" rows={2} maxLength={500} placeholder="绩效、股权归属或福利" />
        </label>
        {action.error && <Notice>{action.error}</Notice>}
        <button className="button" disabled={action.busy}>
          保存 Offer
        </button>
      </form>
    </Dialog>
  );
}

export default function OffersPage() {
  const offers = useResource<Options>("/offers");
  const [adding, setAdding] = useState(false);
  const [removed, setRemoved] = useState<OfferItem>();
  const [draft, setDraft] = useState<OfferWeights>();
  const [priority, setPriority] = useState("");
  const [advice, setAdvice] = useState<Advice>();
  const [status, setStatus] = useState("");
  const action = useAction();
  const choices = draft ?? offers.data?.weights;
  const items = offers.data?.items ?? [];
  const total = choices ? Object.values(choices).reduce((a, b) => a + b, 0) : 0;
  function refresh(message: string) {
    action.clear();
    setStatus(message);
    setAdvice(undefined);
    offers.reload();
    setAdding(false);
    setRemoved(undefined);
  }
  function loadExamples() {
    void action.run(async () => {
      try {
        for (const sample of samples) await save("/offers", "POST", sample);
        setStatus("已保存两份示例，可展开查看薪资和评分明细。");
      } finally {
        offers.reload();
      }
    });
  }
  return (
    <div className="page">
      <header className="heading">
        <h1>Offer 对比</h1>
        <button className="button" disabled={action.busy} onClick={() => setAdding(true)}>
          <Plus size={17} />
          录入 Offer
        </button>
      </header>
      {offers.pending && !offers.data && <Loading />}
      {offers.error && <Notice retry={offers.reload}>{offers.error}</Notice>}
      <Status text={status} />
      {action.error && !items.length && <Notice>{action.error}</Notice>}
      {offers.data && items.length === 0 && (
        <div className={"panel empty " + css.empty}>
          <Scale size={34} />
          <h2>对照两份工作机会</h2>
          <p>比较第一年的总收入、成长空间和工作节奏，也可以先添加两份标注为示例的记录。</p>
          <button
            className="button secondary"
            disabled={action.busy || offers.pending}
            onClick={loadExamples}
          >
            保存两份示例
          </button>
        </div>
      )}
      {choices && items.length > 0 && (
        <div className={css.offers}>
          <section className="panel stack">
            <div className="row between">
              <h2>综合排序</h2>
              <small className="muted">按已保存的权重计算</small>
            </div>
            {items.map((item, i) => (
              <details key={item.id} className={css.offer} open={i === 0}>
                <summary>
                  <span className={css.rank}>{i + 1}</span>
                  <span>
                    <strong>{item.company}</strong>
                    <small>{[item.role, item.city].filter(Boolean).join(" · ")}</small>
                  </span>
                  <strong>
                    {yuan(item.first_year_total_k)}
                    <small>首年总包</small>
                  </strong>
                  <strong>
                    {item.weighted_score}
                    <small>综合分</small>
                  </strong>
                </summary>
                <div className="stack">
                  <div className={css.composition}>
                    <span>
                      年现金 <b>{yuan(item.annual_cash_k)}</b>
                      <small>
                        {item.base_monthly_k} 千元 × {item.months} 月
                      </small>
                    </span>
                    <span>
                      签字费 <b>{yuan(item.sign_on_k)}</b>
                    </span>
                    <span>
                      年化股票 <b>{yuan(item.equity_annual_k)}</b>
                    </span>
                  </div>
                  {scores.map((key) => (
                    <div key={key} className={css.meter}>
                      {weights[key]}
                      <progress max={100} aria-label={weights[key]} value={item[`${key}_score`]} />
                      <b>{item[`${key}_score`]}</b>
                    </div>
                  ))}
                  {item.notes && <p>{item.notes}</p>}
                  <div>
                    <button
                      className="button ghost"
                      disabled={action.busy}
                      onClick={() => setRemoved(item)}
                    >
                      <Trash2 size={15} />
                      删除 Offer
                    </button>
                  </div>
                </div>
              </details>
            ))}
          </section>
          <aside className="panel stack">
            <div className="between">
              <h2>我更看重</h2>
              {draft && (
                <button
                  type="button"
                  className="button ghost"
                  disabled={action.busy}
                  onClick={() => {
                    setDraft(undefined);
                    setAdvice(undefined);
                    action.clear();
                  }}
                >
                  恢复已保存权重
                </button>
              )}
            </div>
            {keys.map((key) => (
              <label key={key} className={css.meter}>
                {weights[key]}
                <input
                  type="range"
                  aria-label={weights[key] + "权重"}
                  disabled={action.busy}
                  value={choices[key]}
                  min="0"
                  max="100"
                  onChange={(e) => {
                    setDraft({ ...choices, [key]: Number(e.target.value) });
                    setAdvice(undefined);
                    setStatus("");
                  }}
                />
                <output>{choices[key]}</output>
              </label>
            ))}
            <p className="muted">
              {total
                ? "按各项占总权重的比例计分，薪资以首年总包最高的一份为满分。"
                : "至少为一个维度设置正权重。"}
            </p>
            <button
              disabled={!draft || !total || action.busy}
              className="button secondary"
              onClick={() =>
                action.run(async () => {
                  await save("/offers/weights", "PUT", choices);
                  setDraft(undefined);
                  refresh("权重已保存，排序已更新");
                })
              }
            >
              保存权重并重新排序
            </button>
            <label className="field">
              还有哪些顾虑？
              <textarea
                disabled={action.busy}
                rows={3}
                value={priority}
                maxLength={400}
                onChange={(e) => {
                  setPriority(e.target.value);
                  setAdvice(undefined);
                }}
                placeholder="例如，通勤最好不超过半小时"
              />
            </label>
            <button
              className="button"
              disabled={action.busy || !total || items.length < 2}
              onClick={() =>
                action.run(async () => {
                  setAdvice(undefined);
                  setStatus("");
                  const result = await save<Advice>("/offers/compare-ai", "POST", {
                    weights: choices,
                    priority_note: priority,
                  });
                  setAdvice(result);
                })
              }
            >
              {items.length < 2 ? "再添加一份即可对比" : action.busy ? "处理中…" : "按当前权重分析取舍"}
            </button>
            {action.error && <Notice>{action.error}</Notice>}
            {advice && (
              <section aria-live="polite" className={css.soft}>
                <span className="badge">{advice.used_fallback ? "规则测算" : "AI 建议"}</span>
                <h3>{advice.recommended_company}</h3>
                <p>{advice.summary}</p>
                {advice.tradeoffs.map((text, i) => (
                  <p key={i}>{text}</p>
                ))}
                <strong>谈薪前确认</strong>
                {advice.negotiation_tips.map((text, i) => (
                  <p key={i}>{text}</p>
                ))}
              </section>
            )}
          </aside>
        </div>
      )}
      {adding && <OfferForm close={() => setAdding(false)} added={() => refresh("已录入 Offer")} />}
      {removed && (
        <ConfirmRemoval
          title={"删除 " + removed.company + " 的 Offer？"}
          detail="删除后将根据剩余记录重新排序。"
          close={() => setRemoved(undefined)}
          remove={async () => {
            await save("/offers/" + removed.id, "DELETE");
            refresh("已删除 Offer");
          }}
        />
      )}
    </div>
  );
}
