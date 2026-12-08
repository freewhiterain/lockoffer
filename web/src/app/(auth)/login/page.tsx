"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { AuthShell } from "@/components/auth/auth-shell";
import { apiRequest } from "@/lib/api";
import { saveAuthSession, type AuthSession } from "@/lib/auth";

export default function LoginPage() {
  const router = useRouter();
  const demoStarted = useRef(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const finishSignIn = useCallback(async (endpoint: string) => {
    setError("");
    setSubmitting(true);
    try {
      const session = await apiRequest<AuthSession>(endpoint, {
        method: "POST",
        ...(endpoint === "/auth/login"
          ? { body: JSON.stringify({ email: email.trim(), password }) }
          : {}),
      });
      saveAuthSession(session);
      router.replace("/dashboard");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "登录失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }, [email, password, router]);

  useEffect(() => {
    if (
      !demoStarted.current &&
      new URLSearchParams(window.location.search).get("demo") === "1"
    ) {
      demoStarted.current = true;
      void finishSignIn("/auth/demo-login");
    }
  }, [finishSignIn]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) {
      setError("请填写有效的邮箱地址");
      return;
    }
    if (password.length < 8) {
      setError("密码至少需要 8 位");
      return;
    }
    await finishSignIn("/auth/login");
  }

  return (
    <AuthShell
      heading="欢迎回来"
      intro="继续累积你的准备记录，让下一次面试更有把握。"
      variant="login"
    >
      <form className="auth-form" noValidate onSubmit={handleSubmit}>
        <label htmlFor="login-email">邮箱</label>
        <input
          autoComplete="email"
          autoFocus={false}
          id="login-email"
          inputMode="email"
          onChange={(event) => setEmail(event.target.value)}
          placeholder="name@example.com"
          type="email"
          value={email}
        />
        <div className="auth-label-row">
          <label htmlFor="login-password">密码</label>
          <span>至少 8 位</span>
        </div>
        <input
          autoComplete="current-password"
          id="login-password"
          onChange={(event) => setPassword(event.target.value)}
          placeholder="输入你的密码"
          type="password"
          value={password}
        />
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="auth-submit" disabled={submitting} type="submit">
          {submitting ? "正在登录…" : "登录 LockOffer"}
          {!submitting && <span aria-hidden="true">↗</span>}
        </button>
      </form>

      <div className="auth-divider"><span>或者</span></div>
      <button
        className="auth-demo-button"
        disabled={submitting}
        onClick={() => void finishSignIn("/auth/demo-login")}
        type="button"
      >
        <span aria-hidden="true">✳</span>
        {submitting ? "正在准备体验空间…" : "一键体验演示账号"}
      </button>
      <p className="auth-switch-copy">还没有账号？ <Link href="/register">免费注册</Link></p>
    </AuthShell>
  );
}
