# 3. Pipeline Studio (the app)

`./vp studio` → http://127.0.0.1:8766. Spec: [docs/pipeline-app-spec.md](../pipeline-app-spec.md).

```
app/
├── server/                 Python, FastAPI. Imports shared/scripts directly (same code as ./vp).
│   ├── __init__.py         package marker
│   ├── main.py             HTTP API: routes, media streaming, own-voice endpoints, serves the built web app
│   ├── projects.py         reads/writes project files: list + stages, detail, checks, saving the script, frames
│   ├── part.py             phase 2: dashboard, new part, cut list, render/export check, thumbnails, upload, cleanup
│   ├── jobs.py             job queue: runs ./vp as subprocesses, progress parsing, the approval gate
│   └── store.py            SQLite (app/app.db): approvals with file hashes, flags (uploaded), jobs, audit log
├── web/                    TypeScript, React 19, Vite 6, Tailwind 4
│   ├── package.json        deps + scripts (dev, build)
│   ├── vite.config.ts      React + Tailwind plugins; dev proxy /api and /media → :8766
│   ├── tsconfig.json       strict TS, bundler resolution, no emit (Vite builds)
│   ├── index.html          root div + /src/main.tsx
│   ├── src/
│   │   ├── main.tsx        mounts <App/> in StrictMode
│   │   ├── index.css       Tailwind import + base input/button classes (.btn, .chip)
│   │   ├── types.ts        TS types mirroring the API JSON + MOODS list
│   │   ├── api.ts          fetch wrappers for every endpoint + time helpers
│   │   ├── App.tsx         layout, views (dashboard / new part / part tabs), SSE job stream
│   │   └── components/
│   │       ├── ProjectList.tsx  left sidebar: parts + stage chips + "Waiting on you"
│   │       ├── Dashboard.tsx    stage cards, waiting list, disk, Gemini calls, Shorts jobs
│   │       ├── NewPart.tsx      pick a recording, series number, hard-link + prep (nudity optional)
│   │       ├── CutList.tsx      keeps as thumbnails, chapters, stretches (cut/restore, Cut anyway), cut a range, approve, assemble
│   │       ├── Render.tsx       readiness steps, render buttons, export check table, outputs, record guide
│   │       ├── Thumbnails.tsx   moment picker, 4K still grab, background pick, thumbnail render
│   │       ├── Upload.tsx       metadata.md with a Copy button per block, title checks, checklist, "I've uploaded it"
│   │       ├── Cleanup.tsx      dry-run list, typed confirm, Trash (locked until uploaded)
│   │       ├── Editor.tsx       the commentary editor screen (state owner) + LineTable
│   │       ├── Timeline.tsx     zoomable timeline: dialogue, commentary blocks, chapters, playhead, drag
│   │       ├── LineEditor.tsx   right panel: fields of one line, warnings, own-voice recorder
│   │       ├── FrameStrip.tsx   frames from 10 s before a line to its end (sync check)
│   │       ├── Takes.tsx        free takes (own voice at any moment) + AI-on/off toggle
│   │       └── JobsPanel.tsx    right edge: live jobs, progress, cancel, log
│   └── dist/               build output (npm run build), served by FastAPI
└── app.db                  created on first start
```

## 3.1 How the pieces talk

```
Browser (React)                                   FastAPI (uvicorn, 1 process)                  disk
─────────────────────────────────────────────    ──────────────────────────────────────────    ─────────────────────────
App: EventSource /api/jobs/stream  ◄──── SSE ──── job_stream(): sends jobs.snapshot() when      JOBS dict (memory)
                                                  jobs._version changes (checked every 0.5 s)
Editor: GET /api/project?name=… ───────────────►  projects.detail() ──────────────────────────► work/*.json, vo_hi/report.txt,
        PUT /api/script ───────────────────────►  projects.save_script() ─────────────────────► voiceover_hi.json, voiceover.json
        POST /api/check (debounced 400 ms) ────►  projects.check_lines()                          (no write)
        POST /api/approve ─────────────────────►  store.approve() + work/approvals.json ──────► app.db, approvals.json
        POST /api/jobs {action} ───────────────►  jobs.submit() → guard() → queue ─────────────► subprocess ./vp …
<video src=/media?…proxy.mp4> ─ Range ─────────►  media(): 206 partial content                   work/proxy.mp4
<audio src=/media?…narration.wav>
FrameStrip: GET /api/frames ───────────────────►  projects.frames(): ffmpeg per frame (cached)  work/ui_frames/*.jpg
LineEditor/Takes: POST /api/record|take ───────►  write audio blob ─────────────────────────────► work/myvoice/…
```

Project names are passed as a query parameter (`?name=gta%206/11`) rather than a path segment because they contain
a slash. All paths that come from the client go through `long_dir()` / `resolve_media()`, which `resolve()` the
path and check it stays inside the project folder (no `../` escapes).

## 3.2 Backend

### `server/store.py` — SQLite state

The pipeline files stay the source of truth. The database only adds what the app needs on top.

| Function | Line | What it does |
|---|---|---|
| `DB` | 13 | `app/app.db` |
| `_lock` | 14 | one `threading.Lock` around every DB access (uvicorn runs sync endpoints in a thread pool, and the job worker is another thread) |
| `now()` | 17 | ISO timestamp, seconds precision |
| `_conn()` | 22 | new connection per call, `check_same_thread=False`, `row_factory = sqlite3.Row` (rows act like dicts) |
| `init()` | 29 | creates three tables if missing: `approvals(project, item, file_hash, approved_at, note, PK(project,item))`, `jobs(id, project, action, status, progress, started_at, ended_at, log)`, `events(id autoinc, project, at, type, detail JSON)`. **Then marks any `queued`/`running` job as `failed`**, because after a restart no subprocess can still be attached to it. |
| `file_hash(path)` | 46 | first 16 hex chars of SHA-256 of the file bytes, or `None` if missing |
| `approve(project, item, path, note)` | 54 | hashes the file *now* and stores it (`INSERT OR REPLACE`), logs an `approve` event. Raises `ValueError` if the file doesn't exist. |
| `unapprove(project, item, reason)` | 65 | deletes the row; logs `unapprove` only if a row existed |
| `approval(project, item, path)` | 73 | returns `None` or `{approved_at, note, valid}`. **`valid` = the stored hash equals the file's current hash.** This is the core of the approval gate: any byte change to `voiceover_hi.json` (even from Claude in chat or a text editor) makes the approval invalid. |
| `set_flag(project, item, note)` | 84 | a yes/no state the user confirmed (`uploaded`). Stored in `approvals` with `file_hash = 'flag'`, so it survives cleanup (work/ is gone after it). Logs a `flag` event. |
| `clear_flag(project, item)` | 92 | removes it |
| `flag(project, item)` | 97 | `None` or `{at, note}` |
| `save_job(j)` | 107 | upsert a job row (log truncated to the last 20 000 chars) |
| `recent_jobs(limit)` | 115 | newest first |
| `log_event(project, type, detail)` | 124 | append to the audit log (detail stored as JSON) |
| `events(project, limit)` | 131 | newest first, detail decoded |

### `server/projects.py` — reading and writing project data

Top of file: inserts `shared/scripts` into `sys.path` so it can `from common import Project, cfg` and later
`from render import dialogue_intervals`.

| Name | Line | What it does |
|---|---|---|
| `MOODS` | 17 | the 13 allowed moods (must match `config.yaml voice.moods`) |
| `CHARS_PER_SEC = 14.0` | 19 | rough speaking rate used for *instant* estimates (before a TTS draft exists). Measured from Gemini output: ~199 caption chars took 11.8 s. |
| `EVENT_DELAY` | 20 | `voice.max_event_delay` (3 s): the LATE threshold |
| `jload(path, default)` | 23 | JSON load that returns `default` on any error |
| `secs(t)` | 31 | `"1:02.5"` / `62.5` / `None` → seconds |
| `long_dir(name)` | 43 | `LONG/name` resolved; raises `ValueError` if it's outside `LONG` or not a directory (path-traversal guard) |
| `stage_of(name)` | 53 | derives the stage from files: no `work/` → `cleaned` (if an mp4 exists) / `new`; `output/*_final_hi*` → `uploaded` (if the store has the `uploaded` flag) or `rendered`; valid script approval → `voiced` (if `vo_hi/engine.txt` says gemini) or `approved`; `voiceover_hi.json` → `script draft`; `cutlist.json` → `cut list`; `proxy.mp4` → `prepped`; else `new`. Checked in that order, so the furthest stage wins. |
| `_final_built(w)` | 74 | `vo_hi/engine.txt == "gemini"`. The pipeline itself doesn't record which engine built a narration, so the job runner writes this file after every Hindi voice job. |
| `waiting_for(name, stage)` | 80 | the "Waiting on you" text per stage |
| `list_projects()` | 88 | walks `1-long-form/projects/<game>/<n>`, numeric folders sorted numerically (`zfill(4)`), returns `{name, game, number, kind, stage, waiting, shorts}` |
| `REPORT_RE` | 103 | parses a `report.txt` line: `#NN M:SS.ss–M:SS.ss (X.Xs, xS.SS) note…` |
| `read_report(path)` | 106 | `{line_no: {start, end, speed, note}}` = where each line was *actually placed* by `build_narration` |
| `report_flags(note)` | 118 | turns report notes into warnings: `LATE`, `MOVED` (big shift), `OVERFLOWS`, `RUNS PAST` → error; `pushed` → warn. Small "moved +0.3s (dialogue)" shifts are ignored on purpose (normal). |
| `dialogue(name)` | 134 | game speech intervals on the assembled timeline via `render.dialogue_intervals` (empty list on error, e.g. no cutmap yet) |
| `check_lines(lines, dlg, duration, kind)` | 143 | **instant checks, no TTS**. Per line: estimate length = caption chars / 14; then `NO_MOOD`/`MOOD`; line 1 must contain "swagat" (`WELCOME`, error) and "pichhle/pichle" (`RECAP`, warn); Shorts: line starting with "Lucia" (`LUCIA_START`); `LATE` if `at − event_end > 3 s`; `DIALOGUE` if not over-dialogue and the estimated span overlaps a speech interval; `LONG` if the estimate exceeds `until` by > 0.3 s; `CROWDED` if the next line starts before this one likely ends; `RUNS_PAST`. Returns a list of `(level, code, text)` tuples per line. |
| `fmt(t)` | 179 | seconds → `M:SS.s` |
| `detail(name)` | 199 | everything the editor needs (see below) |
| `_gemini_today()` | 254 | today's count from `shared/brand/.gemini_usage.json` + `voice.gemini.daily_limit` |
| `save_script(name, lines)` | 264 | writes both script files (see below) |
| `_move_recordings(mv, orig_order, old_count)` | 308 | keeps own-voice recordings attached to their lines (see below) |
| `_write_script_md(w, hi_lines)` | 333 | regenerates `voiceover_script.md` (the human-readable table) |
| `resolve_media(name, rel)` | 340 | project-relative file → absolute path, refusing anything outside the project or not a file |
| `frames(name, start, end, every)` | 349 | up to 40 timestamps; each frame grabbed from the proxy with `ffmpeg -ss T -i proxy -frames:v 1 -vf scale=320:-2` into `work/ui_frames/<t>.jpg` (cached, 6 in parallel via `ThreadPoolExecutor`) |

**`detail(name)` step by step**
1. Loads `voiceover_hi.json` and `voiceover.json` and both reports.
2. `stale[lang]` = the script file is newer than its `report.txt`, so the report no longer describes the script. The UI shows "rebuild the draft" and uses estimates.
3. For each Hindi line `n`, it builds one merged line: Hindi fields, the English text from the same index of the English script, the own recording `myvoice/line_NN.*` if present, and `placed_hi`/`placed_en` from the reports.
4. Duration = sum of `cutmap` pieces (assembled length), else `media.json`.
5. Warnings: instant checks for every line. If the Hindi report is fresh and has the line, the *estimated* codes (`DIALOGUE, LONG, CROWDED, RUNS_PAST`) are dropped and replaced by the exact report flags; the line gets `timing: "exact"`, otherwise `"estimate"`.
6. Also returns chapters (from `output/chapters.txt`), approvals with `valid`, takes, voice settings, outputs, Gemini usage, the last 20 events and density (lines per minute).

**`save_script(name, lines)` step by step**
1. Validates moods and that every line has a time; sorts by `at`.
2. For each incoming line, starts from the **old JSON object of the same line** (`orig_n`, the line's number when the editor loaded it). This preserves keys the editor doesn't know about. New lines (`orig_n = null`) start empty.
3. Sets `at`, `mood`, `until` (removed if blank), `over_dialogue` (only written when true), `event_end`, and the texts: Hindi `tts` (Devanagari) and `caption` (Roman), English `tts = caption`.
4. `_move_recordings` (below), then writes both JSON files and the `.md`.
5. **`store.unapprove(name, "script")`**: any save clears the approval. (Even without this, the hash check would make it invalid; clearing it makes the UI state obvious.)
6. Logs `edit_script`.

**`_move_recordings`**: recordings are named by line number (`line_05.webm`), which is how `./vp voiceover` finds them, so inserting or deleting a line would attach recordings to the wrong lines. The function moves every `line_NN.*` into `myvoice/_moving/`, then renames each to its new index using the `orig_n` order. Anything left over (recordings of deleted lines) goes to `myvoice/removed/<timestamp>_<name>`. **Nothing is ever deleted.** Tested: deleting line 3 moves 5→4; deleting a recorded line moves its file to `removed/`.

### `server/jobs.py` — queue, progress, approval gate

| Name | Line | What it does |
|---|---|---|
| `ACTIONS` | 21 | the only commands the app can run: `draft_hi` (`voiceover --lang hi`), `draft_en`, `final_hi` (`--final`, Gemini), `finish_hi`, `finish_en`, `prep`, `nudity`, `cut`, `cut_preview`, `thumbs`, `thumbnail` (with `{image} {part} {title} {tag} {side} {focus} {slot}` placeholders), `cleanup` (`--confirm`) |
| `JOBS` | 37 | live jobs in memory (id → dict) |
| `_q` | 38 | `queue.Queue` of job ids; **one worker thread**, so heavy jobs (GPU, disk) never run in parallel |
| `_proc` | 39 | id → `Popen`, for cancel |
| `_version` | 40 | counter bumped on every change; the SSE endpoint sends a snapshot only when it changes |
| `guard(name, action)` | 48 | **server-side rules, raised as `PermissionError` (HTTP 403):** `final_hi` needs a script approval *and* it must be valid (hash matches); `finish_hi` needs valid cut-list and script approvals *and* `vo_hi/engine.txt == gemini`; `finish_en` needs a valid script approval; `cut` needs a valid cut-list approval; `cleanup` needs the `uploaded` flag |
| `check_params(name, action, params)` | 75 | validates job parameters before they reach the command line: `thumbnail` image must be a file inside the part, title required, PART = folder number (never from the client), side/focus/slot clamped; `cleanup` needs `confirm` == the exact part name |
| `submit(name, action, params)` | 96 | validates the action and project, refuses a second queued/running job for the same part, runs `guard`, creates the job dict (`status: queued`), saves and logs it, puts it on the queue |
| `cancel(jid)` | 116 | queued → marked cancelled (the worker skips it); running → `Popen.terminate()` (SIGTERM to `./vp`) |
| `TIME_RE`, `PROG_RE` | 129–130 | progress patterns: ffmpeg `time=HH:MM:SS.xx` (render, as a fraction of duration) and `PROGRESS line n/N` (printed by `voice.build_narration` for exactly this purpose) |
| `_run(jid)` | 133 | fills `{p}` and the params into the command, **re-runs `guard`** (the script could have been edited while the job waited), starts `./vp …` with `cwd=ROOT`, `HF_HUB_OFFLINE=1` (models are cached; no network lookups), line-buffered stdout+stderr merged. Reads line by line: updates `progress`/`step`, appends to the log (skipping noisy `frame=` lines), bumps the version at most twice a second. On exit code 0 → `done`, and for Hindi voice jobs writes `vo_hi/engine.txt` (`gemini` or `draft`). Saves the job and logs the result. A job with `then` (prep → `nudity` when asked for) submits that follow-up when it finishes. |
| `_worker()` | 189 | infinite loop over the queue; any exception marks the job failed instead of killing the thread |
| `start()` | 201 | starts the daemon worker (called on app startup) |
| `snapshot()` | 206 | the 20 newest jobs without the full log, plus `log_tail` (last 1500 chars) |

The project path is passed to `./vp` as the full relative path (`1-long-form/projects/gta 6/12`), so the
long-form/shorts name ambiguity in `Project()` can't bite.

### `server/part.py` — phase 2 screens

Reads pipeline files, makes one kind of small edit (cut-list ranges), and starts jobs. Nothing here deletes files.

| Name | Line | What it does |
|---|---|---|
| `_du(path)` | 26 | `du -sk` size (hard links counted once per call), cached 2 min |
| `recording_dirs()` | 41 | config `studio.recordings` (default `~/temp gta 6`) + every game folder in `1-long-form/projects/` |
| `_raw_inodes()` | 48 | inode → part for every file in any `raw/`, to show which recordings are already used |
| `next_number(game)` | 61 | highest numbered folder + 1 (the next number in the **series**) |
| `dashboard()` | 75 | parts with stage/size/uploaded, Shorts jobs, free disk, Trash size (`None` when macOS denies access), Gemini calls today, waiting list |
| `recordings()` | 98 | video files in the recording dirs with size, date and `linked_to` |
| `new_part(game, number, path, nudity)` | 113 | refuses non-numeric folder names, files outside the recording dirs, already-linked files, existing folders and any number other than `next_number`; **hard-links** (`os.link`) into `raw/` (never copies: if the link fails, the empty folder is removed and the error shown); queues `prep`, chained to `nudity` only when asked |
| `min_cut()` | 157 | config `studio.min_cut` (default 30 s): an **editing preference**, not a lock. Cuts up to this length need the user's override |
| `cutlist_view(name)` | 162 | keeps, `cuts`, `min_cut`, chapters, censors, and static/black stretches = `analysis.json` black + freeze + dead merged (`_merge`, 142), each with `cuttable` (> min_cut) and `cut` |
| `cut_stretch(name, start, end, cut, override, reason)` | 186 | cut **any** source range (stretch or user range): refuses ranges under 0.5 s, outside the recording, or already fully cut; a range ≤ `min_cut` needs `override=True` (the UI confirms first) and its saved reason says `user override: …`; splits the keep ranges around it (chapter stays on the first piece) and records it in `cutlist.json` `cuts`; restore: adds the range back and joins touching pieces. The file changes, so the cut-list approval becomes invalid (hash). |
| `proxy_frames(name, times)` | 247 | cached 320 px frames from the proxy (source timeline), max 60 |
| `export_checks(o)` / `render_view(name)` | 272 / 285 | parses `*_export_check.txt` (`PASS/FAIL  name  value`); readiness (approvals, assembled, `engine_hi`), re-encode warnings (censors, overlays), outputs, GUIDE.md |
| `record_guide(name)` | 310 | runs `./vp record-guide` |
| `to_source(name, t)` | 322 | assembled → source time (inverse cut map) |
| `thumbs_view(name)` / `grab_still(name, t)` | 332 / 344 | thumbnails, stills (`work/thumbsrc/`), candidates; a full-res still from the raw file at the mapped time, tone-mapped with `common.sdr_only`, plus a warning if the transcript has dialogue there (subtitles) |
| `metadata_view(name)` | 372 | `metadata.md`, title checks (`TITLE_RE`, ≤ 100 chars, `GTA 6 Part <folder n> \|`, no hashtags, "Mission" note), file checklist, saved manual checklist, `uploaded` flag |
| `save_checklist` / `mark_uploaded` | 412 / 420 | manual items (`MANUAL_ITEMS`) → `work/upload_checklist.json`; uploaded needs a `*_final_hi.mp4`, sets the store flag and mirrors to `work/approvals.json` |
| `cleanup_dry(name)` | 442 | runs `./vp cleanup` **without** `--confirm` and parses KEEP / items / "Frees about". The real cleanup is the `cleanup` job (guarded). |

### `server/main.py` — HTTP API

| Route | Line | Purpose |
|---|---|---|
| startup | 21 | `store.init()` + `jobs.start()` |
| `ValueError` handler | 28 | → 400 `{error}` |
| `PermissionError` handler | 34 | → 403 `{error, locked: true}` (the UI shows the message) |
| `GET /api/projects` | 42 | `projects.list_projects()` |
| `GET /api/project?name=` | 48 | `projects.detail()` |
| `PUT /api/script?name=` | 54 | body `{lines}` → `save_script`, returns the fresh detail |
| `POST /api/check?name=` | 61 | instant checks for **unsaved** edits. A line whose `orig_n` matches a saved line with identical `at, until, caption_hi, tts_hi, over_dialogue, mood, event_end` keeps its exact report warnings; changed or new lines get estimates. (Otherwise every untouched line would show false estimate warnings while you edit one.) |
| `POST /api/approve` | 78 | `{name, item: script\|cutlist, undo?, note?}` → `store.approve/unapprove`, and mirrors to `work/approvals.json` (with the hash) because CLAUDE.md tells Claude to read that file before rendering |
| `POST /api/jobs` | 100 | `{name, action, params?}` → `jobs.submit` (403 if the gate refuses) |
| `POST /api/jobs/cancel` | 106 | `{id}` |
| `GET /api/jobs` | 113 | live snapshot + DB history |
| `GET /api/jobs/stream` | 119 | Server-Sent Events: an async generator that checks `jobs._version` every 0.5 s and yields `data: <json>\n\n` on change; stops when the client disconnects |
| `GET /api/dashboard` | 136 | `part.dashboard()` |
| `GET /api/recordings` | 142 | `part.recordings()` |
| `POST /api/new_part` | 148 | `{game, number, path, nudity}` → `part.new_part` |
| `GET /api/cutlist?name=` | 154 | `part.cutlist_view` |
| `POST /api/cutlist/stretch` | 160 | `{name, start, end, cut}` → `part.cut_stretch` |
| `POST /api/proxy_frames` | 167 | `{name, times}` → single proxy frames (source timeline) |
| `GET /api/render?name=` | 173 | `part.render_view` |
| `POST /api/record_guide` | 179 | runs `./vp record-guide`, returns GUIDE.md |
| `GET /api/thumbs?name=` | 185 | `part.thumbs_view` |
| `POST /api/still` | 191 | `{name, t}` → `part.grab_still` |
| `GET /api/metadata?name=` | 197 | `part.metadata_view` |
| `POST /api/checklist` | 203 | `{name, items}` → `work/upload_checklist.json` |
| `POST /api/uploaded` | 209 | `{name, undo?}` → `part.mark_uploaded` |
| `GET /api/cleanup?name=` | 215 | dry run (`./vp cleanup` without `--confirm`), parsed |
| `GET /api/frames` | 223 | frame strip |
| `GET /media?name=&path=` | 229 | streams a project file. Without `Range` → `FileResponse`. With `Range: bytes=a-b` → 206 with `Content-Range`, streamed in 1 MB chunks. Needed so `<video>` can seek in a 1 GB proxy without downloading it. |
| `POST /api/record?name=&line=` | 270 | raw audio body (MediaRecorder blob); extension from `Content-Type` (`EXT` map, default webm); replaces any old `line_NN.*` |
| `POST /api/take?name=&at=` | 282 | saves `myvoice/takes/take_<ms>.ext` and upserts `takes.json` sorted by time |
| `POST /api/delete_take` | 296 | removes from `takes.json`; the file moves to `myvoice/removed/` |
| `POST /api/delete_recording` | 312 | moves `line_NN.*` to `removed/` |
| `POST /api/enhance` | 322 | runs `voice.enhance_my_voice` (Demucs + EQ chain) into `myvoice/preview/<stem>.wav` and returns its path |
| `POST /api/voice_settings` | 340 | `myvoice/settings.json {ai_lines}`: when false, `./vp voiceover` drops lines without a recording |
| static + SPA | 350 | if `web/dist` exists: `/assets` as static files, and every other path returns `index.html` (client-side app) |
| `serve(port, open_browser)` | 359 | `uvicorn.run(app, host="127.0.0.1", …)`, local only; opens the browser 1.5 s later via `open` |

`./vp studio` (vp.py) adds `app/` to `sys.path` and calls `server.main.serve`.

## 3.3 Frontend

### `src/types.ts`
Mirror of the API JSON: `Line` (`n` saved index, `orig_n` for saving, `at/until/event_end` seconds, `mood`,
`over_dialogue`, `tts_hi`, `caption_hi`, `text_en`, `recording`, `placed_hi/en`, `warnings`, `timing`),
`ProjectDetail`, `ProjectSummary`, `Job`, `Warning {level, code, text}`, `Approval {approved_at, note, valid}`,
`MOODS`.

### `src/api.ts`
- `req<T>(url, init)` (line 5) does `fetch`, parses JSON, and throws `Error(data.error)` on non-2xx, so components can `alert(e.message)` the server's text (e.g. the 403 lock reason).
- `api` (line 18) has one method per endpoint. Recording uploads send the raw `Blob` with its own `Content-Type`.
- `media(name, path)` (line 91) builds `/media` URLs.
- `fmt` / `parseTime` (lines 94–105) convert between seconds and `M:SS.s`.

### `src/App.tsx`
- State: `projects`, `view` (`dashboard` | `new` | `part` with a `tab`; remembered in `localStorage`, every access wrapped in try/catch), `jobs`, and `jobsDone`.
- Part tabs: Cut list · Commentary (`Editor`) · Render · Thumbnails · Upload · Cleanup. Each screen is keyed by the part name and reloads when `jobsDone` changes.
- Opens **one `EventSource("/api/jobs/stream")`** for the whole app. On each message it stores the job list, and whenever the set of *finished* jobs changes it bumps `jobsDone` and reloads the project list. The `Editor` reloads its detail when `jobsDone` changes, which is how a finished draft refreshes the warnings without polling.
- Layout: sidebar (Dashboard / New part buttons + `ProjectList`) | the current view | `JobsPanel`.

### `src/components/ProjectList.tsx`
- A "Waiting on you" block lists every project with a `waiting` text.
- Then all parts, newest first, with a coloured stage chip (`STAGE_COLOR`).
- Non-GTA games are prefixed with the game name.

### Phase 2 screens
- `Dashboard.tsx`: stat tiles (free disk, Gemini calls, running jobs), "Waiting on you" (opens the right tab per stage), part cards with a 9-step stage bar, Shorts jobs table.
- `NewPart.tsx`: radio list of unused recordings, game + number (must equal the suggested series number), nudity checkbox → `api.newPart`, then opens the Cut list tab.
- `CutList.tsx`: proxy player (source timeline), a bar with keeps / stretches / cuts / chapters, keep and chapter cards with frames, the stretch table (Cut on > min_cut, **Cut anyway** with a confirm on shorter ones), **Cut a range** (start/end typed or taken from the player, optional reason), the Cuts list with Restore, approve / undo, cut preview and Assemble (needs approval).
- `Render.tsx`: four readiness tiles, buttons for `finish_hi` (enabled only when all four are true), `finish_en`, `draft_en`, `thumbs`; re-encode warnings; export check table; outputs; record guide.
- `Thumbnails.tsx`: existing thumbnails, a slider with a proxy preview, "Grab full 4K still", a background picker, title/tag/side/focus/slot → the `thumbnail` job (PART is set by the server).
- `Upload.tsx`: `metadata.md` rendered with a **Copy button on every ``` block** and the title checks under each title; file + YouTube Studio checklists; "I've uploaded it" / undo.
- `Cleanup.tsx`: locked notice until uploaded, the kept file, the Trash list and space freed, a box where the exact part name must be typed.

### `src/components/Editor.tsx` — the main screen (state owner)

| State | Meaning |
|---|---|
| `d` | the `ProjectDetail` as last loaded |
| `lines` | the **editable copy** (each line gets `orig_n = n` on load) |
| `dirty` | unsaved edits exist |
| `live` | instant-check results for the unsaved `lines` (from `/api/check`) |
| `sel` | selected line index |
| `time` | current video time (from `timeupdate`) |
| `voice` | which narration plays with the video: `hi`, `en` or `off` |
| refs | `video`, `audio` (narration), `stopAt` (auto-pause time for "play moment") |

- **`load()`** fetches the detail, resets `lines`/`dirty`/`live`. It runs on mount and whenever `jobsDone` changes.
- **Instant checks:** a `useEffect` on `lines` (only while `dirty`) waits 400 ms (debounce) and then calls `/api/check`.
- **`warnings(i)`** returns `live[i]` while dirty, else the saved line's warnings.
- **Video ↔ narration sync:** the narration is a separate `<audio>` element. On `play` it seeks the audio to the video time and plays; on `pause` it pauses; on `seeked`/`timeupdate` it re-syncs if they drift more than 0.25 s; `stopAt` pauses the video at the end of a "play moment". The narration URL gets `&v=jobsDone` so the browser refetches it after a rebuild instead of playing the cached old file.
- **`playLine(i)`** plays from 3 s before the line's placed start (or `at` if unsaved/estimated) to 1.5 s after its end.
- **Editing:**
  - `update(i, patch)` merges a change and sets `dirty`.
  - `addLine()` inserts a blank line at the current video time.
  - `removeLine()` asks for confirmation first.
  - `save()` does `PUT /api/script` and replaces state with the server's answer.
  - `revert()` reloads.
- **`run(action, confirmText)`** submits a job; a lock reason from the server shows up in `alert`.
- **`approve(item, undo)`** calls `/api/approve`.
- **Header buttons and their enabled-state logic** (the server enforces the same rules again):
  - *Save / Revert*: only while dirty. All other actions are hidden while dirty, so you can't run a job on an unsaved script.
  - *Approve script*: disabled while there are errors or the draft is stale (timing must be exact before approval).
  - *Gemini voice*: enabled only when the approval is valid and nothing is unsaved. The confirm dialog shows lines, estimated minutes and ₹ (`GEMINI_INR_PER_MIN = 1.15`), and today's Gemini count.
  - *Render 4K*: needs valid script and cut-list approvals.
- `LineTable` (line 217) renders the line list with a left border coloured by the worst warning, the warning texts, "over dialogue" / "my voice" chips, and a ▶ button. Clicking a row selects the line and seeks 3 s before it.

### `src/components/Timeline.tsx`
- Zoom levels `ZOOMS = [1, 2, 4, 8, 16, 32]` px/s; the content width is `duration × pps`.
- Layers, absolutely positioned:
  - time ticks every 10/30/60 s depending on zoom
  - chapter markers (indigo)
  - game dialogue blocks (grey, y=34)
  - `event_end` markers (thin blue lines)
  - commentary blocks (y=64): green/amber/red by warning level, white ring when selected; position is the exact placed span when available, otherwise the estimate
  - the playhead
- **Auto-scroll:** an effect keeps the playhead in view while it moves.
- **Drag:** `mousedown` on a block stores `{i, x0, at0}`; a window-level `mousemove` converts pixels to seconds (`dt = dx / pps`, rounded to 0.1 s) and calls `onMove`, but only after a 3 px threshold so a click isn't a drag; `mouseup` without movement counts as a select.
- Clicking empty timeline space seeks.

### `src/components/LineEditor.tsx`
- Prev/next navigation, "Play moment", the placed time span and speed-up factor (`p.speed > 1` means `build_narration` sped the line up to fit `until`), and the warnings list.
- `TimeField` (line 68): a text input that shows `fmt(value)`, keeps your raw text while focused and parses it on blur (`parseTime`); "= video time" sets the current playhead time. Used for `at`, `until`, `event_end`.
- Mood select, over-dialogue checkbox, three textareas (Hinglish caption, Devanagari TTS, English).
- `MyVoice` (line 96) records the user's voice for the line:
  - `getUserMedia({audio: {echoCancellation: false, noiseSuppression: false}})`. Raw audio, because `enhance_my_voice` does its own cleanup.
  - `MediaRecorder` → chunks → `Blob` → `POST /api/record`.
  - Only enabled for saved lines (it needs a stable line number).
  - "Enhanced preview" calls `/api/enhance`; "Use AI voice" moves the recording to `removed/`.

### `src/components/FrameStrip.tsx`
- Requests frames every 1.5 s from 10 s before the line to its (placed or estimated) end, debounced 250 ms, with a `cancel` flag so a slow response for an old line can't overwrite a newer one.
- Frames during the line have a blue border; the frame nearest `event_end` has a pink border. Clicking a frame seeks the video.

### `src/components/Takes.tsx`
- Records a free take starting at the current video time. The start time is captured when recording *starts* (`startAt` ref), not when it stops.
- Lists takes (click a time to seek, inline player, ✕ moves the file to `removed/`).
- Toggle "AI voice for lines I didn't record" (`/api/voice_settings`).

### `src/components/JobsPanel.tsx`
- Collapsed to a thin vertical "Jobs" strip unless something is queued/running (then it opens by itself) or you open it.
- Each job shows label, status colour, part, step, and a progress bar: determinate when `progress` is known, otherwise a pulsing indeterminate bar. Also a cancel button and the log tail.

## 3.4 Building and running

```bash
./vp studio                              # backend + built frontend on :8766
cd app/web && npm install && npm run build   # after changing frontend code (tsc type-check + vite build → dist/)
cd app/web && npm run dev                # hot-reload frontend on :5173, proxies /api and /media to :8766
```

The backend has no auto-reload; restart `./vp studio` after changing Python files. Python dependencies are
`fastapi`, `uvicorn`, `python-multipart` in `.venv` (installed with `uv pip install`).
