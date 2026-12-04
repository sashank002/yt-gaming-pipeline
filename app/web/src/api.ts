import type { CleanupView, CutList, Dashboard, Line, MetadataView, ProjectDetail, ProjectSummary, Recordings, RenderView,
  ThumbsView, Warning } from "./types";

/** Fetch a URL and return its JSON; throws an Error with the server's message on failure. */
async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((data as { error?: string }).error || `HTTP ${r.status}`);
  return data as T;
}
/** Request options for sending a JSON body. */
const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
/** Query string part for a part name. */
const q = (name: string) => `name=${encodeURIComponent(name)}`;

export const api = {
  /** All parts for the sidebar. */
  projects: () => req<ProjectSummary[]>("/api/projects"),
  /** Full detail of one part (Commentary editor). */
  project: (name: string) => req<ProjectDetail>(`/api/project?${q(name)}`),
  /** Save the edited commentary lines. */
  saveScript: (name: string, lines: Line[]) => req<ProjectDetail>(`/api/script?${q(name)}`, json("PUT", { lines })),
  /** Instant warnings for unsaved lines (no TTS). */
  check: (name: string, lines: Line[]) => req<Warning[][]>(`/api/check?${q(name)}`, json("POST", { lines })),
  /** Approve (or undo) the script or the cut list. */
  approve: (name: string, item: "script" | "cutlist", undo = false, note = "") =>
    req<ProjectDetail>("/api/approve", json("POST", { name, item, undo, note })),
  /** Queue a pipeline job, with optional parameters. */
  submit: (name: string, action: string, params?: Record<string, string | number>) =>
    req<{ id: string }>("/api/jobs", json("POST", { name, action, params })),
  /** Cancel or stop a job. */
  cancel: (id: string) => req("/api/jobs/cancel", json("POST", { id })),
  /** Frame strip for a time range. */
  frames: (name: string, start: number, end: number, every = 1.5) =>
    req<{ t: number; file: string }[]>(`/api/frames?${q(name)}&start=${start}&end=${end}&every=${every}`),
  /** Upload the user's recording for one line. */
  record: (name: string, line: number, blob: Blob) =>
    req(`/api/record?${q(name)}&line=${line}`, { method: "POST", headers: { "Content-Type": blob.type }, body: blob }),
  /** Upload a free take at a time. */
  take: (name: string, at: number, blob: Blob) =>
    req(`/api/take?${q(name)}&at=${at}`, { method: "POST", headers: { "Content-Type": blob.type }, body: blob }),
  /** Remove a line recording (kept in myvoice/removed). */
  deleteRecording: (name: string, line: number) => req("/api/delete_recording", json("POST", { name, line })),
  /** Remove a free take (kept in myvoice/removed). */
  deleteTake: (name: string, file: string) => req("/api/delete_take", json("POST", { name, file })),
  /** Make an enhanced preview of a recording or take. */
  enhance: (name: string, opts: { line?: number; take?: string }) =>
    req<{ file: string }>("/api/enhance", json("POST", { name, ...opts })),
  /** AI voice on/off for lines without a recording. */
  voiceSettings: (name: string, ai_lines: boolean) => req("/api/voice_settings", json("POST", { name, ai_lines })),
  // phase 2
  dashboard: () => req<Dashboard>("/api/dashboard"),
  /** Recordings for the New part screen. */
  recordings: () => req<Recordings>("/api/recordings"),
  /** Create the next part from a recording. */
  newPart: (game: string, number: number, path: string, nudity: boolean) =>
    req<{ name: string; job: string }>("/api/new_part", json("POST", { game, number, path, nudity })),
  /** Cut list tab data. */
  cutlist: (name: string) => req<CutList>(`/api/cutlist?${q(name)}`),
  /** Cut or restore a range; override = cut a short range anyway. */
  cutStretch: (name: string, start: number, end: number, cut: boolean, override = false, reason?: string) =>
    req<CutList>("/api/cutlist/stretch", json("POST", { name, start, end, cut, override, reason })),
  /** Small proxy frames at source times. */
  proxyFrames: (name: string, times: number[]) =>
    req<{ t: number; file: string }[]>("/api/proxy_frames", json("POST", { name, times })),
  /** Render tab data. */
  render: (name: string) => req<RenderView>(`/api/render?${q(name)}`),
  /** Build and return myvoice/GUIDE.md. */
  recordGuide: (name: string) => req<{ guide: string }>("/api/record_guide", json("POST", { name })),
  /** Thumbnails tab data. */
  thumbs: (name: string) => req<ThumbsView>(`/api/thumbs?${q(name)}`),
  /** Grab a full 4K still at an assembled time. */
  still: (name: string, t: number) => req<{ file: string; warning: string | null }>("/api/still", json("POST", { name, t })),
  /** Upload tab data. */
  metadata: (name: string) => req<MetadataView>(`/api/metadata?${q(name)}`),
  /** Save the manual upload checklist. */
  checklist: (name: string, items: Record<string, boolean>) => req("/api/checklist", json("POST", { name, items })),
  /** Mark the part uploaded (or undo). */
  uploaded: (name: string, undo = false) => req<MetadataView>("/api/uploaded", json("POST", { name, undo })),
  /** Cleanup dry run. */
  cleanup: (name: string) => req<CleanupView>(`/api/cleanup?${q(name)}`),
};

/** Bytes -> '4.2 GB'. */
export const gb = (n: number | null | undefined) =>
  n == null ? "n/a" : n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : `${Math.round(n / 1e6)} MB`;

/** URL that serves a file from the part folder. */
export const media = (name: string, path: string) => `/media?${q(name)}&path=${encodeURIComponent(path)}`;

/** Seconds -> 'm:ss.s'. */
export const fmt = (t: number | null | undefined) => {
  if (t == null || isNaN(t)) return "";
  const m = Math.floor(t / 60);
  return `${m}:${(t - m * 60).toFixed(1).padStart(4, "0")}`;
};
/** 'm:ss' (or 'h:m:ss') text -> seconds; null if invalid. */
export const parseTime = (s: string): number | null => {
  if (!s.trim()) return null;
  const parts = s.trim().split(":").map(Number);
  if (parts.some(isNaN)) return null;
  return parts.reduce((a, x) => a * 60 + x, 0);
};
