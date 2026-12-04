import { useEffect, useState } from "react";
import { api, fmt, media, parseTime } from "../api";
import type { Job, ThumbsView } from "../types";

/** Thumbnails tab: pick a moment, grab a 4K still, render thumbnail options. */
export default function Thumbnails({ name, jobs, jobsDone }: { name: string; jobs: Job[]; jobsDone: number }) {
  const [v, setV] = useState<ThumbsView | null>(null);
  const [t, setT] = useState(60);
  const [preview, setPreview] = useState<string | null>(null);
  const [still, setStill] = useState<string | null>(null);
  const [warn, setWarn] = useState<string | null>(null);
  const [form, setForm] = useState({ title: "", tag: "HINDI", side: "left", focus: 0.6, slot: "a" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const running = jobs.some((j) => j.project === name && (j.status === "running" || j.status === "queued"));
  const ver = `&v=${jobsDone}`;

  /** Load thumbnails and stills. */
  const load = () => api.thumbs(name).then((x) => {
    setV(x);
    const used = new Set(x.thumbnails.map((f) => f.match(/thumbnail_(\w+)\.jpg/)?.[1]));
    setForm((f) => ({ ...f, slot: "abcdef".split("").find((s) => !used.has(s)) || f.slot }));
  }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, [name, jobsDone]);   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {   // proxy preview of the chosen moment (debounced)
    if (!v?.has_proxy) return;
    const h = setTimeout(() => api.frames(name, t, t, 1).then((f) => setPreview(f[0]?.file || null)).catch(() => {}), 250);
    return () => clearTimeout(h);
  }, [t, v?.has_proxy, name]);

  /** Grab a full 4K still at the chosen time. */
  const grab = async () => {
    setBusy(true); setErr(null);
    try { const r = await api.still(name, t); setStill(r.file); setWarn(r.warning); await load(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  /** Queue the thumbnail render. */
  const render = async () => {
    if (!still) return;
    try { setErr(null); await api.submit(name, "thumbnail", { image: still, ...form }); }
    catch (e) { setErr((e as Error).message); }
  };

  if (!v) return <div className="p-6 text-zinc-500">{err || "Loading…"}</div>;
  const dur = v.duration || 0;

  return (
    <div className="p-6 overflow-y-auto space-y-6">
      <section>
        <h2 className="text-sm font-medium mb-2">Thumbnails <span className="text-zinc-500 font-normal">(PART {v.part} is locked to the folder number)</span></h2>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(280px,100%),1fr))] gap-3">
          {v.thumbnails.map((f) => (
            <div key={f}><img src={media(name, f) + ver} className="w-full rounded" /><div className="text-xs text-zinc-400 mt-1">{f.replace("output/", "")}</div></div>
          ))}
          {v.thumbnails.length === 0 && <div className="text-xs text-zinc-500">none yet</div>}
        </div>
      </section>

      {v.has_proxy && (
        <section className="space-y-2">
          <h2 className="text-sm font-medium">1. Pick a moment</h2>
          <div className="flex items-center gap-3">
            <input type="range" min={0} max={dur} step={0.5} value={t} onChange={(e) => setT(Number(e.target.value))} className="flex-1 p-0" />
            <input className="w-24" defaultValue={fmt(t)} key={t} onBlur={(e) => { const x = parseTime(e.target.value); if (x != null) setT(x); }} />
          </div>
          <div className="flex gap-4 items-start">
            {preview && <img src={media(name, preview)} className="w-80 rounded" />}
            <div className="space-y-2">
              <button className="btn btn-primary" disabled={busy} onClick={grab}>{busy ? "Grabbing…" : "Grab full 4K still here"}</button>
              <div className="text-xs text-zinc-500 max-w-xs">Pulled from the raw recording, tone-mapped to SDR. Pick close-ups with no dialogue (no subtitles on screen).</div>
            </div>
          </div>
        </section>
      )}

      <section className="space-y-2">
        <h2 className="text-sm font-medium">2. Background <span className="text-zinc-500 font-normal">(click one)</span></h2>
        {warn && <div className="text-xs text-amber-400">⚠ {warn}</div>}
        <div className="flex flex-wrap gap-2">
          {[...v.stills, ...v.candidates].map((f) => (
            <button key={f} onClick={() => setStill(f)} className={`rounded overflow-hidden ring-2 ${still === f ? "ring-sky-500" : "ring-transparent"}`}>
              <img src={media(name, f)} className="h-24" /><div className="text-[10px] text-zinc-500">{f.split("/").pop()}</div>
            </button>
          ))}
          {v.stills.length + v.candidates.length === 0 && <div className="text-xs text-zinc-500">Grab a still above first.</div>}
        </div>
      </section>

      <section className="space-y-2 max-w-xl">
        <h2 className="text-sm font-medium">3. Text</h2>
        <label className="block text-xs text-zinc-400">Title<input className="w-full mt-0.5" value={form.title} placeholder="e.g. TREASURE HUNT"
          onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
        <label className="block text-xs text-zinc-400">Tag (small line)<input className="w-full mt-0.5" value={form.tag} placeholder="MISSION 3 · HINDI"
          onChange={(e) => setForm({ ...form, tag: e.target.value })} /></label>
        <div className="flex gap-3 text-xs text-zinc-400 items-end">
          <label>Text side<select className="block mt-0.5" value={form.side} onChange={(e) => setForm({ ...form, side: e.target.value })}>
            <option value="left">left</option><option value="right">right</option></select></label>
          <label className="flex-1">Focus {form.focus.toFixed(2)}<input type="range" min={0} max={1} step={0.05} value={form.focus} className="w-full p-0"
            onChange={(e) => setForm({ ...form, focus: Number(e.target.value) })} /></label>
          <label>Save as<select className="block mt-0.5" value={form.slot} onChange={(e) => setForm({ ...form, slot: e.target.value })}>
            {"abcdef".split("").map((s) => <option key={s} value={s}>thumbnail_{s}</option>)}</select></label>
        </div>
        <button className="btn btn-primary" disabled={!still || !form.title.trim() || running} onClick={render}>Render thumbnail</button>
        {v.thumbnails.some((f) => f.includes(`thumbnail_${form.slot}.`)) && <div className="text-xs text-amber-400">thumbnail_{form.slot}.jpg exists and will be replaced.</div>}
        {err && <div className="text-sm text-red-400">{err}</div>}
      </section>
    </div>
  );
}
