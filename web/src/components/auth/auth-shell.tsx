import Link from "next/link";
import React, { type ReactNode } from "react";

interface AuthShellProps {
  children: ReactNode;
  heading: string;
  intro: string;
  variant: "login" | "register";
}

function AuthCompass() {
  return (
    <svg aria-hidden="true" className="auth-compass" viewBox="0 0 240 240" fill="none">
      <circle cx="120" cy="120" r="98" stroke="currentColor" strokeOpacity=".25" />
      <circle cx="120" cy="120" r="72" stroke="currentColor" strokeOpacity=".24" strokeDasharray="3 7" />
      <circle cx="120" cy="120" r="44" stroke="currentColor" strokeOpacity=".32" />
      <path d="M120 32v27m0 122v27M32 120h27m122 0h27" stroke="currentColor" strokeOpacity=".3" />
      <path d="m120 63 43 57-43 57-43-57 43-57Z" fill="currentColor" fillOpacity=".12" stroke="currentColor" strokeWidth="1.5" />
      <path d="m120 87 18 33-18 33-18-33 18-33Z" fill="currentColor" />
      <circle cx="120" cy="120" r="5" fill="#0F3D3E" />
    </svg>
  );
}

export function AuthShell({ children, heading, intro, variant }: AuthShellProps) {
  return (
    <main className={`auth-page auth-page-${variant}`}>
      <section aria-labelledby="auth-heading" className="auth-form-panel">
        <div className="auth-form-inner">
          <Link aria-label="LockOffer 首页" className="auth-brand" href="/">
            <span className="auth-brand-mark"><span /><i /></span>
            <span>LockOffer</span>
          </Link>
          <div className="auth-heading-block">
            <p className="auth-eyebrow">YOUR CAREER MEMORY STUDIO</p>
            <h1 id="auth-heading">{heading}</h1>
            <p>{intro}</p>
          </div>
          {children}
          <p className="auth-legal-note">继续即表示你同意以可验证的材料建立个人成长记录。</p>
          <Link className="auth-back-link" href="/">← 返回 LockOffer 官网</Link>
        </div>
      </section>

      <aside aria-label="LockOffer 求职成长闭环" className="auth-poster">
        <div className="poster-topline"><span>LOCKOFFER / STUDIO</span><span>01 — 03</span></div>
        <div className="poster-centerpiece">
          <AuthCompass />
          <div className="poster-orbit-label orbit-label-top">EVIDENCE</div>
          <div className="poster-orbit-label orbit-label-right">MEMORY</div>
          <div className="poster-orbit-label orbit-label-bottom">GROWTH</div>
          <div className="poster-core-label"><strong>01</strong><span>CAREER<br />COMPASS</span></div>
        </div>
        <div className="poster-copy">
          <p className="poster-kicker">A CLEARER WAY TO GROW</p>
          <h2>每一份努力，<br />都有迹可循。</h2>
          <p>从经历、证据到下一步练习，把求职准备变成一条看得见的成长路径。</p>
          <div className="poster-steps">
            <div><span>01</span><b>沉淀真实经历</b><i /></div>
            <div><span>02</span><b>验证能力证据</b><i /></div>
            <div><span>03</span><b>持续练习进步</b><i /></div>
          </div>
        </div>
        <div aria-hidden="true" className="poster-grid-glow" />
      </aside>
    </main>
  );
}
