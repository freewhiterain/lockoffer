import Link from "next/link";
import React, { type ReactNode } from "react";

interface AuthShellProps {
  children: ReactNode;
  heading: string;
  intro: string;
  variant: "login" | "register";
}

function AuthLogoMark() {
  return (
    <svg aria-hidden="true" width="28" height="28" viewBox="0 0 28 28" fill="none">
      <rect x="1" y="1" width="26" height="26" rx="7" fill="#141413" />
      <path d="M14 5.5 21 14l-7 8.5L7 14l7-8.5Z" stroke="white" strokeWidth="1.6" />
      <circle cx="14" cy="14" r="2.4" fill="#60A5FA" />
    </svg>
  );
}

export function AuthShell({ children, heading, intro, variant }: AuthShellProps) {
  return (
    <main className={`horizon-auth-page horizon-auth-${variant}`}>
      <header className="horizon-auth-topbar">
        <Link aria-label="LockOffer 首页" className="horizon-auth-brand" href="/">
          <AuthLogoMark />
          <span>LockOffer</span>
        </Link>
        <Link className="horizon-auth-home-link" href="/">
          返回官网
        </Link>
      </header>

      <div className="horizon-auth-center">
        <section aria-labelledby="auth-heading" className="horizon-auth-card">
          <div className="horizon-auth-card-head">
            <h1 id="auth-heading">{heading}</h1>
            <p>{intro}</p>
          </div>
          {children}
          <p className="horizon-auth-legal">继续即表示你同意以可验证的材料建立个人成长记录。</p>
        </section>

        <div aria-label="LockOffer 求职成长闭环" className="horizon-auth-pillars">
          <div>
            <span className="auth-pillar-number">1</span>
            <b>沉淀真实经历</b>
            <small>简历、面经与笔记统一溯源</small>
          </div>
          <div>
            <span className="auth-pillar-number">2</span>
            <b>验证能力证据</b>
            <small>拒绝玄学评分，原话可查证</small>
          </div>
          <div>
            <span className="auth-pillar-number">3</span>
            <b>聚焦临考冲刺</b>
            <small>48h 突击包直击薄弱缺口</small>
          </div>
        </div>
      </div>
    </main>
  );
}
