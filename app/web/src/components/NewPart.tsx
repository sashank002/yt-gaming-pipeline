import { useEffect, useState } from "react";
import { api, gb } from "../api";
import type { Recordings } from "../types";

/** New part screen: pick a recording, game and the next number, then create (hard link + prep). */
export default function NewPart({ onCreated }: { onCreated: (name: string) => void }) {
  const [r, setR] = useState<Recordings | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [game, setGame] = useState("gta 6");
  const [num, setNum] = useState<number>(0);
  const [nudity, setNudity] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  /** Load recordings and next numbers. */
  const load = () => api.recordings().then((x) => {
    setR(x);
    const g = x.games.includes("gta 6") ? "gta 6" : x.games[0];
    setGame(g); setNum(x.next[g] || 1);
  }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, []);

  /** Create the part. */
  const create = async () => {
    if (!pick) return;
    setBusy(true); setErr(null);
    try { const res = await api.newPart(game, num, pick, nudity); onCreated(res.name); }
    catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  };

  if (!r) return <div className="p-6 text-zinc-500">{err || "Loading…"}</div>;
  const free = r.files.filter((f) => !f.linked_to);
  const used = r.files.filter((f) => f.linked_to);

  return (
    <div className="p-6 overflow-y-auto space-y-5 max-w-3xl">
      <h1 className="text-xl font-semibold">New part</h1>
      <section className="space-y-2">
        <div className="flex justify-between items-baseline">
          <h2 className="text-sm font-medium">1. Pick the recording</h2>
          <button className="text-xs text-zinc-400 hover:text-white" onClick={load}>Refresh</button>
        </div>
        {free.length === 0 && (
          <div className="rounded bg-zinc-900 p-3 text-sm text-zinc-400">
            No new recordings. Drop the PS5 file in <code>~/temp gta 6/</code> (or the game folder) and press Refresh.
          </div>
        )}
        {free.map((f) => (
          <label key={f.path} className={`flex items-center gap-3 rounded p-2 cursor-pointer ${pick === f.path ? "bg-sky-900/50 ring-1 ring-sky-600" : "bg-zinc-900 hover:bg-zinc-800"}`}>
            <input type="radio" name="rec" checked={pick === f.path} onChange={() => setPick(f.path)} />
            <span className="flex-1 truncate text-sm">{f.name}</span>
            <span className="text-xs text-zinc-500">{f.folder}</span>
            <span className="text-xs text-zinc-400 w-16 text-right">{gb(f.size)}</span>
            <span className="text-xs text-zinc-500 w-32 text-right">{f.modified}</span>
          </label>
        ))}
        {used.length > 0 && (
          <details className="text-xs text-zinc-500">
            <summary className="cursor-pointer">{used.length} recording(s) already in a part</summary>
            {used.map((f) => <div key={f.path} className="py-0.5">{f.name} → {f.linked_to}</div>)}
          </details>
        )}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium">2. Folder</h2>
        <div className="flex items-center gap-2 text-sm">
          <select value={game} onChange={(e) => { setGame(e.target.value); setNum(r.next[e.target.value] || 1); }}>
            {r.games.map((g) => <option key={g}>{g}</option>)}
          </select>
          <span>/</span>
          <input type="number" className="w-20" value={num} onChange={(e) => setNum(Number(e.target.value))} />
          <span className="text-xs text-zinc-500">next in the series: {r.next[game]} (numbers only, never a description)</span>
        </div>
        {num !== r.next[game] && <div className="text-xs text-amber-400">The next number in the series is {r.next[game]}.</div>}
      </section>

      <section className="space-y-2">
        <h2 className="text-sm font-medium">3. Options</h2>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={nudity} onChange={(e) => setNudity(e.target.checked)} />
          Run the nudity scan after prep <span className="text-xs text-zinc-500">(only when you know this part has nudity)</span>
        </label>
      </section>

      <div className="text-xs text-zinc-500">
        The recording is hard-linked into <code>{game}/{num}/raw/</code> (no copy, the original stays untouched), then prep starts:
        HDR check, 720p proxy, transcript, analysis, overview sheets.
      </div>
      {err && <div className="text-sm text-red-400">{err}</div>}
      <button className="btn btn-primary" disabled={!pick || busy || num !== r.next[game]} onClick={create}>
        {busy ? "Creating…" : `Create Part ${num} and start prep`}
      </button>
    </div>
  );
}
