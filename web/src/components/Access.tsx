"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ArrowRight } from "lucide-react";
import { Brand, Flight } from "./Flight";
import { Notice } from "./kit";
import { apiRequest } from "@/lib/api";
import { saveAuthSession, type AuthSession } from "@/lib/auth";

export default function Access({ register = false }: { register?: boolean }) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const values = new FormData(event.currentTarget);
    const field = (name: string) => String(values.get(name) ?? "").trim();
    const body = {
      email: field("email"),
      password: values.get("password"),
      ...(register
        ? { name: field("name"), target_role: field("role") || null }
        : {}),
    };
    if (register && !body.name) {
      setError("请填写姓名或昵称");
      return;
    }
    setError("");
    setPending(true);
    try {
      const session = await apiRequest<AuthSession>(
        register ? "/auth/register" : "/auth/login",
        { method: "POST", skipAuthRefresh: true, body: JSON.stringify(body) },
      );
      saveAuthSession(session);
      router.push("/dashboard");
    } catch (e) {
      setError(e instanceof Error ? e.message : "暂时无法连接，请重试");
      setPending(false);
    }
  }
  return (
    <main className="access">
      <section>
        <Brand />
        <form className="stack" onSubmit={submit}>
          <div>
            <h1>{register ? "创建你的工作台" : "欢迎回来"}</h1>
            <p className="muted">
              {register
                ? "一份简历，一个目标岗位，就能开始。"
                : "接着上次的进度，准备下一场面试。"}
            </p>
          </div>
          {register && (
            <label className="field">
              姓名或昵称
              <input
                name="name"
                autoComplete="name"
                placeholder="林知远"
                required
                maxLength={80}
              />
            </label>
          )}
          <label className="field">
            邮箱
            <input
              name="email"
              type="email"
              autoComplete="email"
              required
              placeholder="you@example.com"
            />
          </label>
          <label className="field">
            密码
            <input
              name="password"
              type="password"
              required
              minLength={register ? 8 : 1}
              autoComplete={register ? "new-password" : "current-password"}
              placeholder={register ? "至少 8 位" : "输入密码"}
            />
          </label>
          {register && (
            <label className="field">
              目标岗位（选填）
              <input
                name="role"
                maxLength={80}
                placeholder="例如，后端开发工程师"
              />
            </label>
          )}
          {error && <Notice>{error}</Notice>}
          <button className="button" disabled={pending}>
            {pending
              ? "正在进入…"
              : register
                ? "创建并进入工作台"
                : "登录工作台"}{" "}
            <ArrowRight size={17} />
          </button>
          <p className="muted">
            {register ? "已经有账号？" : "第一次使用？"}{" "}
            <Link href={register ? "/login" : "/register"}>
              {register ? "去登录" : "创建账号"}
            </Link>
          </p>
        </form>
      </section>
      <aside aria-hidden="true">
        <Flight />
      </aside>
    </main>
  );
}
