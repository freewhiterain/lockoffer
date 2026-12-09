import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "@xyflow/react/dist/style.css";
import "./globals.css";
import "./studio-redesign.css";
import "./horizon-theme.css";

export const metadata: Metadata = {
  title: process.env.NEXT_PUBLIC_APP_NAME?.trim() || "LockOffer",
  description: "一个以可验证长期记忆为核心的求职准备工作台。",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
