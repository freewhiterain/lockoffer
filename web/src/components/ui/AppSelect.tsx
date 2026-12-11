"use client";

import { Check, ChevronDown } from "lucide-react";
import React, { useEffect, useId, useRef, useState } from "react";

export interface SelectOption {
  value: string;
  label: string;
}

export interface AppSelectProps {
  value: string;
  options: ReadonlyArray<SelectOption>;
  onChange: (value: string) => void;
  ariaLabel?: string;
  id?: string;
  disabled?: boolean;
  className?: string;
  size?: "sm" | "md" | "lg";
  placeholder?: string;
}

const SIZE_CLASSES: Record<NonNullable<AppSelectProps["size"]>, string> = {
  sm: "h-8 px-2.5 text-xs rounded-lg",
  md: "h-9.5 px-3 text-sm rounded-lg",
  lg: "h-10.5 px-3.5 text-sm rounded-xl",
};

export default function AppSelect({
  value,
  options,
  onChange,
  ariaLabel,
  id,
  disabled = false,
  className = "",
  size = "md",
  placeholder = "请选择",
}: AppSelectProps) {
  const autoId = useId();
  const triggerId = id ?? autoId;
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [opensUp, setOpensUp] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);

  const selectedIndex = options.findIndex((opt) => opt.value === value);
  const selected = selectedIndex >= 0 ? options[selectedIndex] : null;

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  function toggleOpen() {
    if (disabled) return;
    if (!open && wrapRef.current && typeof window !== "undefined") {
      const rect = wrapRef.current.getBoundingClientRect();
      setOpensUp(window.innerHeight - rect.bottom < 220 && rect.top > 220);
      setActiveIndex(selectedIndex >= 0 ? selectedIndex : 0);
    }
    setOpen((prev) => !prev);
  }

  function choose(index: number) {
    const option = options[index];
    if (!option) return;
    onChange(option.value);
    setOpen(false);
  }

  function onTriggerKeyDown(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (disabled) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) {
        toggleOpen();
      } else {
        setActiveIndex((prev) => (options.length ? (prev + 1) % options.length : 0));
      }
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) {
        toggleOpen();
      } else {
        setActiveIndex((prev) => (options.length ? (prev - 1 + options.length) % options.length : 0));
      }
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      if (!open) {
        toggleOpen();
      } else {
        choose(activeIndex);
      }
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      setOpen(false);
    }
  }

  return (
    <div className={`relative w-full min-w-0 ${className}`} ref={wrapRef}>
      <button
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-label={ariaLabel}
        className={`flex w-full items-center justify-between gap-2 border border-slate-200 bg-white text-left text-slate-900 transition-colors hover:border-slate-300 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-500/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-400 ${SIZE_CLASSES[size]}`}
        disabled={disabled}
        id={triggerId}
        onClick={toggleOpen}
        onKeyDown={onTriggerKeyDown}
        role="combobox"
        type="button"
      >
        <span className={`min-w-0 flex-1 truncate ${selected ? "text-slate-900" : "text-slate-400"}`}>
          {selected?.label ?? placeholder}
        </span>
        <ChevronDown
          aria-hidden="true"
          className={`shrink-0 text-slate-400 transition-transform duration-150 ${open ? "rotate-180 text-teal-600" : ""}`}
          size={size === "sm" ? 13 : 15}
        />
      </button>

      {open && (
        <div
          aria-label={ariaLabel}
          className={`absolute left-0 right-0 z-50 max-h-60 overflow-y-auto rounded-xl border border-slate-200 bg-white p-1 shadow-lg shadow-slate-900/8 ${
            opensUp ? "bottom-full mb-1.5" : "top-full mt-1.5"
          }`}
          role="listbox"
        >
          {options.map((option, index) => {
            const isSelected = option.value === value;
            const isActive = index === activeIndex;
            return (
              <button
                aria-selected={isSelected}
                className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-sm transition-colors ${
                  isSelected
                    ? "bg-teal-50 font-medium text-teal-800"
                    : isActive
                      ? "bg-slate-100 text-slate-900"
                      : "text-slate-700 hover:bg-slate-50"
                }`}
                key={option.value}
                onClick={() => choose(index)}
                onMouseEnter={() => setActiveIndex(index)}
                role="option"
                type="button"
              >
                <span className="min-w-0 flex-1 truncate">{option.label}</span>
                {isSelected && <Check aria-hidden="true" className="shrink-0 text-teal-600" size={14} />}
              </button>
            );
          })}
          {options.length === 0 && (
            <div className="px-3 py-2 text-xs text-slate-400">暂无可选项</div>
          )}
        </div>
      )}
    </div>
  );
}
