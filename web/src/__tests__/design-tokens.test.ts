import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const cssPath = resolve(process.cwd(), "src/app/globals.css");
const css = existsSync(cssPath) ? readFileSync(cssPath, "utf8") : "";

const exactTokens = {
  "--bg-canvas": "#F7F8FA",
  "--bg-surface": "#FFFFFF",
  "--bg-subtle": "#F3F4F6",
  "--bg-elevated": "rgba(255, 255, 255, 0.92)",
  "--text-primary": "#111827",
  "--text-secondary": "#4B5563",
  "--text-muted": "#6B7280",
  "--border-subtle": "#E5E7EB",
  "--border-strong": "#D1D5DB",
  "--brand-primary": "#18181B",
  "--brand-primary-hover": "#27272A",
  "--brand-soft": "#F0FDFA",
  "--brand-ring": "rgba(15, 118, 110, 0.16)",
  "--status-mastered": "#047857",
  "--status-mastered-bg": "#ECFDF5",
  "--status-warning": "#B45309",
  "--status-warning-bg": "#FFFBEB",
  "--status-danger": "#BE123C",
  "--status-danger-bg": "#FFF1F2",
  "--status-neutral": "#6B7280",
  "--status-neutral-bg": "#F3F4F6",
  "--shadow-card": "0 1px 2px rgba(17, 24, 39, 0.04)",
  "--shadow-float":
    "0 12px 32px -8px rgba(17, 24, 39, 0.12), 0 2px 6px rgba(17, 24, 39, 0.04)",
  "--radius-sm": "6px",
  "--radius-md": "10px",
  "--radius-lg": "14px",
  "--radius-xl": "18px",
} as const;

const themeMappings: Record<keyof typeof exactTokens, string> = {
  "--bg-canvas": "--color-bg-canvas",
  "--bg-surface": "--color-bg-surface",
  "--bg-subtle": "--color-bg-subtle",
  "--bg-elevated": "--color-bg-elevated",
  "--text-primary": "--color-text-primary",
  "--text-secondary": "--color-text-secondary",
  "--text-muted": "--color-text-muted",
  "--border-subtle": "--color-border-subtle",
  "--border-strong": "--color-border-strong",
  "--brand-primary": "--color-brand-primary",
  "--brand-primary-hover": "--color-brand-primary-hover",
  "--brand-soft": "--color-brand-soft",
  "--brand-ring": "--color-brand-ring",
  "--status-mastered": "--color-status-mastered",
  "--status-mastered-bg": "--color-status-mastered-bg",
  "--status-warning": "--color-status-warning",
  "--status-warning-bg": "--color-status-warning-bg",
  "--status-danger": "--color-status-danger",
  "--status-danger-bg": "--color-status-danger-bg",
  "--status-neutral": "--color-status-neutral",
  "--status-neutral-bg": "--color-status-neutral-bg",
  "--shadow-card": "--shadow-soft-card",
  "--shadow-float": "--shadow-soft-float",
  "--radius-sm": "--radius-badge",
  "--radius-md": "--radius-control",
  "--radius-lg": "--radius-card",
  "--radius-xl": "--radius-panel",
};

function declarationsIn(selector: string): Record<string, string> {
  const start = css.indexOf(selector);
  if (start < 0) return {};
  const open = css.indexOf("{", start);
  const close = css.indexOf("}", open);
  if (open < 0 || close < 0) return {};
  return Object.fromEntries(
    [...css.slice(open + 1, close).matchAll(/([\w-]+)\s*:\s*([^;]+);/g)].map(
      ([, name, value]) => [name, value.trim()],
    ),
  );
}

describe("LockOffer design tokens", () => {
  const rootTokens = declarationsIn(":root");
  const theme = declarationsIn("@theme inline");

  it.each(Object.entries(exactTokens))("defines %s with its documented value", (name, value) => {
    expect(rootTokens[name]).toBe(value);
  });

  it.each(Object.entries(themeMappings))("maps %s into Tailwind theme", (token, alias) => {
    expect(theme[alias]).toBe(`var(${token})`);
  });

  it("maps the documented sans, display, and mono font stacks", () => {
    expect(theme["--font-sans"]).toBe(
      '"Inter Variable", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif',
    );
    expect(theme["--font-display"]).toBe(
      '"Inter Variable", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif',
    );
    expect(theme["--font-mono"]).toBe(
      '"JetBrains Mono Variable", "Inter Variable", "PingFang SC", "Microsoft YaHei", ui-monospace, monospace',
    );
  });

  it("uses the canvas, primary text, and tabular numerals as global defaults", () => {
    const body = declarationsIn("body {");
    expect(body["background-color"]).toBe("var(--bg-canvas)");
    expect(body.color).toBe("var(--text-primary)");
    expect(body["font-variant-numeric"]).toBe("tabular-nums");
  });
});
