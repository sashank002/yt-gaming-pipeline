import type { Line, ProjectDetail, ProjectSummary, Warning } from "./types";

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((data as { error?: string }).error || `HTTP ${r.status}`);
  return data as T;
}
const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
const q = (name: string) => `name=${encodeURIComponent(name)}`;

export const api = {
  projects: () => req<ProjectSummary[]>("/api/projects"),
  project: (name: string) => req<ProjectDetail>(`/api/project?${q(name)}`),
  saveScript: (name: string, lines: Line[]) => req<ProjectDetail>(`/api/script?${q(name)}`, json("PUT", { lines })),
  check: (name: string, lines: Line[]) => req<Warning[][]>(`/api/check?${q(name)}`, json("POST", { lines })),
  approve: (name: string, item: "script" | "cutlist", undo = false, note = "") =>
    req<ProjectDetail>("/api/approve", json("POST", { name, item, undo, note })),
  submit: (name: string, action: string) => req<{ id: string }>("/api/jobs", json("POST", { name, action })),
  cancel: (id: string) => req("/api/jobs/cancel", json("POST", { id })),
  frames: (name: string, start: number, end: number, every = 1.5) =>
    req<{ t: number; file: string }[]>(`/api/frames?${q(name)}&start=${start}&end=${end}&every=${every}`),
  record: (name: string, line: number, blob: Blob) =>
    req(`/api/record?${q(name)}&line=${line}`, { method: "POST", headers: { "Content-Type": blob.type }, body: blob }),
  take: (name: string, at: number, blob: Blob) =>
    req(`/api/take?${q(name)}&at=${at}`, { method: "POST", headers: { "Content-Type": blob.type }, body: blob }),
  deleteRecording: (name: string, line: number) => req("/api/delete_recording", json("POST", { name, line })),
  deleteTake: (name: string, file: string) => req("/api/delete_take", json("POST", { name, file })),
  enhance: (name: string, opts: { line?: number; take?: string }) =>
    req<{ file: string }>("/api/enhance", json("POST", { name, ...opts })),
  voiceSettings: (name: string, ai_lines: boolean) => req("/api/voice_settings", json("POST", { name, ai_lines })),
};

export const media = (name: string, path: string) => `/media?${q(name)}&path=${encodeURIComponent(path)}`;

export const fmt = (t: number | null | undefined) => {
  if (t == null || isNaN(t)) return "";
  const m = Math.floor(t / 60);
  return `${m}:${(t - m * 60).toFixed(1).padStart(4, "0")}`;
};
export const parseTime = (s: string): number | null => {
  if (!s.trim()) return null;
  const parts = s.trim().split(":").map(Number);
  if (parts.some(isNaN)) return null;
  return parts.reduce((a, x) => a * 60 + x, 0);
};
