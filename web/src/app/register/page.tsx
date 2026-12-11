"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useState } from "react";

import { BrandMark } from "@/components/shell/AppShell";
import AppSelect from "@/components/ui/AppSelect";
import { Button, StatusAlert } from "@/components/ui/Primitives";
import { ApiError, apiRequest } from "@/lib/api";
import { saveAuthSession, type AuthSession } from "@/lib/auth";
import { ROLE_OPTIONS } from "@/lib/format";

export default function RegisterPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [targetRole, setTargetRole] = useState("backend");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (password.length < 8) {
      setError("密码长度至少为 8 位");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const session = await apiRequest<AuthSession>("/auth/register", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          email: email.trim(),
          password,
          target_role: targetRole,
        }),
      });
      saveAuthSession(session);
      router.push("/dashboard");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "注册失败，请检查输入信息");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#f6f7f9] px-4 py-8">
      <div className="mx-auto flex w-full max-w-5xl items-center justify-between">
        <Link className="inline-flex items-center gap-2.5 text-base font-bold text-slate-900" href="/">
          <BrandMark />
          <span>LockOffer</span>
        </Link>
        <Link className="text-sm text-slate-500 hover:text-slate-900" href="/login">
          已有账号？去登录
        </Link>
      </div>

      <div className="my-auto flex flex-col items-center py-8">
        <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
          <h1 className="text-xl font-bold text-slate-900">创建 LockOffer 账号</h1>
          <p className="mt-1 text-xs text-slate-500">建立属于你的专属求职记忆与题库进度</p>

          {error && <StatusAlert className="mt-4">{error}</StatusAlert>}

          <form className="mt-5 space-y-4" onSubmit={(e) => void onSubmit(e)}>
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">昵称</span>
              <input
                className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                onChange={(e) => setName(e.target.value)}
                placeholder="例如：林知远"
                required
                type="text"
                value={name}
              />
            </label>

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">邮箱</span>
              <input
                autoComplete="email"
                className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                required
                type="email"
                value={email}
              />
            </label>

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">主攻方向</span>
              <AppSelect
                ariaLabel="主攻方向"
                onChange={setTargetRole}
                options={ROLE_OPTIONS}
                value={targetRole}
              />
            </label>

            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-slate-700">密码（至少 8 位）</span>
              <input
                autoComplete="new-password"
                className="h-10 w-full rounded-lg border border-slate-200 bg-white px-3 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20"
                minLength={8}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="设置登录密码"
                required
                type="password"
                value={password}
              />
            </label>

            <Button className="w-full" disabled={busy} size="lg" type="submit" variant="primary">
              {busy ? "正在创建…" : "创建并进入工作台"}
              <ArrowRight size={15} />
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}
