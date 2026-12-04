import type { ProjectSummary } from "../types";

export const STAGE_COLOR: Record<string, string> = {
  new: "bg-zinc-700", prepped: "bg-zinc-600", "cut list": "bg-indigo-700", "script draft": "bg-amber-700",
  approved: "bg-sky-700", voiced: "bg-sky-600", rendered: "bg-emerald-700", uploaded: "bg-emerald-900 text-emerald-200", cleaned: "bg-zinc-800 text-zinc-400",
};

/** Sidebar list of parts, grouped by game, with stage colours. */
export default function ProjectList({ projects, selected, onSelect }: {
  projects: ProjectSummary[]; selected: string | null; onSelect: (n: string) => void;
}) {
  const waiting = projects.filter((p) => p.waiting);
  return (
    <div className="flex-1 overflow-y-auto">
      {waiting.length > 0 && (
        <div className="p-3 border-b border-zinc-800">
          <div className="text-[11px] uppercase tracking-wide text-amber-400 mb-1">Waiting on you</div>
          {waiting.map((p) => (
            <button key={p.name} onClick={() => onSelect(p.name)} className="block w-full text-left text-xs py-1 hover:text-white text-zinc-300">
              <span className="font-medium">Part {p.number}:</span> {p.waiting}
            </button>
          ))}
        </div>
      )}
      <div className="p-2">
        {[...projects].reverse().map((p) => (
          <button key={p.name} onClick={() => onSelect(p.name)}
            className={`w-full flex items-center justify-between px-2 py-1.5 rounded text-sm ${selected === p.name ? "bg-zinc-800" : "hover:bg-zinc-900"}`}>
            <span>{p.game === "gta 6" ? "" : `${p.game} · `}Part {p.number}</span>
            <span className={`chip ${STAGE_COLOR[p.stage] || "bg-zinc-700"}`}>{p.stage}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
