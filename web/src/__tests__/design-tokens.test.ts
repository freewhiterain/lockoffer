import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const cssPath = resolve(process.cwd(), "src/app/globals.css");
const css = existsSync(cssPath) ? readFileSync(cssPath, "utf8") : "";

const exactTokens = {
  "--bg-canvas": "#F6F8F7",
  "--bg-surface": "#FFFFFF",
  "--bg-subtle": "#EEF2F0",
  "--bg-elevated": "rgba(255, 255, 255, 0.86)",
  "--text-primary": "#0E1715",
  "--text-secondary": "#475854",
  "--text-muted": "#7C8D88",
  "--border-subtle": "#E4EAE7",
  "--border-strong": "#CBD5D0",
  "--brand-primary": "#0F3D3E",
  "--brand-primary-hover": "#155253",
  "--brand-soft": "#E6F1F0",
  "--brand-ring": "rgba(15, 61, 62, 0.16)",
  "--status-mastered": "#0D9488",
  "--status-mastered-bg": "#E6F7F5",
  "--status-warning": "#D97706",
  "--status-warning-bg": "#FEF5E7",
  "--status-danger": "#DC2626",
  "--status-danger-bg": "#FDECEC",
  "--status-neutral": "#64748B",
  "--status-neutral-bg": "#F1F5F9",
  "--shadow-card":
    "0 1px 2px rgba(14, 23, 21, 0.04), 0 4px 16px -4px rgba(14, 23, 21, 0.04)",
  "--shadow-float":
    "0 8px 30px -6px rgba(15, 61, 62, 0.12), 0 2px 8px rgba(14, 23, 21, 0.05)",
  "--radius-sm": "6px",
  "--radius-md": "10px",
  "--radius-lg": "14px",
  "--radius-xl": "20px",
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
      '"Plus Jakarta Sans", "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif',
    );
    expect(theme["--font-display"]).toBe('"Newsreader", "Noto Serif SC", Georgia, serif');
    expect(theme["--font-mono"]).toBe('"JetBrains Mono", ui-monospace, monospace');
  });

  it("uses the canvas, primary text, and tabular numerals as global defaults", () => {
    const body = declarationsIn("body {");
    expect(body["background-color"]).toBe("var(--bg-canvas)");
    expect(body.color).toBe("var(--text-primary)");
    expect(body["font-variant-numeric"]).toBe("tabular-nums");
  });
});
