import React from "react";

export type CircleTone = "slate" | "sky" | "indigo" | "teal" | "emerald" | "amber" | "gold" | "rose";

const TONE_MAP: Record<CircleTone, string> = {
  slate: "bg-slate-100 text-slate-600",
  sky: "bg-sky-50 text-sky-700",
  indigo: "bg-indigo-50 text-indigo-700",
  teal: "bg-teal-50 text-teal-700",
  emerald: "bg-emerald-50 text-emerald-700",
  amber: "bg-amber-50 text-amber-700",
  gold: "bg-yellow-50 text-amber-800",
  rose: "bg-rose-50 text-rose-700",
};

interface CircleBadgeProps {
  value: number | string;
  tone?: CircleTone;
  size?: "sm" | "md";
  className?: string;
}

export default function CircleBadge({
  value,
  tone = "teal",
  size = "sm",
  className = "",
}: CircleBadgeProps) {
  const display = typeof value === "number" ? String(value) : value.replace(/^0+(?=\d)/, "");
  const dim = size === "md" ? "h-7 min-w-7 px-1.5 text-xs" : "h-5.5 min-w-5.5 px-1.5 text-[11px]";
  return (
    <span
      className={`inline-flex shrink-0 items-center justify-center rounded-full font-semibold leading-none tabular-nums ${dim} ${TONE_MAP[tone]} ${className}`}
    >
      {display}
    </span>
  );
}
