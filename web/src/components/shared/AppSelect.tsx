"use client";

import { Check, ChevronDown } from "lucide-react";
import React, { useEffect, useId, useRef, useState } from "react";

export interface AppSelectOption {
  value: string;
  label: string;
}

export interface AppSelectProps {
  value: string;
  options: ReadonlyArray<AppSelectOption>;
  onChange: (value: string) => void;
  ariaLabel?: string;
  id?: string;
  disabled?: boolean;
  className?: string;
  size?: "sm" | "md" | "lg";
  placeholder?: string;
}

export default function AppSelect({
  value,
  options,
  onChange,
  ariaLabel,
  id,
  disabled = false,
  className = "",
  size = "md",
  placeholder,
}: AppSelectProps) {
  const [open, setOpen] = useState(false);
  const [opensUp, setOpensUp] = useState(false);
  const [activeIndex, setActiveIndex] = useState(() => Math.max(0, options.findIndex((option) => option.value === value)));
  const generatedId = useId();
  const controlId = id ?? generatedId;
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const selected = options.find((option) => option.value === value);

  useEffect(() => {
    if (!open) return;
    const closeOutside = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("pointerdown", closeOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  useEffect(() => {
    if (!open || !triggerRef.current) return;
    const rect = triggerRef.current.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    setOpensUp(spaceBelow < 260 && rect.top > spaceBelow);
  }, [open]);

  function choose(index: number) {
    const option = options[index];
    if (!option) return;
    onChange(option.value);
    setActiveIndex(index);
    setOpen(false);
    triggerRef.current?.focus();
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!open) {
        setActiveIndex(Math.max(0, options.findIndex((option) => option.value === value)));
        setOpen(true);
      } else if (options.length) {
        const direction = event.key === "ArrowDown" ? 1 : -1;
        setActiveIndex((index) => (index + direction + options.length) % options.length);
      }
    } else if (event.key === "Enter" && open) {
      event.preventDefault();
      choose(activeIndex);
    } else if (event.key === "Escape" && open) {
      event.preventDefault();
      setOpen(false);
    } else if (event.key === " " && !open) {
      event.preventDefault();
      setOpen(true);
    }
  }

  return (
    <div className={`app-select app-select-${size} ${className}`.trim()} ref={rootRef}>
      <button
        aria-activedescendant={open && options[activeIndex] ? `${controlId}-option-${activeIndex}` : undefined}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-label={ariaLabel}
        className="app-select-trigger"
        disabled={disabled}
        id={id}
        onClick={() => {
          setActiveIndex(Math.max(0, options.findIndex((option) => option.value === value)));
          setOpen((current) => !current);
        }}
        onKeyDown={handleKeyDown}
        ref={triggerRef}
        role="combobox"
        type="button"
      >
        <span className="app-select-value">{selected?.label ?? placeholder ?? "请选择"}</span>
        <ChevronDown aria-hidden="true" className={open ? "is-open" : ""} size={14} />
      </button>
      {open && (
        <div className={`app-select-menu${opensUp ? " opens-up" : ""}`} role="listbox" aria-label={ariaLabel}>
          {options.map((option, index) => (
            <button
              aria-selected={option.value === value}
              className={`app-select-option${option.value === value ? " is-selected" : ""}${index === activeIndex ? " is-active" : ""}`}
              id={`${controlId}-option-${index}`}
              key={option.value}
              onClick={() => choose(index)}
              onMouseEnter={() => setActiveIndex(index)}
              role="option"
              type="button"
            >
              <span>{option.label}</span>
              {option.value === value && <Check aria-hidden="true" size={13} />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
