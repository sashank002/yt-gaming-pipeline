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
