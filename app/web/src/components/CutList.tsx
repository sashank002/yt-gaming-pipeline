import { useEffect, useRef, useState } from "react";
import { api, fmt, media } from "../api";
import type { CutList as C, Job } from "../types";

export default function CutList({ name, jobs, jobsDone }: { name: string; jobs: Job[]; jobsDone: number }) {
  const [c, setC] = useState<C | null>(null);
  const [thumbs, setThumbs] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const running = jobs.some((j) => j.project === name && (j.status === "running" || j.status === "queued"));

  const load = () => api.cutlist(name).then((x) => {
    setC(x); setErr(null);
    if (x.has_proxy) {
      const times = [...x.keep.map((k) => k.start + 2), ...x.chapters.map((ch) => ch.at + 2), ...x.stretches.filter((s) => s.cuttable).map((s) => s.start + 3)];
      api.proxyFrames(name, times).then((fr) => {
        const m: Record<string, string> = {};
        fr.forEach((f) => { m[f.t.toFixed(1)] = f.file; });
        setThumbs(m);
      }).catch(() => {});
    }
  }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, [name, jobsDone]);   // eslint-disable-line react-hooks/exhaustive-deps

  const thumb = (t: number) => thumbs[(Math.round(t * 10) / 10).toFixed(1)];
  const seek = (t: number) => { const v = video.current; if (v) { v.currentTime = t; v.play().catch(() => {}); } };
  const act = async (f: () => Promise<unknown>) => { try { setErr(null); await f(); await load(); } catch (e) { setErr((e as Error).message); } };

  if (!c) return <div className="p-6 text-zinc-500">{err || "Loading…"}</div>;
  const dur = c.source_duration || 1;
  const kept = c.keep.reduce((a, k) => a + (k.end - k.start), 0);
  const approved = c.approval?.valid;

  return (
    <div className="flex-1 min-h-0 flex">
      <div className="flex-1 min-w-0 overflow-y-auto p-4 space-y-4">
        {!c.exists && (
          <div className="rounded bg-zinc-900 p-4 text-sm text-zinc-300">
            No cut list yet. Ask Claude in chat to read the timeline, transcript and sheets and write <code>work/cutlist.json</code>.
            It shows up here as soon as it's written.
          </div>
        )}
        {c.has_proxy && (
          <video ref={video} src={media(name, "work/proxy.mp4")} controls className="w-full max-h-[40vh] bg-black rounded" />
        )}

        {/* timeline: keeps, cuts, stretches, chapters */}
        <div>
          <div className="relative h-10 bg-zinc-900 rounded overflow-hidden">
            {c.keep.map((k, i) => (
              <div key={i} className="absolute top-0 h-6 bg-emerald-700/70 border-x border-emerald-400/40" title={`keep ${fmt(k.start)}–${fmt(k.end)}`}
                style={{ left: `${(k.start / dur) * 100}%`, width: `${((k.end - k.start) / dur) * 100}%` }} />
            ))}
            {c.stretches.map((s, i) => (
              <button key={i} onClick={() => seek(s.start)} title={`${s.cut ? "cut" : "static/black"} ${fmt(s.start)}–${fmt(s.end)} (${s.length}s)`}
                className={`absolute top-6 h-4 ${s.cut ? "bg-red-600" : s.cuttable ? "bg-amber-500" : "bg-zinc-600"}`}
                style={{ left: `${(s.start / dur) * 100}%`, width: `max(2px, ${(s.length / dur) * 100}%)` }} />
            ))}
            {c.chapters.map((ch, i) => (
              <div key={i} className="absolute top-0 h-10 w-px bg-sky-400" style={{ left: `${(ch.at / dur) * 100}%` }} title={ch.title} />
            ))}
          </div>
          <div className="flex gap-4 text-[11px] text-zinc-500 mt-1">
            <span><i className="inline-block w-2 h-2 bg-emerald-700 mr-1" />kept</span>
            <span><i className="inline-block w-2 h-2 bg-zinc-600 mr-1" />static/black under 30 s (always kept)</span>
            <span><i className="inline-block w-2 h-2 bg-amber-500 mr-1" />over 30 s: check if menu/loading</span>
            <span><i className="inline-block w-2 h-2 bg-red-600 mr-1" />cut</span>
            <span><i className="inline-block w-px h-2 bg-sky-400 mr-1" />chapter</span>
          </div>
        </div>

        <section>
          <h3 className="text-sm font-medium mb-2">Kept pieces</h3>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(min(200px,100%),1fr))] gap-3">
            {c.keep.map((k, i) => (
              <button key={i} onClick={() => seek(k.start)} className="text-left rounded bg-zinc-900 hover:bg-zinc-800 overflow-hidden">
                {thumb(k.start + 2) ? <img src={media(name, thumb(k.start + 2))} className="w-full aspect-video object-cover" /> : <div className="aspect-video bg-zinc-800" />}
                <div className="p-2 text-xs">
                  <div className="font-medium">{fmt(k.start)} – {fmt(k.end)} <span className="text-zinc-500">({fmt(k.end - k.start)})</span></div>
                  {k.chapter && <div className="text-sky-400">{k.chapter}</div>}
                  <div className="text-zinc-500 truncate">{k.label}</div>
                </div>
              </button>
            ))}
          </div>
        </section>

        {c.chapters.length > 0 && (
          <section>
            <h3 className="text-sm font-medium mb-2">Chapters</h3>
            <div className="grid grid-cols-[repeat(auto-fill,minmax(160px,1fr))] gap-2">
              {c.chapters.map((ch, i) => (
                <button key={i} onClick={() => seek(ch.at)} className="text-left rounded bg-zinc-900 hover:bg-zinc-800 overflow-hidden">
                  {thumb(ch.at + 2) ? <img src={media(name, thumb(ch.at + 2))} className="w-full aspect-video object-cover" /> : <div className="aspect-video bg-zinc-800" />}
                  <div className="p-1.5 text-xs"><span className="text-zinc-400">{fmt(ch.at)}</span> {ch.title}</div>
                </button>
              ))}
            </div>
          </section>
        )}

        <section>
          <h3 className="text-sm font-medium mb-1">Static / black stretches</h3>
          <div className="text-xs text-zinc-500 mb-2">
            Only menu, map, phone, pause or loading screens <b>longer than 30 s</b> may be cut. Gameplay is never cut, quiet driving and walking included.
          </div>
          <table className="text-sm w-full">
            <tbody>
              {c.stretches.map((s, i) => (
                <tr key={i} className="border-b border-zinc-800">
                  <td className="py-1"><button className="text-sky-400 hover:underline" onClick={() => seek(s.start)}>{fmt(s.start)} – {fmt(s.end)}</button></td>
                  <td className="text-zinc-400">{s.length}s</td>
                  <td>{s.cuttable && thumb(s.start + 3) && <img src={media(name, thumb(s.start + 3))} className="h-10 rounded" />}</td>
                  <td className="text-right">
                    {!s.cuttable ? <span className="text-xs text-zinc-500">kept (under 30 s)</span>
                      : s.cut ? <button className="btn" onClick={() => act(() => api.cutStretch(name, s.start, s.end, false))}>Restore</button>
                        : <button className="btn btn-warn" onClick={() => act(() => api.cutStretch(name, s.start, s.end, true))}>Cut (menu/loading)</button>}
                  </td>
                </tr>
              ))}
              {c.stretches.length === 0 && <tr><td className="text-xs text-zinc-500 py-1">none found in prep</td></tr>}
            </tbody>
          </table>
        </section>

        {c.censor.length > 0 && (
          <section>
            <h3 className="text-sm font-medium mb-1">Censors</h3>
            <div className="text-xs text-amber-400 mb-1">Any censor forces a full re-encode (no stream copy, SDR).</div>
            {c.censor.map((x, i) => (
              <div key={i} className="text-xs text-zinc-300">{String(x.start)} – {String(x.end)} · {x.mode}{x.track ? " · tracked person" : x.box ? " · box" : " · full frame"}</div>
            ))}
          </section>
        )}
      </div>

      <aside className="w-64 shrink-0 border-l border-zinc-800 p-4 space-y-3 text-sm">
        <div>
          <div className="text-xs text-zinc-500">Kept</div>
          <div className="text-lg font-semibold">{fmt(kept)} <span className="text-sm text-zinc-500">of {fmt(dur)}</span></div>
        </div>
        <div className={approved ? "text-emerald-400" : c.approval ? "text-amber-400" : "text-zinc-400"}>
          {approved ? `Approved ${c.approval!.approved_at.replace("T", " ")}` : c.approval ? "Changed after approval: review again" : "Not approved yet"}
        </div>
        {c.exists && !approved && <button className="btn btn-good w-full" onClick={() => act(() => api.approve(name, "cutlist"))}>Approve cut list</button>}
        {approved && <button className="btn w-full" onClick={() => act(() => api.approve(name, "cutlist", true))}>Undo approval</button>}
        <hr className="border-zinc-800" />
        <button className="btn w-full" disabled={!c.exists || running} onClick={() => act(() => api.submit(name, "cut_preview"))}>Cut preview (720p)</button>
        <button className="btn btn-primary w-full" disabled={!approved || running} onClick={() => act(() => api.submit(name, "cut"))}>
          {c.assembled ? "Re-assemble 4K cut" : "Assemble 4K cut"}</button>
        {c.assembled && <div className="text-xs text-emerald-400">Assembled cut exists.</div>}
        {err && <div className="text-xs text-red-400">{err}</div>}
      </aside>
    </div>
  );
}
