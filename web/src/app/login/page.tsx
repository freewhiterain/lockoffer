"use client";

import { ArrowRight, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useState } from "react";

import { BrandMark } from "@/components/shell/AppShell";
import { Button, StatusAlert } from "@/components/ui/Primitives";
import { ApiError, apiRequest } from "@/lib/api";
import { saveAuthSession, type AuthSession } from "@/lib/auth";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [demoBusy, setDemoBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!email.trim() || !password) {
      setError("请输入邮箱和密码");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const session = await apiRequest<AuthSession>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: email.trim(), password }),
      });
      saveAuthSession(session);
      router.push("/dashboard");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "登录失败，请检查账号和密码");
    } finally {
      setBusy(false);
    }
  }

  async function onDemoLogin() {
    setDemoBusy(true);
    setError(null);
    try {
      const session = await apiRequest<AuthSession>("/auth/demo-login", { method: "POST" });
      saveAuthSession(session);
      router.push("/dashboard");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "示例账号登录失败");
    } finally {
      setDemoBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#f6f7f9] px-4 py-8">
      <div className="mx-auto flex w-full max-w-5xl items-center justify-between">
        <Link className="inline-flex items-center gap-2.5 text-base font-bold text-slate-900" href="/">
          <BrandMark />
          <span>LockOffer</span>
        </Link>
        <Link className="text-sm text-slate-500 hover:text-slate-900" href="/">
          返回首页
        </Link>
      </div>

      <div className="my-auto flex flex-col items-center py-10">
        <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
          <h1 className="text-xl font-bold text-slate-900">登录 LockOffer</h1>
          <p className="mt-1 text-xs text-slate-500">进入你的长期记忆求职工作台</p>

          {error && <StatusAlert className="mt-4">{error}</StatusAlert>}

          <form className="mt-5 space-y-4" onSubmit={(e) => void onSubmit(e)}>
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">邮箱</span>
              <input
                autoComplete="email"
                className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                required
                type="email"
                value={email}
              />
            </label>

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">密码</span>
              <input
                autoComplete="current-password"
                className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                onChange={(e) => setPassword(e.target.value)}
                placeholder="输入登录密码"
                required
                type="password"
                value={password}
              />
            </label>

            <Button className="w-full" disabled={busy} size="lg" type="submit" variant="primary">
              {busy ? "正在登录…" : "登录工作台"}
              <ArrowRight size={15} />
            </Button>
          </form>

          <div className="my-5 flex items-center gap-3 text-xs text-slate-400">
            <span className="h-px flex-1 bg-slate-200" />
            <span>或</span>
            <span className="h-px flex-1 bg-slate-200" />
          </div>

          <Button
            className="w-full"
            disabled={demoBusy}
            onClick={() => void onDemoLogin()}
            size="lg"
            variant="secondary"
          >
            <Sparkles className="text-teal-600" size={15} />
            {demoBusy ? "正在载入示例账号…" : "一键体验 Demo 账号"}
          </Button>

          <p className="mt-5 text-center text-xs text-slate-500">
            还没有账号？{" "}
            <Link className="font-medium text-teal-700 hover:underline" href="/register">
              立即注册
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
