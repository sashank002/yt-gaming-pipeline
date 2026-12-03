import { useEffect, useState } from "react";
import { api } from "./api";
import type { Job, ProjectSummary } from "./types";
import ProjectList from "./components/ProjectList";
import Editor from "./components/Editor";
import JobsPanel from "./components/JobsPanel";

export default function App() {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(() => localStorageGet("studio.project"));
  const [jobs, setJobs] = useState<Job[]>([]);
  const [jobsDone, setJobsDone] = useState(0);   // bumps when any job finishes -> editor reloads

  const reloadProjects = () => api.projects().then(setProjects).catch(() => {});
  useEffect(() => { reloadProjects(); }, []);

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

  const choose = (name: string) => { setSelected(name); localStorageSet("studio.project", name); };

  return (
    <div className="h-screen flex">
      <aside className="w-60 shrink-0 border-r border-zinc-800 flex flex-col">
        <div className="px-4 py-3 border-b border-zinc-800">
          <div className="font-semibold">Pipeline Studio</div>
          <div className="text-xs text-zinc-500">GTA 6 Hindi series</div>
        </div>
        <ProjectList projects={projects} selected={selected} onSelect={choose} />
      </aside>
      <main className="flex-1 min-w-0 flex flex-col">
        {selected ? <Editor key={selected} name={selected} jobs={jobs} jobsDone={jobsDone} onChanged={reloadProjects} />
          : <div className="m-auto text-zinc-500">Pick a part on the left</div>}
      </main>
      <JobsPanel jobs={jobs} />
    </div>
  );
}

function localStorageGet(k: string) { try { return localStorage.getItem(k); } catch { return null; } }
function localStorageSet(k: string, v: string) { try { localStorage.setItem(k, v); } catch { /* private mode */ } }
