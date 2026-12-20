import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Scissors } from "lucide-react";
import t from "./transcript.module.css";

type Props = {
  id: number;
  text: string;
  cuts: number[];
  onCut: (position: number) => void;
  onClose: () => void;
};

export default function SegmentSplitter({ id, text, cuts, onCut, onClose }: Props) {
  const original = useRef<HTMLTextAreaElement>(null);
  const [position, setPosition] = useState(0);
  const chars = useMemo(() => Array.from(text), [text]);
  const index = cuts.findIndex((cut) => cut >= position);
  const start = index < 0 ? cuts[cuts.length - 1] : cuts[index - 1];
  const end = index < 0 ? chars.length : cuts[index];
  const canSplit =
    position > 0 && position < end &&
    !!chars.slice(start, position).join("").trim() &&
    !!chars.slice(position, end).join("").trim();

  useEffect(() => {
    const area = original.current!;
    // A textarea counts UTF-16 units and normalizes newlines. The API counts original code points.
    function readCaret() {
      const caret = area.selectionStart;
      let offset = 0;
      let point = 0;
      while (offset < caret && point < chars.length) {
        if (chars[point] === "\r" && chars[point + 1] === "\n") point++;
        offset += chars[point++].length;
      }
      setPosition(point);
    }
    area.focus();
    area.setSelectionRange(0, 0);
    area.addEventListener("select", readCaret);
    area.addEventListener("keyup", readCaret);
    area.addEventListener("click", readCaret);
    return () => {
      area.removeEventListener("select", readCaret);
      area.removeEventListener("keyup", readCaret);
      area.removeEventListener("click", readCaret);
    };
  }, [chars]);

  function move(point: number) {
    const offset = chars.slice(0, point).join("").replaceAll("\r\n", "\n").length;
    original.current?.setSelectionRange(offset, offset);
    setPosition(point);
  }

  return (
    <div className={t.splitter} onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
      <p id={"hint-" + id}>点击换人说话的位置，或拖动滑块微调。原文只读，拆分后保留整段时间，不计算语速。</p>
      <textarea
        ref={original}
        aria-label={"第 " + id + " 段原文"}
        aria-describedby={"hint-" + id}
        readOnly
        rows={3}
        value={text}
      />
      <div className={t.slider}>
        <button className="icon-button" aria-label="向前一个字" disabled={!position} onClick={() => move(position - 1)}>
          <ChevronLeft size={16} />
        </button>
        <input
          type="range"
          aria-label={"第 " + id + " 段拆分位置"}
          min={0}
          max={chars.length}
          value={position}
          onChange={(event) => move(event.target.valueAsNumber)}
        />
        <button className="icon-button" aria-label="向后一个字" disabled={position === chars.length} onClick={() => move(position + 1)}>
          <ChevronRight size={16} />
        </button>
      </div>
      <p className={t.preview} aria-live="polite">
        {position > 10 && "…"}{chars.slice(Math.max(0, position - 10), position).join("")}
        <strong>│</strong>
        {chars.slice(position, position + 10).join("")}{position + 10 < chars.length && "…"}
      </p>
      <div className="between">
        <small className="muted">
          {canSplit ? "在第 " + position + " 个字后拆分" : cuts.includes(position) && position > 0
            ? "这里已拆分" : "请在两段文字之间选择位置"}
        </small>
        <div className="row">
          <button className="button secondary" onClick={onClose}>取消</button>
          <button className="button" disabled={!canSplit} onClick={() => onCut(position)}>
            <Scissors size={16} />在此拆分
          </button>
        </div>
      </div>
    </div>
  );
}
