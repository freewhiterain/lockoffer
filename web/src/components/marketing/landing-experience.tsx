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
  const masteryProbability = 1 - normalCdf((0.85 - theta) / Math.sqrt(posteriorVariance));
  return Math.round(Math.max(0, Math.min(1, masteryProbability)) * 100);
}

function HorizonMark() {
  return (
    <svg aria-hidden="true" width="28" height="28" viewBox="0 0 28 28" fill="none">
      <rect x="1" y="1" width="26" height="26" rx="7" fill="#141413" />
      <path d="M14 5.5 21 14l-7 8.5L7 14l7-8.5Z" stroke="white" strokeWidth="1.6" />
      <circle cx="14" cy="14" r="2.4" fill="#60A5FA" />
    </svg>
  );
}

function SiteHeader() {
  const router = useRouter();
  const [scrolled, setScrolled] = useState(false);
  const [demoBusy, setDemoBusy] = useState(false);
  const [demoError, setDemoError] = useState("");

  useEffect(() => {
    const update = () => setScrolled(window.scrollY > 24);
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
    <header className={scrolled ? "hl-nav is-scrolled" : "hl-nav"}>
      <div className="hl-nav-inner">
        <Link aria-label="LockOffer 首页" className="hl-brand" href="/">
          <HorizonMark />
          <span>LockOffer</span>
        </Link>
        <nav aria-label="官网导航" className="hl-nav-links">
          <a href="#preview-window">工作台预览</a>
          <a href="#memory-demo">证据引擎</a>
          <a href="#capabilities">核心模块</a>
          <a href="#action-picker">行动路线</a>
        </nav>
        <div className="hl-nav-actions">
          <Link className="hl-login-link" href="/login">登录</Link>
          <button
            className="button button-primary hl-demo-btn"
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
    <main className="hl-page">
      <SiteHeader />

      {/* 1. Centered Swiss-Modernist Hero */}
      <section aria-labelledby="home-title" className="hl-hero hl-container">
        <p className="hl-pill">确定性长期记忆工作台 · 每条判断皆可溯源</p>
        <h1 id="home-title">让每一次求职准备，都累积成看得见的实力</h1>
        <p className="hl-lead">
          把散落的简历修改、模拟面试、真实录音复盘与投递进度，收拢到同一张持续演进的能力地图中。
        </p>
        <div className="hl-hero-cta">
          <Link className="button button-primary button-large" href="/register">
            免费开启求职工作台
          </Link>
          <a className="button button-secondary button-large" href="#memory-demo">
            体验证据沙盒
          </a>
        </div>
        <div className="hl-trust-inline">
          <span>原话可溯源</span>
          <span>证据不足不下结论</span>
          <span>删除来源即时重算</span>
        </div>
      </section>

      {/* 2. Unified Full-Width Interactive Studio Window (replaces floating tilted cards) */}
      <section aria-label="LockOffer 工作台交互预览" className="hl-window-section hl-container" id="preview-window">
        <div className="hl-browser-frame">
          <div className="hl-browser-chrome">
            <div className="hl-dots"><i /><i /><i /></div>
            <div className="hl-browser-tabs">
              <span className="is-active">总览罗盘</span>
              <span>准备工坊</span>
              <span>投递与决策</span>
              <span>知识与 AI</span>
            </div>
            <span className="hl-sprint-tag">字节跳动二面 · 36h 冲刺中</span>
          </div>

          <div className="hl-window-grid">
            {/* Left Pane: Interactive Resume Diff */}
            <article className="hl-pane hl-pane-resume">
              <div className="hl-pane-head">
                <div>
                  <strong>简历证据审阅</strong>
                  <span>林知远 · 后端研发工程师 · V03</span>
                </div>
                <div className="hl-seg-toggle" role="group" aria-label="简历 Diff 版本">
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
              <div className={diffView === "after" ? "hl-diff-box is-after" : "hl-diff-box"}>
                <small>项目经历 · 高并发交易链路</small>
                <p>
                  {diffView === "before"
                    ? "参与商品活动服务开发，支持业务稳定运行。"
                    : "通过 Redis 分布式锁保护高并发写入，突出高并发写入链路。"}
                </p>
              </div>
              <div className="hl-pane-foot">
                <span className="hl-source-chip">依据：交易链路复盘 · 原话已验证</span>
              </div>
            </article>

            {/* Right Pane: Interactive Capability Matrix & Live Evidence */}
            <article className="hl-pane hl-pane-compass">
              <div className="hl-pane-head">
                <div>
                  <strong>能力罗盘</strong>
                  <span>点击任意考点查看原始面试证据</span>
                </div>
                <span className="hl-live-pill">实时同步</span>
              </div>
              <div className="hl-node-stack">
                {[
                  { key: "mysql.index", label: "MySQL 索引", score: 91, status: "mastered" },
                  { key: "redis.persistence", label: "Redis 持久化", score: 91, status: "mastered" },
                  { key: "redis.distributed_lock", label: "Redis 分布式锁", score: 59, status: "warning" },
                ].map((topic) => (
                  <button
                    aria-pressed={selectedTopic === topic.key}
                    className={selectedTopic === topic.key ? "hl-node-row is-selected" : "hl-node-row"}
                    key={topic.key}
                    onClick={() => setSelectedTopic(topic.key)}
                    type="button"
                  >
                    <span className={`hl-node-dot is-${topic.status}`} />
                    <span className="hl-node-label">{topic.label}</span>
                    <span className="hl-node-score">{topic.score}</span>
                  </button>
                ))}
              </div>
              <div aria-label="能力节点证据" className="hl-evidence-box" role="region">
                {selectedTopic === "mysql.index"
                  ? "“我用覆盖索引减少回表，并通过执行计划确认扫描行数下降。”"
                  : selectedTopic === "redis.persistence"
                    ? "“我说明了 RDB 与 AOF 的恢复取舍，并验证数据恢复过程。”"
                    : "“我提到了 SETNX，还需要补充租约续期和 fencing token。”"}
              </div>
            </article>
          </div>
        </div>
      </section>

      {/* 3. Asymmetric Split Bayesian Evidence Lab */}
      <section aria-labelledby="memory-lab-title" className="hl-lab-section hl-container" id="memory-demo">
        <div className="hl-lab-copy">
          <h2 id="memory-lab-title">不靠玄学打分，按证据可靠度动态推断</h2>
          <p>
            真实面试、模拟面试与简历自述在系统中拥有不同的证据权重。切换下方来源，直观感受相同回答分数下后验掌握概率的变化。
          </p>
          <dl className="hl-stat-row">
            <div><dt>证据记忆层级</dt><dd>5 层</dd></div>
            <div><dt>关键结论溯源</dt><dd>100%</dd></div>
            <div><dt>无证据能力断言</dt><dd>0 条</dd></div>
          </dl>
        </div>

        <div className="hl-lab-widget">
          <div className="hl-lab-widget-head">
            <strong>单条证据的后验变化演示</strong>
            <span>先验 μ = 0</span>
          </div>
          <div aria-label="证据来源" className="hl-reliability-row">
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
          <div className="hl-meter-block">
            <div className="hl-meter-head">
              <span>达到熟练门槛的后验概率</span>
              <strong>{confidence}%</strong>
            </div>
            <progress aria-label="后验置信度演示" max={100} value={confidence} />
          </div>
          <p className="hl-lab-note">
            {sourceKind === "resume"
              ? "证据门槛仍需直接面试验证；自述不会单独判定掌握。"
              : "同等分数下，来源可靠度直接影响后验分布。"}
          </p>
        </div>
      </section>

      {/* 4. Hairline 3-Column Editorial Feature Index (replaces boxy Bento grid) */}
      <section aria-labelledby="capabilities-title" className="hl-index-section hl-container" id="capabilities">
        <div className="hl-index-head">
          <h2 id="capabilities-title">六个核心环节，共享同一份长期记忆</h2>
          <p>一次练习暴露的薄弱点，会自动流转到简历审阅、下轮模拟题单与 48h 冲刺清单。</p>
        </div>
        <div className="hl-index-grid">
          <article>
            <h3>有据可循的简历精修</h3>
            <p>逐句审阅并关联真实资料出处，拒绝凭空编造指标；智能一页排版与 A4 PDF 导出。</p>
          </article>
          <article>
            <h3>语音模拟与一题二刷</h3>
            <p>按岗位与距面天数生成蓝图，支持薄弱题当场重写并同屏对比初答与二刷提升。</p>
          </article>
          <article>
            <h3>真实录音多维复盘</h3>
            <p>上传面试录音自动转写、按题拆解表现、输出六维雷达与可勾选的面后补强清单。</p>
          </article>
          <article>
            <h3>48h 临考突击包</h3>
            <p>面试临近自动切换收敛策略，聚焦高频缺口、简历数字校验与反问话术。</p>
          </article>
          <article>
            <h3>投递看板与日程冲突检测</h3>
            <p>粘贴 JD 一键解析核心技能要求，七阶段看板拖拽推进，安排面试自动检测时间撞车。</p>
          </article>
          <article>
            <h3>Offer 对比与理性谈薪</h3>
            <p>按你的总包、成长、WLB、团队与平台权重实时算分，并由 DeepSeek 输出取舍与谈薪策略。</p>
          </article>
        </div>
      </section>

      {/* 5. Horizontal 5-Step Midnight Ink Architecture Band */}
      <section aria-labelledby="memory-engine-title" className="hl-engine-band" id="memory-engine">
        <div className="hl-container">
          <div className="hl-engine-head">
            <h2 id="memory-engine-title">五层确定性长期记忆流水线</h2>
            <p>大模型负责理解非结构化材料，确定性统计推断负责更新状态；删掉任意一条来源即可全量重算。</p>
          </div>
          <div aria-label="五层长期记忆引擎" className="hl-engine-steps">
            {[
              ["01", "来源片段", "简历、JD 与面试原话入库"],
              ["02", "结构化观察", "抽取考点、得分与来源可靠度"],
              ["03", "贝叶斯推断", "迭代更新后验均值与方差"],
              ["04", "证据门槛", "区分熟练、待加强与高频缺口"],
              ["05", "练习调度", "按遗忘曲线与倒计时生成蓝图"],
            ].map(([num, title, desc]) => (
              <article className="hl-engine-step" key={num}>
                <span>{num}</span>
                <strong>{title}</strong>
                <p>{desc}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* 6. Interactive Role x Stage Action Studio */}
      <section aria-labelledby="action-picker-title" className="hl-action-section hl-container" id="action-picker">
        <div className="hl-action-left">
          <h2 id="action-picker-title">从你现在的位置，找到下一步</h2>
          <p>选择目标方向和准备阶段，查看建议行动清单。</p>
          <fieldset className="hl-fieldset">
            <legend>目标方向</legend>
            <div className="hl-chip-row">
              {roles.map((item) => (
                <button aria-pressed={role === item} key={item} onClick={() => setRole(item)} type="button">
                  {item}
                </button>
              ))}
            </div>
          </fieldset>
          <fieldset className="hl-fieldset">
            <legend>当前阶段</legend>
            <div className="hl-chip-row">
              {stages.map((item) => (
                <button aria-pressed={stage === item} key={item} onClick={() => setStage(item)} type="button">
                  {item}
                </button>
              ))}
            </div>
          </fieldset>
        </div>

        <div aria-live="polite" className="hl-action-card">
          <div className="hl-action-card-head">
            <strong>建议行动清单</strong>
            <span>{role} · {stage}</span>
          </div>
          <ul>
            {recommendations[role][stage].map((action, index) => (
              <li key={action}>
                <span>0{index + 1}</span>
                <p>{action}</p>
              </li>
            ))}
          </ul>
          <div className="hl-action-cta">
            <Link className="button button-primary" href="/register">开始建立我的能力图谱</Link>
          </div>
        </div>
      </section>

      <footer className="hl-footer hl-container">
        <Link aria-label="LockOffer 首页" className="hl-brand" href="/">
          <HorizonMark />
          <span>LockOffer</span>
        </Link>
        <p>让努力留下证据，让成长看得见。</p>
        <span>© 2026 LockOffer</span>
      </footer>
    </main>
  );
}
