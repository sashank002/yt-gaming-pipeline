import { useEffect, useState } from "react";
import { api } from "../api";
import type { CleanupView, Job } from "../types";

/** Cleanup tab: dry-run list; Move to Trash only after upload and typing the part name. */
export default function Cleanup({ name, jobs, jobsDone }: { name: string; jobs: Job[]; jobsDone: number }) {
  const [c, setC] = useState<CleanupView | null>(null);
  const [typed, setTyped] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const running = jobs.some((j) => j.project === name && (j.status === "running" || j.status === "queued"));
  useEffect(() => { setC(null); api.cleanup(name).then(setC).catch((e) => setErr(e.message)); }, [name, jobsDone]);

  /** Start the cleanup job with the typed confirmation. */
  const go = async () => {
    try { setErr(null); await api.submit(name, "cleanup", { confirm: typed }); setTyped(""); }
    catch (e) { setErr((e as Error).message); }
  };

  if (!c) return <div className="p-6 text-zinc-500">{err || "Working out what can go (dry run)…"}</div>;
  if (c.stage === "cleaned") return <div className="p-6 text-zinc-400">Already cleaned: only the final video is left.</div>;

  return (
    <div className="p-6 overflow-y-auto space-y-4 max-w-3xl">
      <h2 className="text-lg font-semibold">Cleanup</h2>
      {!c.uploaded && (
        <div className="rounded bg-zinc-900 p-3 text-sm text-zinc-300">
          Locked until the part is uploaded. Mark it in the <b>Upload</b> tab (“I've uploaded it”).
        </div>
      )}
      {!c.ok && <pre className="text-xs text-red-400 whitespace-pre-wrap">{c.text}</pre>}
      {c.ok && (
        <>
          <div className="rounded bg-emerald-900/30 p-3 text-sm">
            <div className="text-xs text-emerald-400 uppercase tracking-wide">Kept forever (locked)</div>
            <div>{c.keep}</div>
          </div>
          <div>
            <div className="text-xs text-zinc-400 uppercase tracking-wide mb-1">Moves to the Trash (restorable until you empty it)</div>
            <table className="text-sm w-full">
              <tbody>
                {c.items.map((x) => (
                  <tr key={x.path} className="border-b border-zinc-800">
                    <td className="py-1 break-all">{x.path}</td><td className="text-right text-zinc-500 w-20">{x.size}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="text-sm mt-2">Frees about <b>{c.frees}</b> once the Trash is emptied.</div>
            <div className="text-xs text-zinc-500">Shorts made from this recording must be rendered before cleanup.</div>
          </div>
          <div className="space-y-2">
            <label className="block text-sm">Type <code className="bg-zinc-800 px-1 rounded">{name}</code> to confirm
              <input className="block mt-1 w-60" value={typed} onChange={(e) => setTyped(e.target.value)} disabled={!c.uploaded} />
            </label>
            <button className="btn btn-warn" disabled={!c.uploaded || typed !== name || running} onClick={go}>Move to Trash</button>
          </div>
        </>
      )}
      {err && <div className="text-sm text-red-400">{err}</div>}
    </div>
  );
}
