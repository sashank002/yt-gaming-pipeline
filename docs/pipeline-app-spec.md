# Pipeline Studio — app spec

*Status: phase 1 built 2026-12-02 (`./vp studio`) · the old review desk (`shared/ui/`) was removed 2026-12-03*

## 1. Why

The `./vp` pipeline works, but day to day it runs through chat and terminal logs. That has caused real problems:

| Problem we hit | How the app fixes it |
|---|---|
| Commentary out of sync with the picture (Part 10: 4 wrong lines; Part 11: a line 23 s after Brian's call) | Lines shown on the video timeline, warnings inline, one click plays any line at its exact moment with the frames around it |
| "progress?" asked again and again | Live job queue with progress bars and time left |
| The strict "no Gemini before final approval" rule depends on memory | The app only unlocks Gemini after the **Approve script** button |
| Risky steps (cleanup, re-encode) | Guard rails in the UI: typed confirmation, the final Hindi video locked, re-encode warnings |
| Upload details spread across files | One upload screen per part with copy buttons and a checklist |

## 2. Goals and non-goals

**Goals**
- One place to see every part and Short, its stage, and what is waiting on the user.
- Review and adjust cut lists, commentary, thumbnails, metadata and Shorts without reading JSON.
- Run every pipeline step with live progress.
- Enforce the channel rules (see §8) in the app itself.

**Non-goals**
- **No AI inside the app.** Editorial work (cut lists, scripts, clip picks) stays with Claude in chat, which writes the JSON in `work/` that the app shows. No LLM API, no extra cost. (Gemini TTS stays, behind the approval gate.)
- **Not a hosted website.** Recordings (10–30 GB), ffmpeg, Whisper, the GPU and the Gemini key stay on this Mac. Nothing is deployed to Vercel or any cloud.
- No video editing beyond what the pipeline already does (no free-form NLE).

## 3. Architecture

```
Browser (Mac, or phone on the same Wi-Fi)
  └── React app (Vite build, static files)
          │  REST + Server-Sent Events
          ▼
FastAPI server  (python, .venv, 127.0.0.1:8766 by default)
  ├── imports shared/scripts/*  (same code as ./vp — no second pipeline)
  ├── job runner (one worker queue, subprocess per job, progress parsed from logs)
  ├── SQLite  (app.db: jobs, approvals, events, Gemini spend)
  └── files on disk as today (raw/, work/*.json, output/)
```

**Decisions**
- **Backend: FastAPI** in the existing venv. It calls the pipeline functions directly, so `./vp` and the app always agree.
- **Frontend: Vite + React + TypeScript.** Not Next.js: there is no server rendering or hosting need, and Next.js would add a second (Node) server next to Python.
- **Controls: shadcn/ui** (stable). UI SDK (vercel-labs/ui, beta) can be tried for individual controls later; nothing core depends on it.
- **Video:** native `<video>` on the 720p proxy, `wavesurfer.js` for the waveform, our own timeline component.
- **Source of truth stays on disk.** `work/cutlist.json`, `voiceover_hi.json`, `clips.json` etc. remain the files Claude and `./vp` use. SQLite only holds app state (jobs, approvals, audit log, spend).
- **Network:** binds to `127.0.0.1`. Optional "phone mode" binds to the LAN with a one-time PIN.

## 4. Screens

### 4.1 Dashboard
- Card per part (GTA 6 Part 1…n) and per Shorts job, with its **stage**: `new → prepped → cut list → script draft → approved → voiced → rendered → uploaded → cleaned`.
- "Waiting on you" list at the top (e.g. *Part 12: approve script*, *Part 11: confirm upload*).
- Disk usage (free space, size per project, Trash), Gemini calls today and money spent this month vs the ₹500 prepaid.
- Running jobs with progress.

### 4.2 New part
- Pick a recording from `~/temp gta 6/` (or drop a file). The app suggests the next series number (`gta 6/12`) and blocks descriptive folder names.
- Hard-links the file into `raw/` (never copies or moves it) and starts **prep**, with live progress (proxy %, transcript, analysis).
- Nudity scan is off by default; a checkbox turns it on when the user says a part needs it.

### 4.3 Cut list
- Proxy player with the chapter list beside it; click a chapter to jump.
- Timeline shows keep segments, chapter markers, and **menu/map/phone stretches** detected in prep. Stretches over `studio.min_cut` (30 s) are highlighted with a keep/cut toggle; shorter ones are kept by default but can be cut with "Cut anyway" after a confirm. Any range can also be cut by hand ("Cut a range").
- Censor boxes (when used) are drawn on the frame; the app warns that a censor **forces a re-encode**.
- "Approve cut list" button.

### 4.4 Commentary editor (most important screen)
- Timeline: video thumbnails, waveform, **game dialogue blocks** from the transcript, and each commentary line as a block at its real placed time (from `vo_hi/report.txt`).
- Line panel: Hinglish caption, Devanagari TTS, English text, mood (dropdown of the 13 moods), over-dialogue toggle, `event_end` marker.
- Click a line: plays from 3 s before, with the narration mixed in (draft or Gemini).
- **Frame strip** for the selected line: frames every 1.5 s from 10 s before the line to its end (the strict sync check, made visible).
- **Inline warnings** from the pipeline report: `LATE` (more than 3 s after its event), `MOVED`, `OVERFLOWS`, `RUNS PAST`, plus app checks:
  - line 1 must be the welcome line with a recap of the previous part
  - every line has a mood
  - no line starts with "Lucia" in Shorts
  - density readout (lines per minute)
- Buttons: **Build free draft** (Parler), **Whisper check** (shows what Whisper heard next to each line), **Approve script**.
- **The user can edit lines here** (decided 2026-12-02): text (Hinglish caption, Devanagari TTS, English), mood, time, over-dialogue, `event_end`; add or delete lines; drag a line on the timeline. Every edit re-runs the timing and sync checks for that line and shows the warnings at once. Claude can still edit the same files from chat; the app reloads when a file changes on disk.
- Edits are written back to `voiceover_hi.json` / `voiceover.json`, logged in the audit log, and clear the script approval (so the final script is always reviewed).
- **Voice per line, both options kept** (decided 2026-12-02):
  - **AI voice:** draft (Parler, free) or final (Gemini, after approval).
  - **Own voice:** record a line in the browser, or record free takes anywhere on the timeline (they may overlap game dialogue; the game dips under them). Preview the enhanced version (noise removal, EQ, slightly deeper), re-record, or switch the line back to AI.
  - Toggle: AI voice on/off for lines without a recording (built in phase 1).

### 4.5 Approval gate
- Approvals are stored per part and per item: cut list, script, clips. A version hash of the JSON file is stored with each approval.
- **Gemini voice (`--final`) is disabled until the script is approved**, and it shows a cost estimate (lines and minutes) first.
- Any edit after approval clears that approval automatically (the hash no longer matches).
- **Final render is disabled** until cut list and script are approved.

### 4.6 Voice and render
- Job queue: voiceover (draft/final), English track, finish, thumbnails. Progress, log tail, cancel.
- After `finish`: the **export check** report as a PASS/FAIL table (resolution, HDR10 metadata, range flag, loudness, stream-copied).
- A visible warning whenever a job would re-encode (cards/overlays/censors), with the reason. Long-form cards stay disabled.

### 4.7 Thumbnails
- Pick frames from the timeline (subtitle-free check: warns if the transcript has dialogue at that moment), tone-mapped 4K still.
- Fields: PART number (locked to the folder number), title, tag (`MISSION · HINDI`), side, focus. Render 3–4 options side by side and mark the chosen one.

### 4.8 Metadata and upload
- Title builder enforcing `GTA 6 Part <n> | <Mission Name> Mission | <hook> | Hindi` (≤100 chars). Mission name comes from the title cards found by OCR in prep (shown with the frame as proof).
- Hinglish and English description (chapters inserted automatically), tags, 3 hashtags in the description, with copy buttons.
- Upload checklist:
  - video file
  - English audio track
  - thumbnail
  - playlist position
  - end screen
  - "Related video" for that part's Shorts
- **"I've uploaded it"** button: moves the part to *uploaded* and enables cleanup.

### 4.9 Shorts board
- Mark clips on the long video's timeline (15–60 s), layout (center/blur/follow), hook, English narration lines with times, title and hashtags.
- 9:16 preview (overlay rendered), Whisper check of the narration.
- **Schedule calendar:** one Short a day at 7 PM IST, auto-filled after the last scheduled date, with a warning when two land on the same day.
- Approve → render → upload sheet. **"Posted"** button enables Shorts cleanup.

### 4.10 Cleanup
- Only enabled after "uploaded" (part) or "posted" (Shorts).
- Shows the dry-run list and the space freed. The user types the part name to confirm.
- `output/<game>_<n>.mp4` is **locked** and can never be selected. Everything goes to the macOS Trash, never hard-deleted.
- Also offers the original recording in `~/temp gta 6/` (same file as `raw/`).

### 4.11 Analytics (phase 4)
- Read-only YouTube Analytics API (OAuth on this Mac): views, impressions, click-through rate, average view duration and retention per video; Shorts vs long.
- Built-in views we already found useful: retention in the first minute, Shorts batch effect, best topics.
- Upload through the API is optional and last. The daily quota and the missing extra-audio-track support mean part of every upload stays manual.

## 5. Data model (SQLite `app.db`)

| Table | Fields |
|---|---|
| `projects` | id, kind (long/shorts), game, number, path, stage, created_at, uploaded_at, cleaned_at |
| `jobs` | id, project_id, action, args, status (queued/running/done/failed/cancelled), progress, started_at, ended_at, log_path |
| `approvals` | project_id, item (cutlist/script/clips), file_hash, approved_at, note |
| `events` | project_id, at, type, detail (audit log of edits, approvals, renders, cleanup) |
| `gemini_usage` | date, calls, seconds, est_cost_inr (replaces `shared/brand/.gemini_usage.json`) |
| `settings` | key, value (port, phone mode, default schedule time, etc.) |

The pipeline's own files stay where they are; the app reads and writes them.

## 6. API (first cut)

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/projects` | list with stage and "waiting on you" |
| POST | `/api/projects` | create part from a recording (hard-link + prep job) |
| GET | `/api/projects/{id}` | full state: cut list, script, report, outputs, approvals |
| PUT | `/api/projects/{id}/cutlist` | save cut list (clears approval) |
| PUT | `/api/projects/{id}/script` | save commentary lines (clears approval) |
| POST | `/api/projects/{id}/approve` | `{item}` → stores approval + hash |
| POST | `/api/projects/{id}/jobs` | `{action}` prep / draft / final / finish_hi / finish_en / thumbs / shorts / metadata / cleanup_dry |
| GET | `/api/jobs/stream` | SSE: job progress and log lines |
| POST | `/api/jobs/{id}/cancel` | cancel |
| GET | `/api/projects/{id}/frames?start&end&every` | frame strip (cached JPEGs) |
| GET | `/api/media?path` | proxy, narration, thumbnails (range requests) |
| POST | `/api/projects/{id}/uploaded` / `/posted` | stage change, enables cleanup |
| POST | `/api/projects/{id}/cleanup` | `{confirm_name}` → Trash (final video protected) |

Server-side guards (not just greyed-out buttons):
- `final` refuses without a matching script approval.
- `finish` refuses without cut list and script approvals.
- `cleanup` refuses before uploaded/posted and never includes `output/<game>_<n>.mp4`.

## 7. Jobs and progress
- One worker runs heavy jobs one at a time (GPU and disk bound); cheap jobs (metadata, frames) run alongside.
- Each job is a subprocess running the same pipeline function. Progress is parsed from the log: ffmpeg `time=`, Whisper segments, TTS lines done / total, render frames. Time left is estimated from history.
- Jobs survive a browser refresh. On server restart, running jobs are marked failed with a "re-run" button.
- macOS notification when a long job finishes.

## 8. Channel rules the app enforces

| Rule | Where |
|---|---|
| Never cut gameplay; only menus/black over 30 s (Claude's rule; the user can override in the Studio with a confirm) | cut list screen |
| Keep all game audio | no mute controls on long-form |
| Nudity scan only when the user asks | new part checkbox |
| Long-form stream-copied; no cards/overlays; censors warn about re-encode | render screen + server |
| VP9 range fix + HDR10 metadata + export check | render (always on) |
| Commentary: welcome + recap line 1, mood on every line, on-screen/just-happened only, reactions within 3 s (`LATE`), human gamer style, no spoilers | commentary editor warnings |
| Free draft first; **Gemini only after script approval** | approval gate + server |
| Only the Hindi video rendered; English as audio track | render actions |
| Title format with exact mission name; no hashtags in long titles | metadata builder |
| PART number = folder number | thumbnails |
| Shorts: feature/secret style, English narration over game audio, 1/day 7 PM IST, no line starting with "Lucia" | Shorts board |
| Cleanup only after upload confirmed; final Hindi video never deleted; Trash only | cleanup screen + server |

## 9. Phases

| Phase | Scope | Done when |
|---|---|---|
| **1** | FastAPI skeleton, project list, job queue with SSE progress, **commentary editor** (timeline, warnings, frame strip, play line, **edit lines**, own-voice recording per line and free takes), approval gate for Gemini | Part 12's script is reviewed and approved in the app; Gemini runs only from the app after approval |
| **2** ✅ built 2026-12-04 | Dashboard, new part flow, cut list screen, render + export check, thumbnails, metadata/upload screen, cleanup, record guide | A full part goes from recording to upload sheet without terminal commands (Part 14 is the first real run) |
| **3** | Shorts board with 9:16 preview and schedule calendar | A week of Shorts planned and rendered in the app |
| **4** | YouTube Analytics (read-only); optional API upload | Per-video retention and click-through visible in the app |

The old review desk (`shared/ui/`, `./vp ui`) was removed on 2026-12-03 (user decision). Features it had that the Studio still
needs: cut list as thumbnails and upload sheets with copy buttons and cleanup (phase 2), record guide (phase 2), Shorts preview
and clip approval (phase 3).

## 10. Decisions and open questions

**Decided (2026-12-02)**
- **Commentary edits:** the user edits lines in the app *and* reviews them; Claude can also edit from chat (§4.4).
- **Own voice:** keep both options, AI voice and the user's own recordings / free takes (§4.4).

**Still open**
1. **Phone access:** should the app be reachable from your phone on home Wi-Fi (with a PIN), or Mac only?
2. **Upload:** stay with manual Studio upload, or add API upload later despite its limits?
3. **Other games:** design for more series than GTA 6 now (RDR2 etc.), or GTA 6 only?
