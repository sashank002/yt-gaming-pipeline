import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, fmt, media } from "../api";
import type { Job, Line, ProjectDetail, Warning } from "../types";
import Timeline from "./Timeline";
import LineEditor from "./LineEditor";
import FrameStrip from "./FrameStrip";
import Takes from "./Takes";

const GEMINI_INR_PER_MIN = 1.15;   // until Dec 2026 (2.3 after)

/** Commentary tab: timeline, line list, line editor, voices and approvals for the script. */
export default function Editor({ name, jobs, jobsDone, onChanged }: {
  name: string; jobs: Job[]; jobsDone: number; onChanged: () => void;
}) {
  const [d, setD] = useState<ProjectDetail | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [dirty, setDirty] = useState(false);
  const [live, setLive] = useState<Warning[][] | null>(null);   // instant checks for unsaved edits
  const [sel, setSel] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [time, setTime] = useState(0);
  const [voice, setVoice] = useState<"hi" | "en" | "off">("hi");
  const video = useRef<HTMLVideoElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const stopAt = useRef<number | null>(null);

  const load = useCallback(async () => {
    try {
      const x = await api.project(name);
      setD(x); setLines(x.lines.map((l) => ({ ...l, orig_n: l.n }))); setDirty(false); setLive(null); setErr(null);
    } catch (e) { setErr(String((e as Error).message)); }
  }, [name]);
  useEffect(() => { load(); }, [load, jobsDone]);

  // instant checks while editing (debounced)
  useEffect(() => {
    if (!dirty) return;
    const t = setTimeout(() => api.check(name, lines).then(setLive).catch(() => {}), 400);
    return () => clearTimeout(t);
  }, [lines, dirty, name]);

  /** Warnings for line i (live checks while editing, else from the last build). */
  const warnings = (i: number): Warning[] => (dirty && live ? live[i] || [] : lines[i]?.warnings || []);
  const running = jobs.some((j) => j.project === name && (j.status === "running" || j.status === "queued"));

  // ---- video + narration sync
  const narrationUrl = d && voice !== "off" && d.narration[voice]
    ? media(name, voice === "hi" ? "work/vo_hi/narration.wav" : "work/vo/narration.wav") + `&v=${jobsDone}` : null;
  useEffect(() => {
    const v = video.current, a = audio.current;
    if (!v) return;
    const sync = () => { if (a && narrationUrl && Math.abs(a.currentTime - v.currentTime) > 0.25) a.currentTime = v.currentTime; };
    const onPlay = () => { sync(); a?.play().catch(() => {}); };
    const onPause = () => a?.pause();
    const onTime = () => {
      setTime(v.currentTime);
      sync();
      if (stopAt.current != null && v.currentTime >= stopAt.current) { v.pause(); stopAt.current = null; }
    };
    v.addEventListener("play", onPlay); v.addEventListener("pause", onPause);
    v.addEventListener("seeked", sync); v.addEventListener("timeupdate", onTime);
    return () => {
      v.removeEventListener("play", onPlay); v.removeEventListener("pause", onPause);
      v.removeEventListener("seeked", sync); v.removeEventListener("timeupdate", onTime);
    };
  }, [narrationUrl, d]);

  /** Move the video to t; optionally play, and stop at a time. */
  const seek = (t: number, play = false, stop: number | null = null) => {
    const v = video.current;
    if (!v) return;
    v.currentTime = Math.max(0, t);
    stopAt.current = stop;
    if (play) v.play().catch(() => {});
  };
  /** Play line i at its moment in the video. */
  const playLine = (i: number) => {
    const l = lines[i];
    const start = l.placed_hi && !dirty ? l.placed_hi.start : l.at;
    const end = l.placed_hi && !dirty ? l.placed_hi.end : l.at + Math.max(2, (l.caption_hi || "").length / 14);
    seek(start - 3, true, end + 1.5);
  };

  // ---- editing
  const update = (i: number, patch: Partial<Line>) => {
    setLines((ls) => ls.map((l, k) => (k === i ? { ...l, ...patch } : l)));
    setDirty(true);
  };
  /** Add a new line at the current video time. */
  const addLine = () => {
    const at = Math.round(time * 10) / 10;
    const nl: Line = { at, until: null, event_end: null, mood: "calm", over_dialogue: false, tts_hi: "", caption_hi: "", text_en: "", orig_n: null };
    const next = [...lines, nl].sort((a, b) => a.at - b.at);
    setLines(next); setSel(next.indexOf(nl)); setDirty(true);
  };
  /** Delete line i. */
  const removeLine = (i: number) => {
    if (!confirm(`Delete line ${i + 1}? (A recording for it is kept in myvoice/removed/)`)) return;
    setLines((ls) => ls.filter((_, k) => k !== i)); setSel(null); setDirty(true);
  };
  /** Save all lines to the server. */
  const save = async () => {
    try {
      const x = await api.saveScript(name, lines);
      setD(x); setLines(x.lines.map((l) => ({ ...l, orig_n: l.n }))); setDirty(false); setLive(null); onChanged();
    } catch (e) { alert((e as Error).message); }
  };
  /** Throw away unsaved edits after a confirm. */
  const revert = () => { if (confirm("Throw away unsaved edits?")) load(); };

  /** Queue a voice/render job, with an optional confirm first. */
  const run = async (action: string, confirmText?: string) => {
    if (confirmText && !confirm(confirmText)) return;
    try { await api.submit(name, action); } catch (e) { alert((e as Error).message); }
  };
  /** Approve (or undo) the script or cut list. */
  const approve = async (item: "script" | "cutlist", undo = false) => {
    try { setD(await api.approve(name, item, undo)); onChanged(); } catch (e) { alert((e as Error).message); }
  };

  const counts = useMemo(() => {
    const all = lines.map((_, i) => warnings(i)).flat();
    return { error: all.filter((w) => w.level === "error").length, warn: all.filter((w) => w.level === "warn").length };
  }, [lines, live, dirty]);   // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <div className="m-auto text-red-400">{err}</div>;
  if (!d) return <div className="m-auto text-zinc-500">Loading…</div>;

  const sa = d.approvals.script, ca = d.approvals.cutlist;
  const scriptOk = !!sa?.valid && !dirty;
  const geminiMin = lines.reduce((a, l) => a + (l.caption_hi || "").length, 0) / 14 / 60;

  return (
    <div className="flex-1 flex flex-col min-h-0">
      {/* header */}
      <div className="px-4 py-2 border-b border-zinc-800 flex flex-wrap items-center gap-2">
        <div className="mr-2">
          <div className="font-semibold">{d.name.replace("gta 6/", "GTA 6 · Part ")}</div>
          <div className="text-xs text-zinc-500">
            {d.stage} · {fmt(d.duration)} · {lines.length} lines · {d.density ?? "–"}/min ·
            <span className={counts.error ? " text-red-400" : " text-zinc-500"}> {counts.error} errors</span>,
            <span className={counts.warn ? " text-amber-400" : " text-zinc-500"}> {counts.warn} warnings</span>
            {d.stale.hi && !dirty && <span className="text-amber-400"> · draft is older than the script: rebuild it</span>}
          </div>
        </div>
        <div className="flex-1" />
        {dirty ? (<>
          <span className="text-xs text-amber-400">unsaved edits</span>
          <button className="btn" onClick={revert}>Revert</button>
          <button className="btn btn-primary" onClick={save}>Save script</button>
        </>) : (<>
          <button className="btn" disabled={running} onClick={() => run("draft_hi")}>Build free draft</button>
          <button className="btn" disabled={running} onClick={() => run("draft_en")}>English voice</button>
          {sa?.valid
            ? <button className="btn btn-good" title={`approved ${sa.approved_at}`} onClick={() => approve("script", true)}>Script approved ✓</button>
            : <button className="btn btn-warn" disabled={counts.error > 0 || d.stale.hi}
                title={counts.error ? "fix the errors first" : d.stale.hi ? "build the free draft first so timing is exact" : ""}
                onClick={() => approve("script")}>{sa ? "Approval outdated: approve again" : "Approve script"}</button>}
          <button className="btn" disabled={!scriptOk || running}
            title={scriptOk ? "" : "locked until the script is approved"}
            onClick={() => run("final_hi", `Build the paid Gemini voice for ${lines.length} lines (~${geminiMin.toFixed(1)} min, about ₹${(geminiMin * GEMINI_INR_PER_MIN).toFixed(0)})?\nGemini today: ${d.gemini_today.calls}/${d.gemini_today.limit ?? "∞"} calls.`)}>
            {scriptOk ? "Build Gemini voice" : "🔒 Gemini voice"}</button>
          {ca?.valid
            ? <button className="btn" onClick={() => approve("cutlist", true)} title="undo">Cut list ✓</button>
            : <button className="btn" onClick={() => approve("cutlist")}>Approve cut list</button>}
          <button className="btn" disabled={!scriptOk || !ca?.valid || running} title="needs: cut list + script approved, Gemini voice built"
            onClick={() => run("finish_hi", "Render the final 4K Hindi video now?")}>Render 4K</button>
        </>)}
      </div>

      <div className="flex-1 min-h-0 flex">
        {/* left: video, timeline, frames */}
        <div className="flex-1 min-w-0 flex flex-col overflow-y-auto">
          <div className="p-3 flex gap-3 items-start">
            {d.has_proxy
              ? <video ref={video} src={media(name, "work/proxy.mp4")} controls className="flex-1 min-w-0 max-w-3xl rounded bg-black aspect-video" />
              : <div className="flex-1 min-w-0 max-w-3xl aspect-video bg-zinc-900 grid place-items-center text-zinc-500">No proxy yet (run prep)</div>}
            {narrationUrl && <audio ref={audio} src={narrationUrl} preload="auto" />}
            <div className="w-48 shrink-0 space-y-2 text-sm">
              <div className="text-xs text-zinc-500">Hear while playing</div>
              {(["hi", "en", "off"] as const).map((v) => (
                <label key={v} className="flex items-center gap-2">
                  <input type="radio" checked={voice === v} onChange={() => setVoice(v)} disabled={v !== "off" && !d.narration[v]} />
                  {v === "hi" ? "Hindi voice" : v === "en" ? "English voice" : "Game only"}
                </label>
              ))}
              <div className="pt-2 text-xs text-zinc-500">Time {fmt(time)}</div>
              <button className="btn w-full" onClick={addLine}>+ Line at {fmt(time)}</button>
              <Takes name={name} time={time} takes={d.takes} aiLines={d.voice_settings.ai_lines !== false}
                onChanged={load} onSeek={(t) => seek(t)} />
            </div>
          </div>
          <Timeline duration={d.duration} lines={lines} dialogue={d.dialogue} chapters={d.chapters} time={time}
            selected={sel} warnings={warnings} dirty={dirty}
            onSeek={(t) => seek(t)} onSelect={(i) => { setSel(i); seek(lines[i].at - 3); }}
            onMove={(i, at) => update(i, { at })} />
          {sel != null && lines[sel] && (
            <FrameStrip name={name} line={lines[sel]} dirty={dirty} onSeek={(t) => seek(t)} />
          )}
          <LineTable lines={lines} sel={sel} warnings={warnings} onSelect={(i) => { setSel(i); seek(lines[i].at - 3); }} onPlay={playLine} />
        </div>
        {/* right: line editor */}
        <div className="w-[26rem] shrink-0 border-l border-zinc-800 overflow-y-auto">
          {sel != null && lines[sel]
            ? <LineEditor name={name} index={sel} line={lines[sel]} total={lines.length} time={time} warnings={warnings(sel)}
                dirty={dirty} onChange={(p) => update(sel, p)} onPlay={() => playLine(sel)} onDelete={() => removeLine(sel)}
                onPrev={() => setSel(Math.max(0, sel - 1))} onNext={() => setSel(Math.min(lines.length - 1, sel + 1))}
                onRecorded={load} />
            : <div className="p-4 text-sm text-zinc-500">Select a line on the timeline or in the list to edit it.</div>}
        </div>
      </div>
    </div>
  );
}

/** Table of all lines with time, mood, text and warning badges. */
function LineTable({ lines, sel, warnings, onSelect, onPlay }: {
  lines: Line[]; sel: number | null; warnings: (i: number) => Warning[]; onSelect: (i: number) => void; onPlay: (i: number) => void;
}) {
  return (
    <table className="mx-3 mb-6 text-sm">
      <thead className="text-xs text-zinc-500 text-left"><tr><th className="p-1">#</th><th>At</th><th>Mood</th><th>Line</th><th></th></tr></thead>
      <tbody>
        {lines.map((l, i) => {
          const w = warnings(i);
          const lvl = w.some((x) => x.level === "error") ? "border-l-red-500" : w.some((x) => x.level === "warn") ? "border-l-amber-500" : "border-l-emerald-600";
          return (
            <tr key={i} onClick={() => onSelect(i)} className={`cursor-pointer border-l-4 ${lvl} ${sel === i ? "bg-zinc-800" : "hover:bg-zinc-900"}`}>
              <td className="p-1 text-zinc-500">{i + 1}</td>
              <td className="pr-2 tabular-nums">{fmt(l.at)}</td>
              <td className="pr-2 text-zinc-400">{l.mood}</td>
              <td className="pr-2">
                <div>{l.caption_hi || <span className="text-zinc-500">(empty)</span>}{l.over_dialogue && <span className="chip bg-zinc-700 ml-1">over dialogue</span>}{l.recording && <span className="chip bg-violet-800 ml-1">my voice</span>}</div>
                {w.map((x, k) => <div key={k} className={`text-xs ${x.level === "error" ? "text-red-400" : "text-amber-400"}`}>{x.code}: {x.text}</div>)}
              </td>
              <td><button className="btn text-xs" onClick={(e) => { e.stopPropagation(); onPlay(i); }}>▶</button></td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
