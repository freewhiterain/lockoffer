"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useState, type FormEvent } from "react";

import { AuthShell } from "@/components/auth/auth-shell";
import { apiRequest } from "@/lib/api";
import { saveAuthSession, type AuthSession } from "@/lib/auth";

export default function RegisterPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [targetRole, setTargetRole] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim()) {
      setError("请填写你的姓名");
      return;
    }
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) {
      setError("请填写有效的邮箱地址");
      return;
    }
    if (password.length < 8) {
      setError("密码至少需要 8 位");
      return;
    }

    setError("");
    setSubmitting(true);
    try {
      const session = await apiRequest<AuthSession>("/auth/register", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          email: email.trim(),
          password,
          ...(targetRole.trim() ? { target_role: targetRole.trim() } : {}),
        }),
      });
      saveAuthSession(session);
      router.replace("/dashboard");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "注册失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      heading="建立你的成长档案"
      intro="从第一份经历开始，让每次准备都沉淀成下一步的力量。"
      variant="register"
    >
      <form className="auth-form auth-register-form" noValidate onSubmit={handleSubmit}>
        <label htmlFor="register-name">姓名</label>
        <input
          autoComplete="name"
          id="register-name"
          onChange={(event) => setName(event.target.value)}
          placeholder="你的名字"
          value={name}
        />
        <label htmlFor="register-email">邮箱</label>
        <input
          autoComplete="email"
          id="register-email"
          inputMode="email"
          onChange={(event) => setEmail(event.target.value)}
          placeholder="name@example.com"
          type="email"
          value={email}
        />
        <label htmlFor="register-role">目标岗位（选填）</label>
        <input
          id="register-role"
          onChange={(event) => setTargetRole(event.target.value)}
          placeholder="例如：后端研发工程师"
          value={targetRole}
        />
        <div className="auth-label-row">
          <label htmlFor="register-password">设置密码</label>
          <span>至少 8 位</span>
        </div>
        <input
          autoComplete="new-password"
          id="register-password"
          onChange={(event) => setPassword(event.target.value)}
          placeholder="设置安全密码"
          type="password"
          value={password}
        />
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="auth-submit" disabled={submitting} type="submit">
          {submitting ? "正在创建…" : "创建免费账号"}
          {!submitting && <span aria-hidden="true">↗</span>}
        </button>
      </form>
      <p className="auth-switch-copy">已经有账号？ <Link href="/login">登录</Link></p>
    </AuthShell>
  );
}
