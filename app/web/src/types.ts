export type Level = "error" | "warn" | "info";
export interface Warning { level: Level; code: string; text: string }
export interface Placed { start: number; end: number; speed: number; note: string }

export interface Line {
  n?: number;            // 1-based index in the saved file (undefined for new, unsaved lines)
  orig_n?: number | null;
  at: number;
  until: number | null;
  event_end: number | null;
  mood: string;
  over_dialogue: boolean;
  tts_hi: string;
  caption_hi: string;
  text_en: string;
  recording?: string | null;
  placed_hi?: Placed | null;
  placed_en?: Placed | null;
  warnings?: Warning[];
  timing?: "exact" | "estimate";
}

export interface Approval { approved_at: string; note: string; valid: boolean }

export interface ProjectDetail {
  name: string;
  stage: string;
  duration: number;
  chapters: { at: number; title: string }[];
  has_proxy: boolean;
  narration: { hi: boolean; en: boolean };
  stale: { hi: boolean; en: boolean };
  lines: Line[];
  dialogue: [number, number][];
  density: number | null;
  approvals: { cutlist: Approval | null; script: Approval | null };
  takes: { at: number; file: string }[];
  voice_settings: { ai_lines: boolean };
  outputs: { name: string; size: number }[];
  gemini_today: { calls: number; limit: number | null };
  events: { at: string; type: string; detail: Record<string, unknown> }[];
}

export interface ProjectSummary {
  name: string; game: string; number: string; kind: string; stage: string; waiting: string | null; shorts: boolean;
}

export interface Job {
  id: string; project: string; action: string; label: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled";
  progress: number | null; step: string; started_at: string; ended_at: string | null; log_tail: string;
}

export const MOODS = ["warm", "funny", "excited", "action", "tense", "serious", "emotional", "mystery", "scary",
  "calm", "curious", "victory", "sarcastic"];

// ---------------------------------------------------------------- phase 2

export interface Flag { at: string; note: string }

export interface Dashboard {
  parts: (ProjectSummary & { size: number | null; uploaded: Flag | null })[];
  shorts: { name: string; rendered: number; has_work: boolean; size: number | null }[];
  disk: { free: number; total: number; trash: number | null };
  gemini_today: { calls: number; limit: number | null };
  waiting: { name: string; number: string; text: string }[];
}

export interface Recording { path: string; name: string; folder: string; size: number; modified: string; linked_to: string | null }
export interface Recordings { files: Recording[]; games: string[]; next: Record<string, number> }

export interface CutList {
  exists: boolean;
  keep: { start: number; end: number; label: string; chapter: string | null }[];
  cuts: { start: number; end: number; reason: string }[];
  min_cut: number;
  chapters: { at: number; title: string }[];
  censor: { start: string | number; end: string | number; mode: string; track?: unknown; box?: number[] }[];
  stretches: { start: number; end: number; length: number; cuttable: boolean; cut: boolean }[];
  source_duration: number | null; has_proxy: boolean; assembled: boolean; approval: Approval | null;
}

export interface ExportCheck { file: string; ok: boolean; rows: { ok: boolean; name: string; value: string }[] }
export interface RenderView {
  assembled: boolean; narration: { hi: boolean; en: boolean }; engine_hi: string | null;
  approvals: { cutlist: Approval | null; script: Approval | null };
  reencode: string[]; checks: ExportCheck[]; outputs: { name: string; size: number }[]; guide: string | null; has_work: boolean;
}

export interface ThumbsView { thumbnails: string[]; stills: string[]; candidates: string[]; part: string; duration: number | null; has_proxy: boolean }

export interface MetadataView {
  markdown: string | null; titles: { title: string; issues: string[] }[];
  auto: Record<string, boolean>; manual: Record<string, boolean>; uploaded: Flag | null; has_shorts: boolean; stage: string;
}

export interface CleanupView {
  ok: boolean; text: string; keep: string | null; items: { path: string; size: string }[]; frees: string | null;
  uploaded: Flag | null; stage: string;
}
