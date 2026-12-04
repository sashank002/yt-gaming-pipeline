import { useRef, useState } from "react";
import { api, fmt, media } from "../api";

/** Free takes: the user's voice recorded at any moment (may overlap game dialogue; the game dips under it). */
export default function Takes({ name, time, takes, aiLines, onChanged, onSeek }: {
  name: string; time: number; takes: { at: number; file: string }[]; aiLines: boolean;
  onChanged: () => void; onSeek: (t: number) => void;
}) {
  const [rec, setRec] = useState<MediaRecorder | null>(null);
  const startAt = useRef(0);
  const chunks = useRef<Blob[]>([]);
  /** Start recording a take at the current time. */
  const start = async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false } });
    const mr = new MediaRecorder(stream);
    chunks.current = [];
    startAt.current = time;
    mr.ondataavailable = (e) => chunks.current.push(e.data);
    mr.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      await api.take(name, startAt.current, new Blob(chunks.current, { type: mr.mimeType.split(";")[0] }));
      setRec(null); onChanged();
    };
    mr.start(); setRec(mr);
  };
  return (
    <div className="space-y-1.5">
      <div className="text-xs text-zinc-500 pt-2 border-t border-zinc-800">My voice: free takes</div>
      {rec ? <button className="btn btn-warn w-full" onClick={() => rec.stop()}>■ Stop take</button>
        : <button className="btn w-full" onClick={start}>● Take at {fmt(time)}</button>}
      {takes.map((t) => (
        <div key={t.file} className="flex items-center gap-1 text-xs">
          <button className="text-sky-400 hover:underline tabular-nums" onClick={() => onSeek(t.at)}>{fmt(t.at)}</button>
          <audio controls src={media(name, `work/myvoice/${t.file}`)} className="h-6 w-24" />
          <button className="text-red-400" title="remove (kept in myvoice/removed)" onClick={async () => { await api.deleteTake(name, t.file); onChanged(); }}>✕</button>
        </div>
      ))}
      <label className="flex items-center gap-2 text-xs pt-1">
        <input type="checkbox" checked={aiLines} onChange={async (e) => { await api.voiceSettings(name, e.target.checked); onChanged(); }} />
        AI voice for lines I didn't record
      </label>
    </div>
  );
}
