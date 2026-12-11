"use client";

import {
  ArrowRight,
  BookOpen,
  BookOpenCheck,
  Columns3,
  FileText,
  Mic2,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useState } from "react";

import { BrandMark } from "@/components/shell/AppShell";
import { Button, StatusAlert } from "@/components/ui/Primitives";
import { ApiError, apiRequest } from "@/lib/api";
import { saveAuthSession, type AuthSession } from "@/lib/auth";

const CAPABILITIES = [
  {
    icon: ShieldCheck,
    title: "可验证的长期记忆图谱",
    description: "每次模拟面、真实录音复盘与简历改动都会回写到考点掌握度，每条结论都可追溯原话证据并一键删除重算。",
  },
  {
    icon: Mic2,
    title: "级联语音模拟与深度追问",
    description: "内置 513 道精修题库与采分点，支持 Edge-TTS 拟真面试官语音、多引擎 ASR 转写与自动停顿检测。",
  },
  {
    icon: FileText,
    title: "多模板 A4 简历工坊",
    description: "6 套高克制排版的专业模板、实时 A4 预览、原句引用校验改写、JD 缺口对照与单页智能压缩导出 PDF。",
  },
  {
    icon: BookOpen,
    title: "8,000+ 系统知识库与 AI 搭档",
    description: "支持私密资料上传与海量系统八股文检索，引用溯源问答，并可自由接入 OpenAI 兼容自定义大模型。",
  },
  {
    icon: Columns3,
    title: "投递看板、日程与 Offer 对比",
    description: "从 JD 解析、7 列拖拽看板、防冲突面试日历到加权 Offer 谈薪矩阵与 48h 临考突击包全流程闭环。",
  },
  {
    icon: BookOpenCheck,
    title: "精修题库与低分一题二刷",
    description: "覆盖后端、AI Agent、前端、数据、产品等 171 个核心考点，薄弱题支持换场景二刷并对比进步幅度。",
  },
];

export default function LandingPage() {
  const router = useRouter();
  const [demoBusy, setDemoBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function enterDemo() {
    if (demoBusy) return;
    setDemoBusy(true);
    setError(null);
    try {
      const session = await apiRequest<AuthSession>("/auth/demo-login", { method: "POST" });
      saveAuthSession(session);
      router.push("/dashboard");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "演示账号登录失败，请稍后重试");
    } finally {
      setDemoBusy(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#f6f7f9] text-slate-900">
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-15 max-w-6xl items-center justify-between px-6">
          <Link className="inline-flex items-center gap-2.5 text-base font-bold tracking-tight text-slate-900" href="/">
            <BrandMark />
            <span>LockOffer</span>
          </Link>
          <div className="flex items-center gap-2.5">
            <Link
              className="rounded-lg px-3.5 py-2 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
              href="/login"
            >
              登录
            </Link>
            <Link
              className="rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium text-slate-800 transition-colors hover:border-slate-300 hover:bg-slate-50"
              href="/register"
            >
              注册账号
            </Link>
            <Button disabled={demoBusy} onClick={() => void enterDemo()} size="md" variant="brand">
              <Sparkles size={15} />
              {demoBusy ? "正在进入…" : "一键体验 Demo"}
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-16 lg:py-20">
        {error && <StatusAlert className="mb-6">{error}</StatusAlert>}

        <section className="grid items-center gap-10 lg:grid-cols-[1.15fr_0.85fr]">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full border border-teal-200 bg-teal-50 px-3 py-1 text-xs font-medium text-teal-800">
              <span className="h-1.5 w-1.5 rounded-full bg-teal-600" />
              全链路可验证求职工作台
            </div>
            <h1 className="mt-5 text-4xl font-bold leading-[1.18] tracking-tight text-slate-900 sm:text-5xl">
              把每一次面试、改简历与复盘，沉淀成可复用的拿 Offer 能力图谱
            </h1>
            <p className="mt-5 max-w-xl text-base leading-relaxed text-slate-600">
              LockOffer 不是一次性聊天机器人。它用长期记忆追踪你的 171 个真实考点掌握度，串联简历精修、语音模拟面试、录音复盘、投递看板与 8,000+ 知识库资料。
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Button disabled={demoBusy} onClick={() => void enterDemo()} size="lg" variant="primary">
                {demoBusy ? "正在载入示例工作台…" : "立即体验示例工作台"}
                <ArrowRight size={16} />
              </Button>
              <Link
                className="inline-flex h-10.5 items-center justify-center rounded-xl border border-slate-200 bg-white px-5 text-sm font-medium text-slate-700 transition-colors hover:border-slate-300 hover:bg-slate-50"
                href="/register"
              >
                创建我的账号
              </Link>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <span className="text-sm font-semibold text-slate-900">能力罗盘快照</span>
              <span className="rounded-full bg-teal-50 px-2.5 py-0.5 text-xs font-medium text-teal-700">
                实时证据驱动
              </span>
            </div>
            <div className="mt-4 space-y-3">
              {[
                { name: "MySQL 索引与回表", score: 94, status: "熟练", tone: "bg-emerald-500" },
                { name: "Redis 持久化", score: 91, status: "熟练", tone: "bg-emerald-500" },
                { name: "高并发系统设计", score: 76, status: "掌握", tone: "bg-teal-600" },
                { name: "RAG 切片与混合召回", score: 56, status: "待加强", tone: "bg-amber-500" },
                { name: "消息幂等与顺序消费", score: 34, status: "高频缺口", tone: "bg-rose-500" },
              ].map((item) => (
                <div className="rounded-xl border border-slate-100 bg-slate-50/70 p-3" key={item.name}>
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-800">{item.name}</span>
                    <span className="font-mono font-semibold text-slate-700">
                      {item.score} 分 · {item.status}
                    </span>
                  </div>
                  <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-200">
                    <div className={`h-full rounded-full ${item.tone}`} style={{ width: `${item.score}%` }} />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="mt-16 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {CAPABILITIES.map((cap) => {
            const Icon = cap.icon;
            return (
              <article
                className="rounded-2xl border border-slate-200/90 bg-white p-5 transition-colors hover:border-slate-300"
                key={cap.title}
              >
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-teal-50 text-teal-700">
                  <Icon size={19} />
                </div>
                <h2 className="mt-4 text-[15px] font-semibold text-slate-900">{cap.title}</h2>
                <p className="mt-2 text-xs leading-relaxed text-slate-600">{cap.description}</p>
              </article>
            );
          })}
        </section>
      </main>
    </div>
  );
}
