import { useState } from "react";
import { api } from "../api";
import type { Job } from "../types";

const COLOR = { queued: "text-zinc-400", running: "text-sky-400", done: "text-emerald-400", failed: "text-red-400", cancelled: "text-zinc-500" };

/** Live jobs: status, progress bar, log tail, cancel. */
export default function JobsPanel({ jobs }: { jobs: Job[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const active = jobs.filter((j) => j.status === "running" || j.status === "queued");
  const [shown, setShown] = useState(false);
  const visible = shown || active.length > 0;   // opens by itself while something runs
  if (!visible) {
    return (
      <button onClick={() => setShown(true)} className="w-9 shrink-0 border-l border-zinc-800 text-xs text-zinc-400 hover:text-white [writing-mode:vertical-rl] py-3">
        Jobs{jobs.length ? ` (${jobs.length})` : ""}
      </button>
    );
  }
  return (
    <aside className="w-72 shrink-0 border-l border-zinc-800 flex flex-col">
      <div className="px-4 py-3 border-b border-zinc-800 font-semibold text-sm flex justify-between">
        Jobs
        {active.length === 0 && <button className="text-zinc-500 hover:text-white font-normal" onClick={() => setShown(false)}>hide</button>}
      </div>
      <div className="flex-1 overflow-y-auto p-2 space-y-2">
        {jobs.length === 0 && <div className="text-xs text-zinc-500 p-2">No jobs yet in this session.</div>}
        {jobs.map((j) => (
          <div key={j.id} className="rounded bg-zinc-900 p-2 text-xs">
            <div className="flex justify-between gap-2">
              <span className="font-medium truncate">{j.label}</span>
              <span className={COLOR[j.status]}>{j.status}</span>
            </div>
            <div className="text-zinc-500">{j.project.replace("gta 6/", "Part ")} · {j.step}</div>
            {(j.status === "running" || j.status === "queued") && (
              <div className="mt-1.5 h-1.5 rounded bg-zinc-800 overflow-hidden">
                <div className={`h-full bg-sky-500 ${j.progress == null ? "animate-pulse w-1/3" : ""}`}
                  style={j.progress != null ? { width: `${Math.round(j.progress * 100)}%` } : undefined} />
              </div>
            )}
            <div className="flex gap-2 mt-1.5">
              {(j.status === "running" || j.status === "queued") &&
                <button className="text-red-400 hover:underline" onClick={() => api.cancel(j.id)}>Cancel</button>}
              <button className="text-zinc-400 hover:underline" onClick={() => setOpen(open === j.id ? null : j.id)}>
                {open === j.id ? "Hide log" : "Log"}</button>
            </div>
            {open === j.id && <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap text-[10px] text-zinc-400">{j.log_tail || "(no output yet)"}</pre>}
          </div>
        ))}
      </div>
    </aside>
  );
}
