import { useEffect, useState } from "react";
import { api, gb } from "../api";
import type { Job, RenderView } from "../types";

/** Render tab: readiness checks, render buttons, export checks, record guide. */
export default function Render({ name, jobs, jobsDone }: { name: string; jobs: Job[]; jobsDone: number }) {
  const [r, setR] = useState<RenderView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [guide, setGuide] = useState<string | null>(null);
  const running = jobs.some((j) => j.project === name && (j.status === "running" || j.status === "queued"));
  /** Load the render view. */
  const load = () => api.render(name).then((x) => { setR(x); setGuide(x.guide); }).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, [name, jobsDone]);   // eslint-disable-line react-hooks/exhaustive-deps
  /** Queue a render job. */
  const run = async (action: string) => { try { setErr(null); await api.submit(name, action); } catch (e) { setErr((e as Error).message); } };

  if (!r) return <div className="p-6 text-zinc-500">{err || "Loading…"}</div>;
  if (!r.has_work) return <div className="p-6 text-zinc-400">This part is cleaned up: only the final video is left.</div>;
  const cutOk = r.approvals.cutlist?.valid, scriptOk = r.approvals.script?.valid;
  const gemini = r.engine_hi === "gemini";

  const steps: { label: string; ok: boolean; hint: string }[] = [
    { label: "Cut list approved", ok: !!cutOk, hint: "Cut list tab" },
    { label: "4K cut assembled", ok: r.assembled, hint: "Cut list tab → Assemble" },
    { label: "Script approved", ok: !!scriptOk, hint: "Commentary tab" },
    { label: "Final Gemini voice built", ok: gemini, hint: r.engine_hi === "draft" ? "current voice is the free draft" : "Commentary tab → Build final voice" },
  ];

  return (
    <div className="p-6 overflow-y-auto space-y-6 max-w-4xl">
      <section className="grid grid-cols-4 gap-2">
        {steps.map((s) => (
          <div key={s.label} className={`rounded p-2 text-xs ${s.ok ? "bg-emerald-900/40 text-emerald-300" : "bg-zinc-900 text-zinc-400"}`}>
            <div className="font-medium">{s.ok ? "✓" : "○"} {s.label}</div>
            {!s.ok && <div className="text-zinc-500">{s.hint}</div>}
          </div>
        ))}
      </section>

      {r.reencode.map((w) => <div key={w} className="rounded bg-amber-900/40 text-amber-300 text-sm p-2">⚠ Re-encode: {w}</div>)}

      <section className="space-y-2">
        <h2 className="text-sm font-medium">Render</h2>
        <div className="flex flex-wrap gap-2">
          <button className="btn btn-primary" disabled={running || !(cutOk && scriptOk && gemini && r.assembled)} onClick={() => run("finish_hi")}>
            Render final 4K Hindi video</button>
          <button className="btn" disabled={running || !scriptOk || !r.narration.en} onClick={() => run("finish_en")}>
            English audio track</button>
          <button className="btn" disabled={running} onClick={() => run("draft_en")}>
            Build English voice</button>
          <button className="btn" disabled={running || !r.outputs.some((o) => o.name.includes("_final"))} onClick={() => run("thumbs")}>
            Thumbnail candidates</button>
        </div>
        <div className="text-xs text-zinc-500">Only the Hindi video is rendered. English = audio track (.m4a) + captions for YouTube's extra audio track.</div>
        {err && <div className="text-sm text-red-400">{err}</div>}
      </section>

      {r.checks.map((c) => (
        <section key={c.file}>
          <h2 className="text-sm font-medium mb-1">Export check <span className={c.ok ? "text-emerald-400" : "text-red-400"}>{c.ok ? "PASS" : "FAIL"}</span>
            <span className="text-xs text-zinc-500 ml-2">{c.file}</span></h2>
          <table className="text-sm w-full">
            <tbody>
              {c.rows.map((x) => (
                <tr key={x.name} className="border-b border-zinc-800">
                  <td className={`py-1 w-14 font-medium ${x.ok ? "text-emerald-400" : "text-red-400"}`}>{x.ok ? "PASS" : "FAIL"}</td>
                  <td className="text-zinc-300 w-64">{x.name}</td>
                  <td className="text-zinc-400">{x.value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}

      <section>
        <h2 className="text-sm font-medium mb-1">Output files</h2>
        <table className="text-sm w-full">
          <tbody>
            {r.outputs.map((o) => (
              <tr key={o.name} className="border-b border-zinc-800">
                <td className="py-1">{o.name}</td><td className="text-right text-zinc-500">{gb(o.size)}</td>
              </tr>
            ))}
            {r.outputs.length === 0 && <tr><td className="text-xs text-zinc-500">nothing yet</td></tr>}
          </tbody>
        </table>
      </section>

      <section>
        <div className="flex items-center gap-3 mb-1">
          <h2 className="text-sm font-medium">Record guide (your own voice)</h2>
          <button className="btn" onClick={() => api.recordGuide(name).then((g) => setGuide(g.guide)).catch((e) => setErr(e.message))}>
            {guide ? "Refresh" : "Make guide"}</button>
        </div>
        <div className="text-xs text-zinc-500 mb-1">Every commentary line with its time, mood and text, for recording yourself (record in the Commentary tab).</div>
        {guide && <pre className="text-xs whitespace-pre-wrap bg-zinc-900 rounded p-3 max-h-96 overflow-y-auto">{guide}</pre>}
      </section>
    </div>
  );
}
