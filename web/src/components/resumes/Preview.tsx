"use client";

import React, { useLayoutEffect, useRef, useState } from "react";
import ResumePaper, { type PaperProps } from "./ResumePaper";
import { defaults } from "./templates";
import styles from "./paper.module.css";

const width = 794;
const height = 1122;

// Mirror api/app/providers/pdf_renderer.py. Apply each step to the paper only.
const steps = [
  [14, 1.4, 13, 10],
  [11, 1.35, 12, 9.8],
  [10, 1.32, 11, 9.5],
  [9, 1.29, 10, 9.2],
  [8, 1.26, 9, 8.9],
];
function fit(element: HTMLElement, compress: boolean, styleConfig: PaperProps["styleConfig"]) {
  // React commits new settings before layout effect cleanup. Reset only fit overrides
  // from the current settings, never from the previous render.
  const settings = { ...defaults, ...styleConfig };
  element.style.setProperty("--resume-gap", "16px");
  element.style.setProperty("--resume-line-height", String(settings.line_height));
  element.style.setProperty("--resume-margin", settings.page_margin_mm + "mm");
  element.style.setProperty("--resume-font-size", settings.font_size_pt + "pt");
  if (compress) {
    for (const [gap, line, margin, size] of steps) {
      if (element.scrollHeight <= height) break;
      element.style.setProperty("--resume-gap", `${gap}px`);
      element.style.setProperty("--resume-line-height", String(line));
      element.style.setProperty("--resume-margin", `${margin}mm`);
      element.style.setProperty("--resume-font-size", `${size}pt`);
    }
  }
}

export default function Preview({
  thumbnail = false,
  ...paper
}: PaperProps & { thumbnail?: boolean }) {
  const viewport = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ scale: 0.4, natural: height });
  useLayoutEffect(() => {
    const container = viewport.current;
    const sheet = container?.querySelector("article");
    if (!container || !sheet) return;

    const measure = () => {
      fit(sheet, !thumbnail && Boolean(paper.styleConfig?.smart_one_page), paper.styleConfig);
      const scale = Math.min(1, container.clientWidth / width);
      const natural = Math.max(height, sheet.scrollHeight);
      setSize((old) => (old.scale === scale && old.natural === natural ? old : { scale, natural }));
    };
    measure();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    observer?.observe(container);
    let active = true;
    document.fonts?.ready.then(() => {
      if (active) measure();
    });
    return () => {
      active = false;
      observer?.disconnect();
    };
  }, [paper.content, paper.styleConfig, paper.templateId, thumbnail]);

  const pages = Math.ceil(size.natural / height);
  return (
    <>
      <div
        className={styles.viewport}
        ref={viewport}
        style={{ height: size.scale * (thumbnail ? height : size.natural) }}
        aria-hidden={thumbnail || undefined}
        inert={thumbnail || undefined}
      >
        <div
          className={styles.sheet}
          style={{ transform: `translateX(-50%) scale(${size.scale})` }}
        >
          <ResumePaper {...paper} />
          {!thumbnail &&
            Array.from({ length: pages - 1 }, (_, i) => (
              <div key={i} className={styles.seam} style={{ top: height * (i + 1) }} />
            ))}
        </div>
      </div>
      {!thumbnail && (
        <div className={styles.caption}>
          A4 · 预计 {pages} 页{pages > 1 && " · 虚线标出参考分页位置"}
        </div>
      )}
    </>
  );
}
