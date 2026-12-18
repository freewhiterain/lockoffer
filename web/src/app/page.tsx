"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ArrowUpRight,
  ArrowRight,
  Check,
  FileText,
  Headphones,
  BookOpen,
  CalendarDays,
  PanelsTopLeft,
  Play,
} from "lucide-react";
import { Brand, Flight } from "@/components/Flight";
import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession, saveAuthSession, type AuthSession } from "@/lib/auth";
import { Notice } from "@/components/kit";

const stops = [
  {
    icon: FileText,
    name: "打磨简历",
    description: "把岗位要求和项目经历放在一起，逐条核对修改建议。",
    title: "哪段经历最能说明你的能力？",
    sample: "负责订单系统性能优化。",
    detail:
      "试着说明你如何找到瓶颈，做了什么调整，又如何验证效果。没有测量过的数据，留待确认。",
    url: "/resumes",
  },
  {
    icon: Headphones,
    name: "模拟面试",
    description: "挑选想练的考点，用文字或语音作答，接住面试官的追问。",
    title: "来做一次后端技术面试",
    sample: "如果用户重复点击提交订单，你会怎么处理？",
    detail:
      "追问：如果请求已经写入数据库，但客户端没有收到响应，下一次重试该返回什么？",
    url: "/interviews",
  },
  {
    icon: BookOpen,
    name: "复习错题",
    description: "回到上次卡住的地方，换个问法再答一次。",
    title: "把没讲清楚的地方练透",
    sample: "复习主题 · 数据库索引",
    detail:
      "上次说清了联合索引的顺序，这次用一条具体的查询解释，哪些条件可以缩小扫描范围。",
    url: "/interviews?tab=mistakes",
  },
  {
    icon: PanelsTopLeft,
    name: "跟进投递",
    description: "把岗位、投递阶段和发送的简历放在同一处。",
    title: "下一轮面试用的是哪一版简历？",
    sample: "后端研发 · 技术一面",
    detail:
      "从投递卡片找到对应的简历和岗位描述，用这份材料开启一次针对性练习。",
    url: "/board",
  },
  {
    icon: CalendarDays,
    name: "安排日程",
    description: "查看笔试和面试时间，提前找出冲突。",
    title: "把面试前的时间留给准备",
    sample: "周四 14:00 · 技术二面",
    detail: "打开面试冲刺包，回顾简历里的关键数字和上次没答好的问题。",
    url: "/schedule",
  },
];

export default function Home() {
  const [choice, setChoice] = useState(1);
  const [signed, setSigned] = useState(false);
  const [examplesOnly, setExamplesOnly] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const router = useRouter();
  useEffect(() => setSigned(!!loadAuthSession()), []);
  async function demo() {
    if (signed) {
      router.push("/dashboard");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const session = await apiRequest<AuthSession>("/auth/demo-login", {
        method: "POST",
      });
      saveAuthSession(session);
      router.push("/dashboard");
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        setExamplesOnly(true);
        document
          .getElementById("explore")
          ?.scrollIntoView?.({ block: "start" });
      } else
        setError(
          error instanceof Error
            ? error.message
            : "暂时无法进入演示，请稍后重试",
        );
      setBusy(false);
    }
  }
  const stop = stops[choice];
  return (
    <main className="welcome">
      <header className="welcome-top between">
        <Brand />
        <nav className="row" aria-label="功能导航">
          <a href="#explore" onClick={() => setChoice(0)}>
            简历工坊
          </a>
          <a href="#explore" onClick={() => setChoice(1)}>
            面试练习
          </a>
          <a href="#explore" onClick={() => setChoice(3)}>
            投递管理
          </a>
        </nav>
        <div className="row">
          {!signed && <Link href="/login">登录</Link>}
          <Link className="button" href={signed ? "/dashboard" : "/register"}>
            {signed ? "进入工作台" : "免费注册"}
            <ArrowUpRight size={16} />
          </Link>
        </div>
      </header>
      <section className="takeoff">
        <div className="intro">
          <p className="edition">
            <span />
            求职准备工作台
          </p>
          <h1>
            下一份工作，
            <br />
            从今天开始准备。
          </h1>
          <p>
            对照岗位改简历，练习面试，跟进投递。
            <br className="desktop-break" />
            从回答中找到薄弱点，留给下一次练习。
          </p>
          <div className="row">
            {examplesOnly ? (
              <Link className="button" href="/register">
                创建工作台 <ArrowRight size={16} />
              </Link>
            ) : (
              <button className="button" disabled={busy} onClick={demo}>
                {signed ? (
                  <ArrowRight size={18} />
                ) : (
                  <Play size={15} fill="currentColor" />
                )}
                {signed ? "回到工作台" : busy ? "正在准备…" : "体验 Demo"}
              </button>
            )}
            <a className="button secondary" href="#explore">
              看看怎么用
            </a>
          </div>
          {error && <Notice retry={demo}>{error}</Notice>}
        </div>
        <div className="vista">
          <Flight />
        </div>
      </section>
      <section id="explore" aria-label="工作台功能">
        <div className="stops">
          {stops.map(({ icon: Icon, name, description }, i) => (
            <article key={name}>
              <button onClick={() => setChoice(i)} aria-pressed={i === choice}>
                <Icon size={24} strokeWidth={1.7} />
                <strong>{name}</strong>
                <span>{description}</span>
              </button>
            </article>
          ))}
        </div>
        {examplesOnly && (
          <p className="demo-note" role="status">
            演示账号暂未开放。选择上面的功能查看示例，注册后即可使用自己的工作台。
          </p>
        )}
        <div className="example">
          <div>
            <p className="eyebrow">{stop.name}示例</p>
            <h2>{stop.title}</h2>
            <Link href={signed ? stop.url : "/register"}>
              {signed ? "打开" + stop.name : "创建自己的工作台"}
              <ArrowRight size={16} />
            </Link>
          </div>
          <div className="sample">
            <strong>{stop.sample}</strong>
            <p>
              <Check size={17} />
              {stop.detail}
            </p>
          </div>
        </div>
      </section>
      <footer className="between">
        <Brand />
        <span>© 2026 LockOffer</span>
      </footer>
    </main>
  );
}
