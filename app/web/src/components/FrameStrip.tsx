import { useEffect, useState } from "react";
import { api, fmt, media } from "../api";
import type { Line } from "../types";

/** The strict sync check, made visible: frames every 1.5 s from 10 s before the line to its end. */
export default function FrameStrip({ name, line, dirty, onSeek }: {
  name: string; line: Line; dirty: boolean; onSeek: (t: number) => void;
}) {
  const [frames, setFrames] = useState<{ t: number; file: string }[]>([]);
  const [loading, setLoading] = useState(false);
  /** Where the line starts (exact built time if saved, else its 'at'). */
  const start = (line.placed_hi && !dirty ? line.placed_hi.start : line.at);
  const end = line.placed_hi && !dirty ? line.placed_hi.end : line.at + Math.max(2, (line.caption_hi || "").length / 14);
  const from = Math.max(0, start - 10);

  useEffect(() => {
    let cancel = false;
    setLoading(true);
    const t = setTimeout(() => {
      api.frames(name, Math.round(from * 10) / 10, Math.round(end * 10) / 10, 1.5)
        .then((f) => { if (!cancel) setFrames(f); }).finally(() => { if (!cancel) setLoading(false); });
    }, 250);
    return () => { cancel = true; clearTimeout(t); };
  }, [name, from, end]);

  return (
    <div className="px-3 pt-3">
      <div className="text-xs text-zinc-500 mb-1">
        Frames from 10 s before the line to its end{loading && " · loading…"} — check the line matches what is on screen
        (<span className="text-sky-400">blue</span> = while the line plays{line.event_end != null && <>, <span className="text-fuchsia-400">pink</span> = event end</>})
      </div>
      <div className="flex gap-1 overflow-x-auto pb-2">
        {frames.map((f) => {
          const during = f.t >= start - 0.01 && f.t <= end + 0.01;
          const ev = line.event_end != null && Math.abs(f.t - line.event_end) < 0.76;
          return (
            <button key={f.t} onClick={() => onSeek(f.t)} className={`shrink-0 rounded overflow-hidden border-2 ${ev ? "border-fuchsia-400" : during ? "border-sky-400" : "border-transparent"}`}>
              <img src={media(name, f.file)} className="w-36 aspect-video object-cover bg-zinc-900" loading="lazy" />
              <div className="text-[10px] text-zinc-400 tabular-nums">{fmt(f.t)}</div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
