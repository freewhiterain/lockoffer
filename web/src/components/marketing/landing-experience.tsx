"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";

import { apiRequest } from "@/lib/api";
import { saveAuthSession, type AuthSession } from "@/lib/auth";

const sourceOptions = [
  { label: "真实面试 1.0", reliability: 1, kind: "interview" },
  { label: "模拟面试 0.8", reliability: 0.8, kind: "interview" },
  { label: "简历自述 0.3", reliability: 0.3, kind: "resume" },
] as const;

const roles = ["后端", "前端", "算法", "产品", "运营", "设计", "金融"] as const;
const stages = ["刚开始准备", "笔面试密集期", "冲刺二三面"] as const;
type Role = (typeof roles)[number];
type Stage = (typeof stages)[number];

const recommendations: Record<Role, Record<Stage, string[]>> = {
  后端: {
    刚开始准备: ["整理一份主简历和目标岗位清单", "先补齐 SQL、网络与操作系统基础", "为每段项目经历记录可验证的结果"],
    笔面试密集期: ["每天复盘一道系统设计或中间件题", "把最近面试的原话整理成证据", "针对高频缺口做短时专项练习"],
    冲刺二三面: ["练习项目取舍与故障处理的完整叙述", "复查目标公司的岗位要求和经历证据", "安排一轮限时模拟并复测薄弱点"],
  },
  前端: {
    刚开始准备: ["梳理 JavaScript、浏览器和 CSS 基础", "用一页简历突出交付过的界面与指标", "准备一个可以现场演示的项目"],
    笔面试密集期: ["练习渲染性能与状态管理场景题", "复盘最近被追问的工程细节", "用代码演练常见数据结构题"],
    冲刺二三面: ["完整演练一次架构与性能优化陈述", "准备项目决策、协作和复盘证据", "对照岗位要求检查简历中的每项主张"],
  },
  算法: {
    刚开始准备: ["按数组、树、图和动态规划建立题单", "练习先说思路再写代码", "记录每题复杂度与边界条件"],
    笔面试密集期: ["训练高频算法题并口述复杂度", "按错题类型安排间隔复测", "每轮练习后复盘边界条件和复杂度"],
    冲刺二三面: ["进行限时模拟并练习清晰表达推导", "集中复测近期不稳定的题型", "准备算法方案的正确性证明"],
  },
  产品: {
    刚开始准备: ["整理目标用户、场景与产品决策", "为简历中的结果补充数据口径", "准备一个从问题到验证的案例"],
    笔面试密集期: ["练习需求拆解和优先级取舍", "复盘面试中的追问和数据假设", "针对目标业务做一页分析"],
    冲刺二三面: ["完整讲清一次从目标到结果的闭环", "准备跨团队推动与冲突处理案例", "用指标说明方案为什么有效"],
  },
  运营: {
    刚开始准备: ["按渠道、活动与增长项目整理经历", "统一简历中的指标口径", "梳理目标行业和运营岗位要求"],
    笔面试密集期: ["练习活动复盘和增长实验设计", "验证每项成果数字的来源", "复盘目标岗位的高频业务问题"],
    冲刺二三面: ["演练资源有限时的运营策略取舍", "准备一次失败实验后的调整案例", "把核心数据与业务影响讲清楚"],
  },
  设计: {
    刚开始准备: ["整理代表作品并写清问题背景", "为作品集补充设计过程和结果", "按目标岗位调整案例顺序"],
    笔面试密集期: ["练习设计评审和方案解释", "复盘可用性测试与迭代证据", "围绕目标用户补充关键流程"],
    冲刺二三面: ["演练设计取舍与跨团队协作案例", "准备作品集中的失败和迭代过程", "用清晰指标说明体验改进"],
  },
  金融: {
    刚开始准备: ["整理课程、实习与行业研究经历", "统一财务分析中的假设和口径", "按目标岗位完善基础知识清单"],
    笔面试密集期: ["练习财务分析和行业判断题", "复盘案例推导中的关键假设", "准备近期市场与公司研究材料"],
    冲刺二三面: ["演练投资或经营判断的完整逻辑", "准备高压追问下的证据与边界", "复核模型、指标和结论的一致性"],
  },
};

function sigmoid(value: number): number {
  const clamped = Math.max(-20, Math.min(20, value));
  return 1 / (1 + Math.exp(-clamped));
}

function erf(value: number): number {
  const sign = value < 0 ? -1 : 1;
  const x = Math.abs(value);
  const t = 1 / (1 + 0.3275911 * x);
  let polynomial = 1.061405429 * t - 1.453152027;
  polynomial = polynomial * t + 1.421413741;
  polynomial = polynomial * t - 0.284496736;
  polynomial = (polynomial * t + 0.254829592) * t;
  return sign * (1 - polynomial * Math.exp(-x * x));
}

function normalCdf(value: number): number {
  return 0.5 * (1 + erf(value / Math.sqrt(2)));
}

function oneEvidenceMasteryConfidence(reliability: number): number {
  const priorMean = 0;
  const priorVariance = 1;
  const normalizedScore = 0.88;
  let theta = priorMean;
  const inverseVariance = 1 / priorVariance;

  for (let index = 0; index < 8; index += 1) {
    const probability = sigmoid(theta);
    const gradient = -(theta - priorMean) * inverseVariance + reliability * (normalizedScore - probability);
    const hessian = -inverseVariance - reliability * probability * (1 - probability);
    theta = Math.max(-4, Math.min(4, theta - gradient / hessian));
  }

  const probabilityAtMode = sigmoid(theta);
  const hessianAtMode = -inverseVariance - reliability * probabilityAtMode * (1 - probabilityAtMode);
  const posteriorVariance = Math.max(0.04, -1 / hessianAtMode);
  const masteryProbability =
    1 - normalCdf((0.85 - theta) / Math.sqrt(posteriorVariance));
  return Math.round(Math.max(0, Math.min(1, masteryProbability)) * 100);
}

function CompassMark({ inverse = false }: { inverse?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      className={inverse ? "compass-mark compass-mark-inverse" : "compass-mark"}
      viewBox="0 0 40 40"
      fill="none"
    >
      <defs>
        <linearGradient id="lo-brand-grad" x1="4" y1="4" x2="36" y2="36" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#18181B" />
          <stop offset="100%" stopColor="#0F766E" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="36" height="36" rx="11" fill={inverse ? "rgba(255,255,255,0.12)" : "url(#lo-brand-grad)"} />
      <path d="M20 9.5 27.5 20 20 30.5 12.5 20 20 9.5Z" stroke="white" strokeOpacity="0.88" strokeWidth="1.6" />
      <path d="m20 14 2.8 6-2.8 6-2.8-6 2.8-6Z" fill="#34D399" />
      <circle cx="20" cy="20" r="1.8" fill="white" />
    </svg>
  );
}

function SiteHeader() {
  const router = useRouter();
  const [compact, setCompact] = useState(false);
  const [demoBusy, setDemoBusy] = useState(false);
  const [demoError, setDemoError] = useState("");

  useEffect(() => {
    const update = () => setCompact(window.scrollY > 40);
    update();
    window.addEventListener("scroll", update, { passive: true });
    return () => window.removeEventListener("scroll", update);
  }, []);

  async function enterDemo() {
    setDemoError("");
    setDemoBusy(true);
    try {
      const session = await apiRequest<AuthSession>("/auth/demo-login", { method: "POST" });
      saveAuthSession(session);
      router.replace("/dashboard");
    } catch (cause) {
      setDemoError(cause instanceof Error ? cause.message : "暂时无法进入演示空间");
    } finally {
      setDemoBusy(false);
    }
  }

  return (
    <header className={compact ? "site-header is-compact" : "site-header"}>
      <div className="site-header-inner">
        <Link aria-label="LockOffer 首页" className="brand-lockup" href="/">
          <CompassMark />
          <span>LockOffer</span>
        </Link>
        <nav aria-label="官网导航" className="site-nav">
          <a href="#capabilities">核心能力</a>
          <a href="#memory-engine">长期记忆原理</a>
          <a href="#memory-demo">交互演示</a>
        </nav>
        <div className="site-header-actions">
          <Link className="header-login" href="/login">
            登录
          </Link>
          <button
            className="button button-primary header-demo"
            disabled={demoBusy}
            onClick={() => void enterDemo()}
            type="button"
          >
            {demoBusy ? "正在进入…" : "一键体验 Demo"}
          </button>
          {demoError && <span className="header-demo-error" role="alert">{demoError}</span>}
        </div>
      </div>
    </header>
  );
}

export function LandingExperience() {
  const [diffView, setDiffView] = useState<"before" | "after">("before");
  const [selectedTopic, setSelectedTopic] = useState("mysql.index");
  const [reliability, setReliability] = useState(1);
  const [sourceKind, setSourceKind] = useState<"interview" | "resume">("interview");
  const [role, setRole] = useState<Role>("后端");
  const [stage, setStage] = useState<Stage>("刚开始准备");
  const confidence = oneEvidenceMasteryConfidence(reliability);

  return (
    <main className="landing-page">
      <SiteHeader />

      <section aria-labelledby="home-title" className="landing-hero content-width">
        <div className="hero-copy">
          <div className="eyebrow hero-eyebrow">
            <span className="eyebrow-dot" />
            确定性长期记忆 · 拒绝玄学编造
          </div>
          <h1 id="home-title">
            让每一次求职准备，<span>都累积成看得见的实力</span>
          </h1>
          <p className="hero-description">
            简历、面试和复盘不再各自散落。LockOffer 把每条可验证的证据，沉淀为持续更新的能力地图。
          </p>
          <div className="hero-actions">
            <Link className="button button-primary button-large" href="/register">
              免费开启求职工作台 <span aria-hidden="true">↗</span>
            </Link>
            <a className="button button-quiet button-large" href="#memory-demo">
              体验交互沙盒 <span aria-hidden="true">↓</span>
            </a>
          </div>
          <div className="hero-proof-row">
            <span><i className="proof-check">✓</i> 原话可溯源</span>
            <span><i className="proof-check">✓</i> 证据不足不下结论</span>
            <span><i className="proof-check">✓</i> 删除来源即可重算</span>
          </div>
        </div>

        <div aria-label="LockOffer 工作台交互预览" className="hero-stage-wrap">
          <div className="stage-orbit orbit-one" />
          <div className="stage-orbit orbit-two" />
          <article className="mini-resume-card">
            <div className="mini-card-topline">
              <div className="mini-window-dots"><i /><i /><i /></div>
              <span>简历证据审阅</span>
              <span className="mini-version">V 03</span>
            </div>
            <div className="mini-resume-heading">
              <div className="mini-avatar">林</div>
              <div><strong>林知远</strong><span>后端研发工程师 · 5 年经验</span></div>
              <span className="evidence-pill">有来源</span>
            </div>
            <div className="mini-diff-label-row">
              <span>项目经历 · 高并发交易链路</span>
              <div className="mini-toggle" role="group" aria-label="简历 Diff 版本">
                <button
                  aria-pressed={diffView === "before"}
                  onClick={() => setDiffView("before")}
                  type="button"
                >
                  改前
                </button>
                <button
                  aria-pressed={diffView === "after"}
                  onClick={() => setDiffView("after")}
                  type="button"
                >
                  优化后
                </button>
              </div>
            </div>
            <p className={diffView === "after" ? "mini-resume-copy is-updated" : "mini-resume-copy"}>
              {diffView === "before"
                ? "参与商品活动服务开发，支持业务稳定运行。"
                : "通过 Redis 分布式锁保护高并发写入，突出高并发写入链路。"}
            </p>
            <div className="mini-evidence-footnote">
              <span className="evidence-source-icon">↗</span>
              依据：交易链路复盘 · 原话已验证
            </div>
          </article>

          <article className="mini-compass-card">
            <div className="mini-section-heading">
              <span>能力罗盘</span><span className="mini-live-dot">实时</span>
            </div>
            <div className="mini-node-list">
              {[
                { key: "mysql.index", label: "MySQL 索引", status: "mastered" },
                { key: "redis.persistence", label: "Redis 持久化", status: "mastered" },
                { key: "redis.distributed_lock", label: "Redis 分布式锁", status: "warning" },
              ].map((topic) => (
                <button
                  aria-pressed={selectedTopic === topic.key}
                  className={selectedTopic === topic.key ? "mini-node is-selected" : "mini-node"}
                  key={topic.key}
                  onClick={() => setSelectedTopic(topic.key)}
                  type="button"
                >
                  <span className={`mini-node-dot ${topic.status}`} />
                  <span>{topic.label}</span>
                  <span className="mini-node-score">{topic.status === "warning" ? "59" : "91"}</span>
                </button>
              ))}
            </div>
            <div aria-label="能力节点证据" className="mini-node-evidence" role="region">
              <span className="evidence-quote-mark">“</span>
              {selectedTopic === "mysql.index"
                ? "我用覆盖索引减少回表，并通过执行计划确认扫描行数下降。"
                : selectedTopic === "redis.persistence"
                  ? "我说明了 RDB 与 AOF 的恢复取舍，并验证数据恢复过程。"
                  : "我提到了 SETNX，还需要补充租约续期和 fencing token。"}
            </div>
          </article>

          <article className="mini-sprint-card">
            <div className="sprint-kicker"><span className="sprint-pulse" />面试倒计时</div>
            <div className="sprint-time"><strong>36</strong><span>小时</span></div>
            <p>后端开发二面</p>
            <div className="sprint-mode">冲刺策略已准备</div>
          </article>
          <div aria-hidden="true" className="stage-caption"><span>LIVE PREVIEW</span>可交互的工作台预览</div>
        </div>
      </section>

      <section aria-label="LockOffer 核心数据" className="proof-strip content-width">
        <div><strong>05</strong><span>层证据记忆</span></div>
        <i />
        <div><strong>100%</strong><span>关键结论可溯源</span></div>
        <i />
        <div><strong>0</strong><span>无证据的能力断言</span></div>
        <i />
        <div><strong>01</strong><span>持续成长的能力图谱</span></div>
      </section>

      <section aria-labelledby="capabilities-title" className="capabilities-section content-width" id="capabilities">
        <div className="section-heading-row">
          <div>
            <p className="eyebrow">A CAREER MEMORY STUDIO</p>
            <h2 id="capabilities-title">让准备，真正留下复利</h2>
          </div>
          <p>每个模块共享同一套证据，让一次面试的经验成为下一次进步的起点。</p>
        </div>

        <div className="bento-grid">
          <article className="bento-card memory-card" id="memory-demo">
            <div className="bento-card-copy">
              <span className="card-index">01 / MEMORY</span>
              <h3>五层长期记忆</h3>
              <p>从原始来源到能力状态，每个结论都能回到它的证据。</p>
            </div>
            <div className="memory-demo-panel">
              <div className="memory-demo-heading"><span>单条证据的后验变化演示</span><span>先验 μ = 0</span></div>
              <div aria-label="证据来源" className="reliability-options">
                {sourceOptions.map((option) => (
                  <button
                    aria-pressed={reliability === option.reliability}
                    key={option.label}
                    onClick={() => {
                      setReliability(option.reliability);
                      setSourceKind(option.kind);
                    }}
                    type="button"
                  >
                    {option.label}
                  </button>
                ))}
              </div>
              <div className="confidence-meter-row">
                <div className="confidence-meter-copy">
                  <span>达到熟练门槛的后验概率</span>
                  <strong>{confidence}%</strong>
                </div>
                <progress aria-label="后验置信度演示" max={100} value={confidence} />
              </div>
              <div className="memory-evidence-note">
                <span className="memory-note-icon">i</span>
                {sourceKind === "resume"
                  ? "证据门槛仍需直接面试验证；自述不会单独判定掌握。"
                  : "相同回答分数下，来源可靠度会影响后验分布。"}
              </div>
            </div>
            <div aria-hidden="true" className="memory-orbit memory-orbit-a" />
            <div aria-hidden="true" className="memory-orbit memory-orbit-b" />
          </article>

          <article className="bento-card diff-card">
            <div className="bento-card-copy"><span className="card-index">02 / RESUME</span><h3>有据可循的简历精修</h3><p>逐句审阅、证据引用，修改权始终在你手上。</p></div>
            <div className="diff-mini-lines"><span className="line-deleted">主导后端服务开发</span><span className="line-added">主导 3 个服务模块稳定性建设 <i>来自项目周报</i></span><span className="line-muted" /></div>
          </article>

          <article className="bento-card voice-card">
            <div className="bento-card-copy"><span className="card-index">03 / PRACTICE</span><h3>语音模拟与一题二刷</h3><p>不只记录得分，也看见重新组织答案后的变化。</p></div>
            <div aria-hidden="true" className="waveform"><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /></div>
            <div className="retry-score"><span>初答 <b>52</b></span><span className="retry-arrow">→</span><span>二刷 <b>84</b></span><em>+32</em></div>
          </article>

          <article className="bento-card review-card">
            <div className="bento-card-copy"><span className="card-index">04 / REVIEW</span><h3>一次面试，多维复盘</h3><p>转写、题目、能力变化与下一步练习自动关联。</p></div>
            <div className="radar-preview" aria-label="六维面试能力复盘示意图">
              <svg viewBox="0 0 220 170" role="img" aria-label="六维能力雷达">
                <polygon points="110,20 177,58 177,116 110,154 43,116 43,58" className="radar-grid" />
                <polygon points="110,39 158,66 150,106 110,130 60,106 68,65" className="radar-grid radar-grid-inner" />
                <polygon points="110,48 157,65 137,102 110,127 69,106 75,68" className="radar-shape" />
                <circle cx="110" cy="48" r="3" /><circle cx="157" cy="65" r="3" /><circle cx="137" cy="102" r="3" />
              </svg>
              <div className="radar-legend"><span>表达清晰</span><span>项目深度</span><span>逻辑推演</span><span>证据可靠</span><span>临场应变</span><span>岗位匹配</span></div>
            </div>
          </article>

          <article className="bento-card sprint-feature-card">
            <div className="bento-card-copy"><span className="card-index">05 / SPRINT</span><h3>48h 突击包</h3><p>离面试越近，训练越聚焦。</p></div>
            <div className="sprint-days"><span>NOW</span><i /><span>24H</span><i /><strong>48H</strong></div>
            <div className="sprint-focus"><b>优先复测</b><span>Redis 分布式锁</span></div>
          </article>

          <article className="bento-card board-card">
            <div className="bento-card-copy"><span className="card-index">06 / PIPELINE</span><h3>投递、日程与冲突检测</h3><p>JD、看板和面试安排串成一条清楚的准备路径。</p></div>
            <div aria-hidden="true" className="pipeline-mini"><div><span>01</span><b>JD 收件箱</b></div><i>→</i><div><span>02</span><b>投递看板</b></div><i>→</i><div><span>03</span><b>面试日程</b></div></div>
          </article>
        </div>
      </section>

      <section aria-labelledby="memory-engine-title" className="trust-section" id="memory-engine">
        <div className="trust-inner content-width">
          <div className="trust-intro">
            <p className="eyebrow eyebrow-light">BUILT ON EVIDENCE</p>
            <h2 id="memory-engine-title">为什么它不靠 Prompt 玄学？</h2>
            <p>模型负责理解材料，确定性推断负责更新结论。每一步都留下来源和计算路径。</p>
            <div className="trust-promises"><span><i>01</i>原话可溯源</span><span><i>02</i>证据不足绝不乱判</span><span><i>03</i>删除来源即重算</span></div>
          </div>
          <div aria-label="五层长期记忆引擎" className="memory-stack">
            {[
              ["01", "来源片段", "简历 · JD · 面试原话"],
              ["02", "结构化观察", "考点 · 得分 · 可靠度"],
              ["03", "贝叶斯推断", "后验均值 · 方差"],
              ["04", "证据门槛", "掌握 · 薄弱 · 缺口"],
              ["05", "练习调度", "复测 · 遗忘 · 冲刺"],
            ].map(([number, title, detail], index) => (
              <div className="memory-layer" key={number} style={{ ["--layer-index" as string]: index } as React.CSSProperties}>
                <span className="layer-number">{number}</span><strong>{title}</strong><span className="layer-detail">{detail}</span>
              </div>
            ))}
            <div aria-hidden="true" className="stack-connector" />
          </div>
          <div aria-hidden="true" className="trust-glow" />
        </div>
      </section>

      <section aria-labelledby="action-picker-title" className="action-section content-width" id="action-picker">
        <div className="action-intro">
          <p className="eyebrow">YOUR NEXT MOVE</p>
          <h2 id="action-picker-title">从你现在的位置，找到下一步</h2>
          <p>选择方向和阶段，看看 LockOffer 会如何帮你收拢准备重点。</p>
          <div className="action-picker-decoration" aria-hidden="true"><CompassMark /></div>
        </div>
        <div className="action-builder">
          <fieldset>
            <legend>目标方向</legend>
            <div className="choice-row">
              {roles.map((item) => <button aria-pressed={role === item} key={item} onClick={() => setRole(item)} type="button">{item}</button>)}
            </div>
          </fieldset>
          <fieldset>
            <legend>当前阶段</legend>
            <div className="choice-row stage-choices">
              {stages.map((item) => <button aria-pressed={stage === item} key={item} onClick={() => setStage(item)} type="button">{item}</button>)}
            </div>
          </fieldset>
          <div aria-live="polite" className="action-list-panel">
            <div className="action-list-heading"><span>LOCKOFFER 建议行动清单</span><span>{role} · {stage}</span></div>
            <ul>{recommendations[role][stage].map((action, index) => <li key={action}><span>0{index + 1}</span>{action}</li>)}</ul>
          </div>
        </div>
      </section>

      <section className="closing-cta content-width">
        <CompassMark />
        <div><p className="eyebrow">MAKE YOUR EFFORT COUNT</p><h2>你的每一次准备，都值得被记住。</h2></div>
        <Link className="button button-light button-large" href="/register">开始建立我的能力图谱 <span aria-hidden="true">↗</span></Link>
      </section>

      <footer className="site-footer content-width">
        <Link aria-label="LockOffer 首页" className="brand-lockup" href="/"><CompassMark /><span>LockOffer</span></Link>
        <p>让努力留下证据，让成长看得见。</p>
        <span>© 2026 LockOffer Studio</span>
      </footer>
    </main>
  );
}
