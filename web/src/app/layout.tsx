import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import type { Metadata } from "next";
import React, { type ReactNode } from "react";

import "./globals.css";

export const metadata: Metadata = {
  title: "LockOffer · 可验证的求职长期记忆工作台",
  description: "集简历工坊、精修题库、语音模拟面试、录音复盘、投递看板、Offer 对比与知识库 AI 搭档于一体的求职准备平台。",
};

export default function RootLayout({ children }: Readonly<{ children: ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body className="min-h-screen bg-[#f6f7f9] text-slate-900 antialiased selection:bg-teal-100 selection:text-teal-900">
        {children}
      </body>
    </html>
  );
}
