import { useEffect, useState } from "react";
import { api, gb } from "../api";
import type { Dashboard as D, Job } from "../types";
import { STAGE_COLOR } from "./ProjectList";

const STAGES = ["new", "prepped", "cut list", "script draft", "approved", "voiced", "rendered", "uploaded", "cleaned"];

/** Dashboard: what's waiting for you, all parts, Shorts jobs, disk and Gemini usage. */
export default function Dashboard({ jobs, jobsDone, onOpen, onNew }: {
  jobs: Job[]; jobsDone: number; onOpen: (name: string, tab?: string) => void; onNew: () => void;
}) {
  const [d, setD] = useState<D | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.dashboard().then(setD).catch((e) => setErr(e.message)); }, [jobsDone]);
  if (err) return <div className="p-6 text-red-400">{err}</div>;
  if (!d) return <div className="p-6 text-zinc-500">Loading…</div>;
  const running = jobs.filter((j) => j.status === "running" || j.status === "queued");
  const used = d.disk.total - d.disk.free;
  /** Which tab to open for a part's stage. */
  const tabFor = (stage: string) => ({ prepped: "cut", "cut list": "cut", "script draft": "script", approved: "render",
    voiced: "render", rendered: "upload", uploaded: "cleanup" } as Record<string, string>)[stage] || "script";

  return (
    <div className="p-6 overflow-y-auto space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">Dashboard</h1>
        <button className="btn btn-primary" onClick={onNew}>+ New part</button>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <Stat label="Free disk" value={gb(d.disk.free)} sub={`${Math.round((used / d.disk.total) * 100)}% of ${gb(d.disk.total)} used`}
          warn={d.disk.free < 100e9} />
        <Stat label="Gemini calls today" value={`${d.gemini_today.calls}${d.gemini_today.limit ? ` / ${d.gemini_today.limit}` : ""}`}
          sub="paid voice, only after script approval" />
        <Stat label="Running jobs" value={String(running.length)} sub={running[0] ? `${running[0].label} · ${running[0].project}` : "idle"} />
      </div>

      {d.waiting.length > 0 && (
        <section>
          <h2 className="text-xs uppercase tracking-wide text-amber-400 mb-2">Waiting on you</h2>
          <div className="space-y-1">
            {d.waiting.map((w) => {
              const st = d.parts.find((p) => p.name === w.name)?.stage || "";
              return (
                <button key={w.name} onClick={() => onOpen(w.name, tabFor(st))}
                  className="w-full text-left rounded bg-zinc-900 hover:bg-zinc-800 px-3 py-2 text-sm">
                  <span className="font-medium">Part {w.number}:</span> {w.text}
                </button>
              );
            })}
          </div>
        </section>
      )}

      <section>
        <h2 className="text-xs uppercase tracking-wide text-zinc-400 mb-2">Parts</h2>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(220px,100%),1fr))] gap-3">
          {[...d.parts].reverse().map((p) => (
            <button key={p.name} onClick={() => onOpen(p.name, tabFor(p.stage))}
              className="text-left rounded-lg bg-zinc-900 hover:bg-zinc-800 p-3 space-y-2">
              <div className="flex justify-between items-center">
                <span className="font-semibold">Part {p.number}</span>
                <span className={`chip ${STAGE_COLOR[p.stage] || "bg-zinc-700"}`}>{p.stage}</span>
              </div>
              <div className="flex gap-0.5">
                {STAGES.map((s, i) => (
                  <div key={s} title={s} className={`h-1 flex-1 rounded ${i <= STAGES.indexOf(p.stage) ? "bg-sky-500" : "bg-zinc-700"}`} />
                ))}
              </div>
              <div className="text-xs text-zinc-500 flex justify-between">
                <span>{gb(p.size)}</span>
                <span>{p.shorts ? "has Shorts job" : ""}</span>
              </div>
            </button>
          ))}
        </div>
      </section>

      <section>
        <h2 className="text-xs uppercase tracking-wide text-zinc-400 mb-2">Shorts jobs</h2>
        <table className="text-sm w-full max-w-xl">
          <tbody>
            {[...d.shorts].reverse().map((s) => (
              <tr key={s.name} className="border-b border-zinc-800">
                <td className="py-1.5">{s.name.replace("gta 6/", "Part ")}</td>
                <td className="text-zinc-400">{s.rendered} Shorts</td>
                <td className="text-zinc-500">{s.has_work ? "work files present" : "cleaned"}</td>
                <td className="text-right text-zinc-500">{gb(s.size)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="text-xs text-zinc-500 mt-1">The Shorts board comes in phase 3.</div>
      </section>
    </div>
  );
}

/** One small number tile (label, value, optional note). */
function Stat({ label, value, sub, warn }: { label: string; value: string; sub?: string; warn?: boolean }) {
  return (
    <div className="rounded-lg bg-zinc-900 p-3">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className={`text-2xl font-semibold ${warn ? "text-amber-400" : ""}`}>{value}</div>
      {sub && <div className="text-xs text-zinc-500 truncate">{sub}</div>}
    </div>
  );
}
