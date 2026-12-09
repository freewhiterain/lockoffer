import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const cssPath = resolve(process.cwd(), "src/app/globals.css");
const css = existsSync(cssPath) ? readFileSync(cssPath, "utf8") : "";

const exactTokens = {
  "--bg-canvas": "#F5F5F4",
  "--bg-surface": "#FFFFFF",
  "--bg-subtle": "#ECEBE9",
  "--bg-elevated": "rgba(255, 255, 255, 0.94)",
  "--text-primary": "#141413",
  "--text-secondary": "#57534E",
  "--text-muted": "#78716C",
  "--border-subtle": "#E2E0DC",
  "--border-strong": "#CCC9C2",
  "--brand-primary": "#141413",
  "--brand-primary-hover": "#292524",
  "--brand-soft": "#EFF6FF",
  "--brand-ring": "rgba(29, 78, 216, 0.16)",
  "--status-mastered": "#047857",
  "--status-mastered-bg": "#ECFDF5",
  "--status-warning": "#B45309",
  "--status-warning-bg": "#FFFBEB",
  "--status-danger": "#BE123C",
  "--status-danger-bg": "#FFF1F2",
  "--status-neutral": "#78716C",
  "--status-neutral-bg": "#F5F5F4",
  "--shadow-card": "0 1px 2px rgba(20, 20, 19, 0.04)",
  "--shadow-float":
    "0 14px 36px -10px rgba(20, 20, 19, 0.14), 0 2px 6px rgba(20, 20, 19, 0.04)",
  "--radius-sm": "6px",
  "--radius-md": "8px",
  "--radius-lg": "12px",
  "--radius-xl": "16px",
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
