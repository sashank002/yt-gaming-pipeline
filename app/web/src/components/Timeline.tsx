import { useEffect, useRef, useState } from "react";
import { fmt } from "../api";
import type { Line, Warning } from "../types";

const ZOOMS = [1, 2, 4, 8, 16, 32];   // pixels per second

/** Video timeline: lines, game dialogue, chapters and the playhead; drag a line to move it. */
export default function Timeline({ duration, lines, dialogue, chapters, time, selected, warnings, dirty, onSeek, onSelect, onMove }: {
  duration: number; lines: Line[]; dialogue: [number, number][]; chapters: { at: number; title: string }[];
  time: number; selected: number | null; warnings: (i: number) => Warning[]; dirty: boolean;
  onSeek: (t: number) => void; onSelect: (i: number) => void; onMove: (i: number, at: number) => void;
}) {
  const [zi, setZi] = useState(2);
  const pps = ZOOMS[zi];
  const box = useRef<HTMLDivElement>(null);
  const drag = useRef<{ i: number; x0: number; at0: number; moved: boolean } | null>(null);
  const width = Math.max(1, duration * pps);

  useEffect(() => {   // keep the playhead in view while playing
    const el = box.current;
    if (!el) return;
    const x = time * pps;
    if (x < el.scrollLeft + 40 || x > el.scrollLeft + el.clientWidth - 80) el.scrollLeft = Math.max(0, x - el.clientWidth / 3);
  }, [time, pps]);

  useEffect(() => {
    const move = (e: MouseEvent) => {
      const g = drag.current;
      if (!g) return;
      const dt = (e.clientX - g.x0) / pps;
      if (Math.abs(e.clientX - g.x0) > 3) g.moved = true;
      if (g.moved) onMove(g.i, Math.max(0, Math.round((g.at0 + dt) * 10) / 10));
    };
    const up = () => {
      const g = drag.current;
      drag.current = null;
      if (g && !g.moved) onSelect(g.i);
    };
    window.addEventListener("mousemove", move); window.addEventListener("mouseup", up);
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, [pps, onMove, onSelect]);

  const ticks: number[] = [];
  const step = pps >= 8 ? 10 : pps >= 2 ? 30 : 60;
  for (let t = 0; t <= duration; t += step) ticks.push(t);

  /** Click on the bar to seek there. */
  const clickSeek = (e: React.MouseEvent) => {
    const r = (e.currentTarget as HTMLDivElement).getBoundingClientRect();
    onSeek((e.clientX - r.left) / pps);
  };

  return (
    <div className="px-3">
      <div className="flex items-center gap-2 text-xs text-zinc-500 mb-1">
        <span>Timeline</span>
        <button className="btn py-0.5" onClick={() => setZi(Math.max(0, zi - 1))}>−</button>
        <button className="btn py-0.5" onClick={() => setZi(Math.min(ZOOMS.length - 1, zi + 1))}>+</button>
        <span>drag a line to move it · click empty space to seek</span>
        <span className="ml-auto flex gap-3">
          <span><span className="inline-block w-3 h-2 bg-zinc-600 mr-1" />game dialogue</span>
          <span><span className="inline-block w-3 h-2 bg-emerald-600 mr-1" />ok</span>
          <span><span className="inline-block w-3 h-2 bg-amber-500 mr-1" />warning</span>
          <span><span className="inline-block w-3 h-2 bg-red-500 mr-1" />error</span>
        </span>
      </div>
      <div ref={box} className="overflow-x-auto border border-zinc-800 rounded bg-zinc-900/60 select-none">
        <div className="relative" style={{ width, height: 112 }} onMouseDown={(e) => { if (e.target === e.currentTarget) clickSeek(e); }}>
          {ticks.map((t) => (
            <div key={t} className="absolute top-0 h-full border-l border-zinc-800/70 pointer-events-none" style={{ left: t * pps }}>
              <span className="text-[10px] text-zinc-600 pl-0.5">{fmt(t).replace(/\.\d$/, "")}</span>
            </div>
          ))}
          {chapters.map((c) => (
            <div key={c.at} className="absolute top-3 h-[calc(100%-12px)] border-l-2 border-indigo-500/60 pointer-events-none" style={{ left: c.at * pps }}>
              <span className="text-[10px] text-indigo-300 bg-zinc-950/80 px-0.5 whitespace-nowrap">{c.title}</span>
            </div>
          ))}
          {/* dialogue track */}
          {dialogue.map(([s, e], k) => (
            <div key={k} className="absolute bg-zinc-600/70 rounded-sm pointer-events-none" style={{ left: s * pps, width: Math.max(1, (e - s) * pps), top: 34, height: 14 }} />
          ))}
          <div className="absolute left-1 text-[10px] text-zinc-500 pointer-events-none" style={{ top: 50 }}>commentary</div>
          {/* commentary track */}
          {lines.map((l, i) => {
            const exact = l.placed_hi && !dirty;
            const s = exact ? l.placed_hi!.start : l.at;
            const e = exact ? l.placed_hi!.end : l.at + Math.max(1, (l.caption_hi || "").length / 14);
            const w = warnings(i);
            const color = w.some((x) => x.level === "error") ? "bg-red-500" : w.some((x) => x.level === "warn") ? "bg-amber-500" : "bg-emerald-600";
            return (
              <div key={i}>
                {l.event_end != null && (
                  <div className="absolute w-px bg-sky-400 pointer-events-none" title="event end" style={{ left: l.event_end * pps, top: 30, height: 60 }} />
                )}
                <div onMouseDown={(ev) => { ev.stopPropagation(); drag.current = { i, x0: ev.clientX, at0: l.at, moved: false }; }}
                  title={`${i + 1}. ${l.caption_hi}`}
                  className={`absolute rounded-sm ${color} ${selected === i ? "ring-2 ring-white z-10" : ""} cursor-grab text-[10px] leading-[22px] px-1 overflow-hidden whitespace-nowrap text-black font-medium`}
                  style={{ left: s * pps, width: Math.max(6, (e - s) * pps), top: 64, height: 22 }}>{i + 1}</div>
              </div>
            );
          })}
          <div className="absolute top-0 h-full w-0.5 bg-white pointer-events-none z-20" style={{ left: time * pps }} />
        </div>
      </div>
    </div>
  );
}
