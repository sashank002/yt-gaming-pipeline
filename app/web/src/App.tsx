import { useEffect, useState } from "react";
import { api } from "./api";
import type { Job, ProjectSummary } from "./types";
import ProjectList from "./components/ProjectList";
import Editor from "./components/Editor";
import JobsPanel from "./components/JobsPanel";
import Dashboard from "./components/Dashboard";
import NewPart from "./components/NewPart";
import CutList from "./components/CutList";
import Render from "./components/Render";
import Thumbnails from "./components/Thumbnails";
import Upload from "./components/Upload";
import Cleanup from "./components/Cleanup";

const TABS = [
  ["cut", "Cut list"], ["script", "Commentary"], ["render", "Render"], ["thumbs", "Thumbnails"], ["upload", "Upload"], ["cleanup", "Cleanup"],
] as const;
type Tab = typeof TABS[number][0];
type View = { kind: "dashboard" } | { kind: "new" } | { kind: "part"; name: string; tab: Tab };

/** The whole app: sidebar (Dashboard, New part, parts list), the open screen, and the live jobs panel. */
export default function App() {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [view, setView] = useState<View>(() => {
    try { return JSON.parse(localStorage.getItem("studio.view") || "") as View; } catch { return { kind: "dashboard" }; }
  });
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobsDone, setJobsDone] = useState(0);   // bumps when any job finishes -> screens reload

  /** Reload the parts list. */
  const reloadProjects = () => api.projects().then(setProjects).catch(() => {});
  useEffect(() => { reloadProjects(); }, []);
  useEffect(() => { try { localStorage.setItem("studio.view", JSON.stringify(view)); } catch { /* private mode */ } }, [view]);

  useEffect(() => {   // live job progress (Server-Sent Events)
    const es = new EventSource("/api/jobs/stream");
    let lastFinished = "";
    es.onmessage = (e) => {
      const list: Job[] = JSON.parse(e.data);
      setJobs(list);
      const finished = list.filter((j) => j.ended_at).map((j) => j.id + j.status).join(",");
      if (finished !== lastFinished) { lastFinished = finished; setJobsDone((x) => x + 1); reloadProjects(); }
    };
    return () => es.close();
  }, []);

  /** Open a part on a tab. */
  const open = (name: string, tab: string = "script") => setView({ kind: "part", name, tab: tab as Tab });
  const selected = view.kind === "part" ? view.name : null;
  const sel = projects.find((p) => p.name === selected);

  return (
    <div className="h-screen flex">
      <aside className="w-60 shrink-0 border-r border-zinc-800 flex flex-col">
        <div className="px-4 py-3 border-b border-zinc-800">
          <div className="font-semibold">Pipeline Studio</div>
          <div className="text-xs text-zinc-500">GTA 6 Hindi series</div>
        </div>
        <div className="p-2 border-b border-zinc-800 flex gap-1">
          <button className={`btn flex-1 ${view.kind === "dashboard" ? "bg-zinc-700" : ""}`} onClick={() => setView({ kind: "dashboard" })}>Dashboard</button>
          <button className={`btn flex-1 ${view.kind === "new" ? "bg-zinc-700" : ""}`} onClick={() => setView({ kind: "new" })}>+ New part</button>
        </div>
        <ProjectList projects={projects} selected={selected} onSelect={(n) => open(n, view.kind === "part" ? view.tab : "script")} />
      </aside>
      <main className="flex-1 min-w-0 flex flex-col">
        {view.kind === "dashboard" && <Dashboard jobs={jobs} jobsDone={jobsDone} onOpen={open} onNew={() => setView({ kind: "new" })} />}
        {view.kind === "new" && <NewPart onCreated={(n) => { reloadProjects(); open(n, "cut"); }} />}
        {view.kind === "part" && (
          <>
            <nav className="flex items-center gap-1 px-3 pt-2 border-b border-zinc-800 overflow-x-auto whitespace-nowrap shrink-0">
              <span className="font-semibold mr-3">{view.name.replace("gta 6/", "Part ")}</span>
              {TABS.map(([k, label]) => (
                <button key={k} onClick={() => setView({ ...view, tab: k })}
                  className={`px-3 py-1.5 text-sm rounded-t ${view.tab === k ? "bg-zinc-800 text-white" : "text-zinc-400 hover:text-white"}`}>{label}</button>
              ))}
              {sel && <span className="ml-auto text-xs text-zinc-500">{sel.stage}</span>}
            </nav>
            <div className="flex-1 min-h-0 flex flex-col">
              {view.tab === "cut" && <CutList key={view.name} name={view.name} jobs={jobs} jobsDone={jobsDone} />}
              {view.tab === "script" && <Editor key={view.name} name={view.name} jobs={jobs} jobsDone={jobsDone} onChanged={reloadProjects} />}
              {view.tab === "render" && <Render key={view.name} name={view.name} jobs={jobs} jobsDone={jobsDone} />}
              {view.tab === "thumbs" && <Thumbnails key={view.name} name={view.name} jobs={jobs} jobsDone={jobsDone} />}
              {view.tab === "upload" && <Upload key={view.name} name={view.name} jobsDone={jobsDone} onChanged={reloadProjects} />}
              {view.tab === "cleanup" && <Cleanup key={view.name} name={view.name} jobs={jobs} jobsDone={jobsDone} />}
            </div>
          </>
        )}
      </main>
      <JobsPanel jobs={jobs} />
    </div>
  );
}
