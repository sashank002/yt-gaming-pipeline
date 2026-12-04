import { useEffect, useState } from "react";
import { api } from "../api";
import type { MetadataView } from "../types";

const AUTO: Record<string, string> = {
  video: "Hindi 4K video rendered", english_audio: "English audio track (.m4a)", thumbnail: "Thumbnail rendered",
  chapters: "Chapters file", metadata: "metadata.md written",
};
const MANUAL: Record<string, string> = {
  thumbnail_set: "Thumbnail set in YouTube Studio", audio_track_added: "English audio track added (Languages → Add audio)",
  chapters_in_desc: "Description with chapters pasted", playlist: "Added to the series playlist, in order",
  end_screen: "End screen → previous / next part", related_video: "This part's Shorts link to it (Related video)",
};

/** Upload tab: metadata with Copy buttons, title checks, checklists, 'I've uploaded it'. */
export default function Upload({ name, jobsDone, onChanged }: { name: string; jobsDone: number; onChanged: () => void }) {
  const [m, setM] = useState<MetadataView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  /** Load the metadata view. */
  const load = () => api.metadata(name).then(setM).catch((e) => setErr(e.message));
  useEffect(() => { load(); }, [name, jobsDone]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!m) return <div className="p-6 text-zinc-500">{err || "Loading…"}</div>;

  /** Tick or untick a manual checklist item. */
  const toggle = (k: string) => {
    const items = { ...m.manual, [k]: !m.manual[k] };
    setM({ ...m, manual: items });
    api.checklist(name, items).catch((e) => setErr(e.message));
  };
  /** Set or undo the uploaded flag. */
  const mark = async (undo: boolean) => {
    try { setM(await api.uploaded(name, undo)); onChanged(); } catch (e) { setErr((e as Error).message); }
  };
  const allAuto = Object.values(m.auto).every(Boolean);

  return (
    <div className="flex-1 min-h-0 flex">
      <div className="flex-1 min-w-0 overflow-y-auto p-6">
        {m.markdown ? <Markdown text={m.markdown} titles={m.titles} />
          : <div className="text-sm text-zinc-400">No <code>output/metadata.md</code> yet. Ask Claude in chat to write the titles, descriptions and tags.</div>}
      </div>
      <aside className="w-80 shrink-0 border-l border-zinc-800 p-4 space-y-4 text-sm overflow-y-auto">
        <div>
          <h3 className="text-xs uppercase tracking-wide text-zinc-400 mb-1">Files</h3>
          {Object.entries(AUTO).map(([k, label]) => (
            <div key={k} className={m.auto[k] ? "text-emerald-400" : "text-zinc-500"}>{m.auto[k] ? "✓" : "○"} {label}</div>
          ))}
        </div>
        <div>
          <h3 className="text-xs uppercase tracking-wide text-zinc-400 mb-1">In YouTube Studio</h3>
          {Object.entries(MANUAL).filter(([k]) => k !== "related_video" || m.has_shorts).map(([k, label]) => (
            <label key={k} className="flex gap-2 items-start py-0.5 cursor-pointer">
              <input type="checkbox" className="mt-1" checked={!!m.manual[k]} onChange={() => toggle(k)} /> <span>{label}</span>
            </label>
          ))}
        </div>
        <hr className="border-zinc-800" />
        {m.uploaded ? (
          <div className="space-y-2">
            <div className="text-emerald-400">Uploaded (confirmed {m.uploaded.at.replace("T", " ")})</div>
            <div className="text-xs text-zinc-500">Cleanup is now enabled (Cleanup tab).</div>
            <button className="btn w-full" onClick={() => mark(true)}>Undo “uploaded”</button>
          </div>
        ) : (
          <div className="space-y-2">
            <button className="btn btn-good w-full" disabled={!m.auto.video} onClick={() => mark(false)}>I've uploaded it</button>
            {!allAuto && m.auto.video && <div className="text-xs text-amber-400">Some files above are missing.</div>}
            <div className="text-xs text-zinc-500">Marks the part as uploaded and enables cleanup. Nothing is deleted here.</div>
          </div>
        )}
        {err && <div className="text-xs text-red-400">{err}</div>}
      </aside>
    </div>
  );
}

/** Minimal markdown: headings, quotes, paragraphs, and ``` blocks with a Copy button each (the upload sheet rule). */
function Markdown({ text, titles }: { text: string; titles: MetadataView["titles"] }) {
  const parts = text.split(/```\n?([\s\S]*?)\n?```/g);   // odd indexes = code blocks
  return (
    <div className="space-y-2 max-w-3xl">
      {parts.map((p, i) => i % 2 === 1
        ? <CopyBlock key={i} text={p} issues={titles.find((t) => t.title === p.trim())?.issues} />
        : <Prose key={i} text={p} />)}
    </div>
  );
}

/** Show plain markdown text (headings, lists). */
function Prose({ text }: { text: string }) {
  return (
    <>
      {text.split("\n").filter((l) => l.trim()).map((l, i) => {
        const clean = l.replace(/\*\*(.+?)\*\*/g, "$1").replace(/`(.+?)`/g, "$1");
        if (l.startsWith("# ")) return <h1 key={i} className="text-xl font-semibold pt-2">{clean.slice(2)}</h1>;
        if (l.startsWith("## ")) return <h2 key={i} className="text-base font-semibold pt-3">{clean.slice(3)}</h2>;
        if (l.startsWith("### ")) return <h3 key={i} className="text-sm font-semibold pt-2">{clean.slice(4)}</h3>;
        if (l.startsWith(">")) return <div key={i} className="border-l-2 border-amber-600 pl-2 text-xs text-zinc-400">{clean.replace(/^>\s?/, "")}</div>;
        return <div key={i} className="text-sm text-zinc-300">{clean}</div>;
      })}
    </>
  );
}

/** A code block with a Copy button and any title issues. */
function CopyBlock({ text, issues }: { text: string; issues?: string[] }) {
  const [done, setDone] = useState(false);
  /** Copy the text to the clipboard. */
  const copy = () => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1200); });
  return (
    <div>
      <div className="relative group rounded bg-zinc-900 border border-zinc-800">
        <pre className="text-sm whitespace-pre-wrap p-3 pr-20">{text}</pre>
        <button onClick={copy} className={`absolute top-2 right-2 btn ${done ? "btn-good" : ""}`}>{done ? "Copied" : "Copy"}</button>
      </div>
      {issues && issues.length > 0 && <div className="text-xs text-amber-400 mt-0.5">{issues.join(" · ")}</div>}
      {issues && issues.length === 0 && <div className="text-xs text-emerald-500 mt-0.5">title format OK · {text.trim().length}/100</div>}
    </div>
  );
}
