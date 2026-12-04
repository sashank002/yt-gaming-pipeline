import { useRef, useState } from "react";
import { api, fmt, media, parseTime } from "../api";
import { MOODS, type Line, type Warning } from "../types";

/** Edit one line: times, mood, Hinglish caption, Devanagari TTS, flags, own voice. */
export default function LineEditor({ name, index, line, total, time, warnings, dirty, onChange, onPlay, onDelete, onPrev, onNext, onRecorded }: {
  name: string; index: number; line: Line; total: number; time: number; warnings: Warning[]; dirty: boolean;
  onChange: (p: Partial<Line>) => void; onPlay: () => void; onDelete: () => void; onPrev: () => void; onNext: () => void;
  onRecorded: () => void;
}) {
  const p = line.placed_hi;
  return (
    <div className="p-4 space-y-3 text-sm">
      <div className="flex items-center gap-2">
        <button className="btn py-0.5" onClick={onPrev} disabled={index === 0}>‹</button>
        <div className="font-semibold">Line {index + 1} of {total}</div>
        <button className="btn py-0.5" onClick={onNext} disabled={index === total - 1}>›</button>
        <div className="flex-1" />
        <button className="btn btn-primary" onClick={onPlay}>▶ Play moment</button>
      </div>
      {p && !dirty && (
        <div className="text-xs text-zinc-400">Plays {fmt(p.start)}–{fmt(p.end)} ({(p.end - p.start).toFixed(1)} s{p.speed > 1 ? `, sped up ×${p.speed}` : ""}) · timing: {line.timing}</div>
      )}
      {warnings.length > 0 && (
        <div className="space-y-1">
          {warnings.map((w, k) => (
            <div key={k} className={`text-xs rounded px-2 py-1 ${w.level === "error" ? "bg-red-950 text-red-300" : "bg-amber-950 text-amber-300"}`}>
              <b>{w.code}</b> {w.text}
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-3 gap-2">
        <TimeField label="Starts at" value={line.at} onChange={(v) => v != null && onChange({ at: v })} now={time} />
        <TimeField label="Slot ends (until)" value={line.until} onChange={(v) => onChange({ until: v })} now={time} />
        <TimeField label="Event ends" value={line.event_end} onChange={(v) => onChange({ event_end: v })} now={time}
          hint="when the call/scene this line reacts to ends (LATE if > 3 s before the line)" />
      </div>
      <div className="flex gap-3 items-center">
        <label className="flex-1">
          <div className="text-xs text-zinc-500">Mood</div>
          <select value={line.mood} onChange={(e) => onChange({ mood: e.target.value })} className="w-full">
            {MOODS.map((m) => <option key={m}>{m}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 mt-4">
          <input type="checkbox" checked={line.over_dialogue} onChange={(e) => onChange({ over_dialogue: e.target.checked })} />
          over game dialogue
        </label>
      </div>
      <Area label="Hinglish caption (shown on screen)" value={line.caption_hi} onChange={(v) => onChange({ caption_hi: v })} />
      <Area label="Hindi TTS text (Devanagari, what the voice reads)" value={line.tts_hi} onChange={(v) => onChange({ tts_hi: v })} />
      <Area label="English (English audio track)" value={line.text_en} onChange={(v) => onChange({ text_en: v })} />

      <MyVoice name={name} index={index} line={line} dirty={dirty} onRecorded={onRecorded} />

      <button className="btn text-red-400" onClick={onDelete}>Delete line</button>
      <div className="text-[11px] text-zinc-500 leading-relaxed">
        Style: react like a real gamer in the moment, then explain who/why. Only what is on screen or just happened,
        right after it happens. No spoilers, no cheap slang.
      </div>
    </div>
  );
}

/** Time input with a 'use current time' button. */
function TimeField({ label, value, onChange, now, hint }: {
  label: string; value: number | null; onChange: (v: number | null) => void; now: number; hint?: string;
}) {
  const [text, setText] = useState<string | null>(null);
  return (
    <label title={hint}>
      <div className="text-xs text-zinc-500 truncate">{label}</div>
      <input className="w-full tabular-nums" value={text ?? fmt(value)} placeholder="–"
        onFocus={() => setText(fmt(value))}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => { if (text != null) onChange(parseTime(text)); setText(null); }} />
      <button className="text-[10px] text-sky-400 hover:underline" onClick={(e) => { e.preventDefault(); onChange(Math.round(now * 10) / 10); }}>
        = video time</button>
    </label>
  );
}

/** Labelled multi-line text box. */
function Area({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="block">
      <div className="text-xs text-zinc-500">{label}</div>
      <textarea rows={2} className="w-full" value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** Record the user's own voice for this line (kept per line in work/myvoice/line_NN.*). */
function MyVoice({ name, index, line, dirty, onRecorded }: { name: string; index: number; line: Line; dirty: boolean; onRecorded: () => void }) {
  const [rec, setRec] = useState<MediaRecorder | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const chunks = useRef<Blob[]>([]);
  const n = line.n;   // saved line number; recording needs a saved line
  /** Start recording from the microphone. */
  const start = async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false } });
    const mr = new MediaRecorder(stream);
    chunks.current = [];
    mr.ondataavailable = (e) => chunks.current.push(e.data);
    mr.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      const blob = new Blob(chunks.current, { type: mr.mimeType.split(";")[0] });
      await api.record(name, n!, blob);
      setRec(null); onRecorded();
    };
    mr.start(); setRec(mr);
  };
  return (
    <div className="rounded border border-zinc-800 p-2 space-y-2">
      <div className="text-xs text-zinc-500">My voice for this line {line.recording ? "· recorded (used instead of the AI voice)" : "· none (AI voice is used)"}</div>
      {dirty || !n ? <div className="text-xs text-amber-400">Save the script first to record this line.</div> : (
        <div className="flex flex-wrap gap-2 items-center">
          {rec ? <button className="btn btn-warn" onClick={() => rec.stop()}>■ Stop</button>
            : <button className="btn" onClick={start}>● {line.recording ? "Re-record" : "Record"}</button>}
          {line.recording && <>
            <audio controls src={media(name, `work/myvoice/${line.recording}`)} className="h-8" />
            <button className="btn" disabled={busy} onClick={async () => {
              setBusy(true);
              try { const r = await api.enhance(name, { line: n }); setPreview(media(name, r.file) + `&v=${Date.now()}`); } finally { setBusy(false); }
            }}>{busy ? "Enhancing…" : "Enhanced preview"}</button>
            <button className="btn text-red-400" onClick={async () => { await api.deleteRecording(name, n); onRecorded(); }}>Use AI voice</button>
          </>}
          {preview && <audio controls src={preview} className="h-8" />}
        </div>
      )}
      <div className="text-[11px] text-zinc-500">Line {index + 1}: recordings are applied when you build the voice.</div>
    </div>
  );
}
