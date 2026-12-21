"use client";

import { useState, type FormEvent } from "react";
import { ChevronDown, Link2, Pencil, Plus, Scale, Trash2 } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import { ApiError } from "@/lib/api";
import type { ApplicationBoard, OfferItem, OfferWeights } from "@/lib/types";
import {
  ConfirmRemoval,
  save,
  stageName,
  Status,
  useAction,
  useResource,
} from "@/components/career/workflow";
import css from "@/components/career/career.module.css";
import styles from "./offers.module.css";

type Offer = OfferItem & {
  rank?: number;
  application_id: string | null;
  updated_at: string;
};
type Options = { items: Offer[]; weights: OfferWeights };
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

function OfferForm({
  offer,
  close,
  saved,
}: {
  offer?: Offer;
  close: (stale: boolean) => void;
  saved: () => void;
}) {
  const action = useAction();
  const board = useResource<ApplicationBoard>("/applications/board");
  const cards = board.data?.columns?.flatMap((column) => column.items) ?? [];
  const [application, setApplication] = useState(offer?.application_id ?? "");
  const [company, setCompany] = useState(offer?.company ?? "");
  const [role, setRole] = useState(offer?.role ?? "");
  const [stale, setStale] = useState(false);
  const linked = cards.find((card) => card.id === application);

  function link(id: string) {
    setApplication(id);
    const next = cards.find((card) => card.id === id);
    if (!next) return;
    if (!company.trim() || (!offer && company === linked?.company)) setCompany(next.company);
    if (!role.trim() || (!offer && role === linked?.title)) setRole(next.title);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (stale) return;
    const data = new FormData(event.currentTarget);
    const payload = {
      company: company.trim(),
      role: role.trim(),
      city: String(data.get("city")).trim(),
      notes: String(data.get("notes")).trim(),
      application_id: application || null,
      ...Object.fromEntries(money.map(([key]) => [key, Number(data.get(key))])),
      ...Object.fromEntries(scores.map((key) => [key + "_score", Number(data.get(key + "_score"))])),
    };
    void action.run(async () => {
      if (!payload.company || !payload.role) throw new Error("请填写公司与职位名称");
      if (payload.company.length > 100 || payload.role.length > 100) {
        throw new Error("请将公司与职位名称分别缩短至 100 字以内");
      }
      if (offer) {
        try {
          await save("/offers/" + offer.id, "PATCH", {
            ...payload,
            expected_updated_at: offer.updated_at,
          });
        } catch (error) {
          if (error instanceof ApiError && error.status === 409) setStale(true);
          throw error;
        }
      } else {
        await save("/offers", "POST", payload);
      }
      saved();
    });
  }
  return (
    <Dialog
      title={offer ? "编辑 Offer" : "录入 Offer"}
      onClose={() => !action.busy && close(stale)}
      wide
    >
      <form onSubmit={submit}>
        <fieldset className="stack" disabled={action.busy}>
          <div className={css.grid}>
            <label className="field">
              关联投递
              <select
                name="application_id"
                data-initial-focus
                value={application}
                onChange={(event) => link(event.target.value)}
              >
                <option value="">不关联投递</option>
                {application && !linked && <option value={application}>保留原投递关联</option>}
                {board.pending && <option disabled>正在加载投递…</option>}
                {board.data && !cards.length && <option disabled>看板暂无投递</option>}
                {cards.map((card) => (
                  <option key={card.id} value={card.id}>
                    {card.company} · {card.title}（{stageName(card.stage)}）
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              公司
              <input
                required
                name="company"
                maxLength={100}
                value={company}
                onChange={(event) => setCompany(event.target.value)}
              />
            </label>
            <label className="field">
              职位
              <input
                required
                name="role"
                maxLength={100}
                value={role}
                onChange={(event) => setRole(event.target.value)}
              />
            </label>
            <label className="field">
              城市
              <input name="city" maxLength={40} defaultValue={offer?.city} />
            </label>
          </div>
          {board.error && <Notice retry={board.reload}>{board.error}</Notice>}
          <div className={styles.numbers}>
            {money.map(([key, title, min, max, value]) => (
              <label className="field" key={key}>
                {title}
                <input
                  required
                  name={key}
                  type="number"
                  min={min}
                  max={max}
                  step="any"
                  defaultValue={offer?.[key] ?? value}
                />
              </label>
            ))}
          </div>
          <p className="muted">给下列四项各打 0 到 100 分，分数越高表示越满意。</p>
          <div className={styles.numbers}>
            {scores.map((key) => (
              <label className="field" key={key}>
                {weights[key]}
                <input
                  required
                  name={key + "_score"}
                  type="number"
                  min="0"
                  max="100"
                  defaultValue={offer?.[`${key}_score`] ?? 75}
                />
              </label>
            ))}
          </div>
          <label className="field">
            备注
            <textarea
              name="notes"
              rows={2}
              maxLength={500}
              defaultValue={offer?.notes}
              placeholder="绩效、股权归属或福利"
            />
          </label>
          {action.error && <Notice>{action.error}</Notice>}
          {stale ? (
            <button type="button" className="button secondary" onClick={() => close(true)}>
              放弃修改并查看最新记录
            </button>
          ) : (
            <button className="button" disabled={action.busy}>
              {action.busy ? "正在保存…" : "保存 Offer"}
            </button>
          )}
        </fieldset>
      </form>
    </Dialog>
  );
}

export default function OffersPage() {
  const offers = useResource<Options>("/offers");
  const [editor, setEditor] = useState<{ offer?: Offer }>();
  const [removed, setRemoved] = useState<OfferItem>();
  const [draft, setDraft] = useState<OfferWeights>();
  const [priority, setPriority] = useState("");
  const [advice, setAdvice] = useState<Advice>();
  const [status, setStatus] = useState("");
  const action = useAction();
  const choices = draft ?? offers.data?.weights;
  const items = offers.data?.items ?? [];
  const ranks = items.map((item, i) => item.rank ?? i + 1);
  const busy = action.busy || offers.pending;
  const total = choices ? Object.values(choices).reduce((a, b) => a + b, 0) : 0;
  function refresh(message: string) {
    action.clear();
    setStatus(message);
    setAdvice(undefined);
    offers.reload();
    setEditor(undefined);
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
        <button className="button" disabled={action.busy} onClick={() => setEditor({})}>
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
          <button className="button secondary" disabled={busy} onClick={loadExamples}>
            保存两份示例
          </button>
        </div>
      )}
      {choices && items.length > 0 && (
        <div className={css.offers}>
          <section className="panel stack" aria-busy={offers.pending}>
            <div className="row between">
              <h2>综合排序</h2>
              <small className="muted">按已保存的权重计算</small>
            </div>
            {items.map((item, i) => (
              <details key={item.id} className={css.offer} open={i === 0}>
                <summary className={styles.summary}>
                  <span className={styles.rank} data-leader={ranks[i] === 1}>
                    <span>{ranks[i]}</span>
                    {(ranks[i] === ranks[i - 1] || ranks[i] === ranks[i + 1]) && <span>并列</span>}
                  </span>
                  <span className={styles.position}>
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
                  <ChevronDown className={styles.chevron} size={16} aria-hidden />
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
                  <div className="between">
                    {item.application_id && (
                      <span className="badge">
                        <Link2 size={14} />
                        已关联投递
                      </span>
                    )}
                    <div className="row">
                      <button
                        className="button secondary"
                        disabled={busy}
                        onClick={() => setEditor({ offer: item })}
                      >
                        <Pencil size={15} />
                        编辑 Offer
                      </button>
                      <button
                        className="button ghost"
                        disabled={busy}
                        onClick={() => setRemoved(item)}
                      >
                        <Trash2 size={15} />
                        删除 Offer
                      </button>
                    </div>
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
                  disabled={busy}
                  onClick={() => {
                    setDraft(undefined);
                    setAdvice(undefined);
                    setStatus("");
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
                  disabled={busy}
                  value={choices[key]}
                  min="0"
                  max="100"
                  onChange={(e) => {
                    const next = { ...choices, [key]: Number(e.target.value) };
                    const unchanged = keys.every((k) => next[k] === offers.data?.weights[k]);
                    setDraft(unchanged ? undefined : next);
                    setAdvice(undefined);
                    setStatus("");
                    action.clear();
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
              disabled={!draft || !total || busy}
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
              disabled={busy || !total || items.length < 2}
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
                {draft && <p>分析使用未保存的权重，综合排序仍按已保存的权重计算。</p>}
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
      {editor && (
        <OfferForm
          offer={editor.offer}
          close={(stale) => (stale ? refresh("") : setEditor(undefined))}
          saved={() => refresh(editor.offer ? "已更新 Offer" : "已录入 Offer")}
        />
      )}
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
