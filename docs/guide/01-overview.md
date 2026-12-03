# 1. Overview

## 1.1 What the project does

It turns raw PS5 gameplay recordings (4K, 60 fps, usually HDR, VP9 in `.webm`) into:

- **Long-form YouTube videos**: the full gameplay (nothing cut except long menus), Hindi AI commentary (Gemini TTS)
  mixed over the game audio, an English commentary track as a separate audio file, chapters, thumbnails, metadata.
- **Shorts**: 9:16 vertical clips (15–60 s) with English narration and animated captions.

All heavy work runs locally on a Mac (Apple Silicon): ffmpeg, Whisper (speech-to-text), Kokoro/Parler (free TTS),
Demucs (voice separation), YOLO/NudeNet (detection), Remotion (graphics). The only cloud call is Gemini TTS.

There is **no LLM API** in the code. The editorial decisions (what to cut, what the commentary says, which clips
make good Shorts) are made by Claude in chat. Claude writes JSON files (`cutlist.json`, `voiceover_hi.json`,
`clips.json`) and the code executes them.

## 1.2 What `./vp` is

`./vp` is a 5-line bash launcher at the project root:

```bash
#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
export PYTORCH_ENABLE_MPS_FALLBACK=1 TOKENIZERS_PARALLELISM=false PYTHONWARNINGS=ignore
exec "$DIR/.venv/bin/python" "$DIR/shared/scripts/vp.py" "$@"
```

- It resolves the project folder, so it works from any working directory.
- It sets three environment variables:
  - `PYTORCH_ENABLE_MPS_FALLBACK=1` lets PyTorch ops that the Apple GPU (MPS) lacks fall back to CPU instead of crashing (Demucs, Parler, Kokoro).
  - `TOKENIZERS_PARALLELISM=false` silences the HuggingFace fork warning.
  - `PYTHONWARNINGS=ignore` keeps logs readable.
- It runs `shared/scripts/vp.py` with the project's own virtualenv Python (`.venv`, Python 3.12, managed by `uv`), so no system Python packages are involved. `exec` replaces the shell process, so exit codes and Ctrl+C pass straight through.

`shared/scripts/vp.py` is the **CLI**: `argparse` with one subcommand per pipeline step. Each subcommand is a thin
wrapper that imports the module that does the work *lazily* (inside the lambda), so `./vp status` starts in
milliseconds and doesn't load PyTorch. Example:

```python
add("cut", lambda a: __import__("render").cut_long(a.project, a.preview), "cutlist.json -> assembled.mov",
    P, (["--preview"], {"action": "store_true"}))
```

`./vp -h` lists all commands. The full list with their modules is in [chapter 2, §2.1](02-pipeline.md#21-vppy--the-cli).

### How a command flows

```
./vp voiceover "gta 6/12" --lang hi
  └─ vp.py main() → argparse → cmd_voiceover(a)
       ├─ Project("gta 6/12")              common.py: resolves to 1-long-form/projects/gta 6/12, creates raw/ work/ output/
       ├─ reads work/voiceover_hi.json
       ├─ swaps the Gemini voice for the free Parler voice unless --final   (user rule)
       ├─ attaches the user's own recordings (work/myvoice/line_NN.*)
       ├─ dialogue_intervals(p)            render.py: game speech from transcript.json, mapped to the assembled timeline
       └─ build_narration(...)             voice.py: TTS each line → place it → narration.wav + report.txt + captions
```

Every module logs to **stderr** (`common.log`). Machine-readable output (sheet paths, gap lists) goes to stdout.

## 1.3 Folder layout

```
youtube video editing/
├── vp                          bash launcher (above)
├── CLAUDE.md                   project rules for Claude (workflow + every user rule)
├── .venv/                      Python 3.12 virtualenv (uv): mlx-whisper, kokoro, parler-tts, demucs, torch,
│                               ultralytics, nudenet, opencv, librosa, soundfile, fastapi, uvicorn …
├── .claude/launch.json         dev-server configs for the Claude desktop preview (studio)
├── shared/
│   ├── config.yaml             ALL settings (paths, bitrates, voices, moods, loudness, captions, upload defaults)
│   ├── scripts/                the pipeline (Python) — chapter 2
│   ├── remotion/               Remotion 4 project (React → video): ShortOverlay, LongCard, Thumbnail, EditOverlay
│   ├── models/yolov8n.pt       YOLO person detector (person-tracking blur)
│   └── brand/                  fonts, logo, music, thumbnail backgrounds, voice samples, .gemini_usage.json
├── app/                        Pipeline Studio — chapter 3
│   ├── server/                 FastAPI backend (port 8766)
│   ├── web/                    React + Vite + Tailwind frontend (built into web/dist, served by the backend)
│   └── app.db                  SQLite: approvals, jobs, audit log (created on first start)
├── docs/                       the app spec + this guide
├── 1-long-form/projects/<game>/<n>/     one folder per long video
│   ├── raw/                    the recording(s), HARD-LINKED from ~/temp gta 6/ (never copied, never modified)
│   ├── work/                   every intermediate file (chapter 4)
│   └── output/                 deliverables: <game>_<n>_final_hi.mp4, audio tracks, srt, thumbnails, metadata.md
└── 2-shorts/jobs/<game>/<n>/            one folder per batch of Shorts
    ├── source/                 hard link to the same recording
    ├── work/                   clips.json, per-clip renders and voices
    └── output/                 short_XX_<slug>.mp4, metadata.json, upload.md
```

**Naming:** `<game>/<n>` with `n` = the series part number (`gta 6/12` = Part 12). The output base name is
`video_name()` = `gta-6_12`. `Project("gta 6/12")` searches long-form first, then shorts. Pass the full path
(`2-shorts/jobs/gta 6/12`) for a Shorts job, because both folders have the same name.

**Why hard links:** a recording is 5–30 GB. `ln` gives `raw/` a second name for the same file (same inode), so it
costs no disk space, and `raw/` can be trashed without touching the original. Space is only freed when the *last*
link goes, which is why `cleanup` also looks for the original in the game folder (§2.13).

## 1.4 The long-form flow, end to end

```
recording.webm (PS5, 4K60 HDR VP9, ~48 Mbit/s)
   │ ln → raw/
   ▼
./vp prep        ingest.py      probe → media.json; 720p SDR proxy.mp4 (tone-mapped); audio16k.wav
                 transcribe.py  Whisper large-v3-turbo (mlx, GPU) → transcript.json/.txt/.srt (word timestamps)
                 analyze.py     motion, loudness, spikes, black/freeze/scene cuts → analysis.json, timeline.md
                 sheets.py      4×4 contact sheets of the proxy → work/sheets/*.jpg   (Claude "sees" the video)
   │
   │ Claude reads timeline.md + transcript + sheets → writes cutlist.json (keep ranges + chapters)
   ▼
./vp cut         render.py      stream-copies the kept ranges (no re-encode) → assembled.mkv, cutmap.json, chapters.txt
   │
   │ Claude writes voiceover_hi.json (+ voiceover.json English), frame-checks every line
   ▼
./vp voiceover --lang hi         free Parler draft → vo_hi/narration.wav + report.txt (timing check)
   │ user approves the script
./vp voiceover --lang hi --final Gemini TTS → vo_hi/narration.wav
./vp voiceover --lang en         Kokoro → vo/narration.wav
   ▼
./vp finish --lang hi            mix: game ducked under narration, loudness -14 LUFS; video STREAM-COPIED with
                                 VP9 range-flag fix + HDR10 metadata → output/gta-6_12_final_hi.mp4 + export check
./vp finish --lang en            audio only → output/gta-6_12_audio_en.m4a (YouTube multi-language track)
./vp thumbnail …                 Remotion still → output/thumbnail_*.jpg
   │ user uploads
./vp cleanup --confirm           keeps only output/gta-6_12.mp4, everything else → macOS Trash
```

## 1.5 Key design decisions (and why)

| Decision | Why |
|---|---|
| **Stream-copy the PS5 video** (`-c:v copy`) in `cut` and `finish` | Re-encoding 4K HDR always loses quality; PS5 VP9 at ~48 Mbit/s is already what YouTube wants. Cuts snap to keyframes (PS5 puts one every 0.5 s), so at most 0.5 s extra is kept and nothing is lost. **(user rule 2026-11-27)** |
| **Keep HDR** (`long.hdr: keep`) | YouTube serves HDR and makes its own SDR version. Only the proxy, sheets and thumbnails are tone-mapped. |
| **VP9 range-flag rewrite** (`-bsf:v vp9_metadata=color_range=tv`) | PS5 VP9 frames declare *full* range but the pixels are *limited* (black ≈ 64). YouTube trusts the bitstream flag and washes the picture out. Rewriting one header bit fixes it; pixels stay bit-identical (verified on YouTube 2026-11-29). |
| **HDR10 static metadata** (mastering display + MaxCLL/MaxFALL) | What DaVinci and other pro editors write; YouTube uses it for tone mapping. MaxCLL/MaxFALL are *measured* per video (`hdr10_levels`). |
| **No overlays on long-form** | Any overlay forces a full re-encode (finish can only stream-copy when there's no video filter). **(found 2026-11-30)** |
| **Commentary placed in dialogue gaps** unless `over_dialogue` | Game speech must stay audible; narration that would clash is moved and reported. |
| **Free draft voice before Gemini** | Gemini costs money; all checks run on the free Parler voice. Gemini only after the user's final approval **(user rule 2026-11-27, strict)**, enforced in the CLI (`--final`) and in the Studio (server-side approval gate). |
| **Game audio ducked by sidechain compression**, not volume automation | Follows the narration automatically, sounds natural at ratio 4. |
| **Loudness -14 LUFS, true peak -1.5 dB** with a measured two-pass gain + limiter | YouTube normalises to -14; hitting it exactly avoids YouTube turning the video down or up. |
| **Everything goes to the Trash, never `rm`** | Every delete is recoverable until the user empties the Trash. The final Hindi video is never deleted **(user rule 2026-11-25)**. |
| **Each step writes to `work/` and is re-runnable** | Re-run only the step that changed; TTS lines are cached by content hash. |

## 1.6 Runtime stack

| Layer | Tool | Where |
|---|---|---|
| Video/audio processing | ffmpeg-full 9 (Homebrew `ffmpeg-full`: has zscale, rubberband, libvpx, videotoolbox) | `config.yaml: ffmpeg/ffprobe` |
| Speech-to-text | `mlx-whisper`, model `whisper-large-v3-turbo`, on the Apple GPU | transcribe.py |
| TTS (free) | Kokoro-82M (English channel voice), Indic Parler-TTS (Hindi draft) | voice.py |
| TTS (paid) | Google Gemini `gemini-3.8-flash-tts`, voice Puck (Hindi final) | voice.py `gemini_tts` |
| Voice separation | Demucs `htdemucs` (two-stem vocals) | stems.py, voice.py `enhance_my_voice` |
| Detection | NudeNet (nudity), YOLOv8n + ByteTrack (person tracking) | censor.py, track.py |
| Graphics | Remotion 4 (React → ProRes 4444 with alpha, or PNG stills) via `npx remotion` | overlay.py, shared/remotion |
| App backend | FastAPI + uvicorn + SQLite | app/server |
| App frontend | React 19 + TypeScript + Vite 6 + Tailwind 4 | app/web |
