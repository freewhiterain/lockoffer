import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";
import "./entry.css";

export const metadata: Metadata = {
  title: "LockOffer · 求职工作台",
  description: "整理简历和投递，围绕目标岗位练习面试，回看每一次进步。",
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
