# 2. Pipeline modules (`shared/scripts/`)

Dependency graph (who imports whom):

```
vp.py ─┬─ common.py          (everything imports common)
       ├─ ingest.py
       ├─ transcribe.py
       ├─ analyze.py
       ├─ sheets.py
       ├─ render.py ── censor.py, track.py
       ├─ voice.py
       ├─ shorts.py ── render.py, voice.py, stems.py, overlay.py, transcribe.py
       ├─ overlay.py  (Remotion via npx)
       ├─ censor.py
       └─ cleanup.py ── render.py (video_name)
```

Modules are imported lazily inside the CLI lambdas, so heavy libraries (torch, mlx, cv2) load only for the command
that needs them.

---

## 2.1 `vp.py` — the CLI

`main()` (line 119) builds an `argparse` parser. A local helper `add(name, fn, help, *args)` registers a
subcommand and its arguments and sets `fn` as the default. `P = (["project"], {})` is the shared positional
argument. After parsing, `a.fn(a)` runs the command.

| Command | Calls | Notes |
|---|---|---|
| `download <url> <project>` | `ingest.download` | yt-dlp, Shorts jobs only (user-owned videos only) |
| `ingest <project> [--force]` | `ingest.ingest` | |
| `transcribe <project> [--lang]` | `transcribe.transcribe` | |
| `analyze <project>` | `analyze.analyze` | |
| `prep <project> [--lang] [--force]` | `cmd_prep` (line 12) | ingest → transcribe → analyze → `sheets(name="overview")`, logs total time |
| `sheets <project> [--every] [--start] [--end] [--at t1,t2] [--name] [--source]` | `sheets.sheets` | `--at` takes a comma list of times |
| `cut <project> [--preview]` | `render.cut_long` | |
| `map <project> <time>` | `cmd_map` (line 99) | source time → assembled time via `cutmap.json` ("cut out" if removed) |
| `voiceover <project> [--lang en\|hi] [--final]` | `cmd_voiceover` (line 26) | see below |
| `cards <project>` | `cmd_cards` (line 82) | renders each `cards.json` entry with `overlay.long_card`, writes `overlays.json`. **Not for long-form finals** (forces a re-encode). |
| `finish <project> [--music] [--lang] [--video]` | `render.finish_long` | |
| `thumbs <project>` | `render.thumbnails` | auto candidates from the final video |
| `shorts <project> [--ids] [--music] [--voice original\|custom] [--voice-profile]` | `shorts.make` | |
| `nudity <project>` | `censor.scan` | only when the user says a part has nudity (user rule 2026-11-30) |
| `gaps <project> [--min 4] [--source]` | `cmd_gaps` (line 71) | dialogue-free windows (`render.gaps`) |
| `metadata <project>` | `shorts.build_metadata` | rebuilds Shorts upload sheets |
| `thumbnail <project> --image --mission --title [--label --tag --game --side --focus --name]` | `overlay.thumbnail` | → `output/thumbnail_<name>.jpg` |
| `cleanup <project> [--confirm]` | `cleanup.cleanup` | dry run unless `--confirm` |
| `voice-test <text>` | `voice.voice_test` | same line in every free Hindi voice |
| `studio [--port 8766] [--no-open]` | `app/server/main.serve` | Pipeline Studio |
| `record-guide <project> [--lang]` | `voice.record_guide` | list of lines for the user to record |
| `enhance-voice <file> [--out]` | `voice.enhance_my_voice` | |
| `status <project>` | `cmd_status` (line 107) | which work files exist |

### `cmd_voiceover` (line 26), line by line
1. `vo_paths(p, lang)` → `voiceover_hi.json` + `vo_hi/` (or `voiceover.json` + `vo/` for English).
2. Hindi without an explicit `voice` key → `"hindi"` (the Gemini profile).
3. **Draft gate:** if the profile's engine is `gemini` and `--final` wasn't passed, `voice` is swapped to `voice.gemini.fallback` (`hindi_parler`) and "DRAFT voice" is logged. This is the CLI half of the strict "no Gemini before final approval" rule.
4. Own recordings: for each line `n`, the first `myvoice/line_NN.*` (not `.md`) becomes `line["audio"] = "myvoice/<file>"`. If `myvoice/settings.json` has `ai_lines: false`, lines without a recording are dropped.
5. If anything changed, the modified script is written to `work/_voiceover_hi.json` (underscore = generated, never edit it) and that file is used instead. The original stays untouched.
6. `total` = duration of the assembled video; `avoid = dialogue_intervals(p)`.
7. `build_narration(script, total, vo_dir, avoid)`; for Hindi it writes `vo_hi/engine.txt` (`gemini` or `draft`), then `mix_takes` adds the free takes on top.

---

## 2.2 `common.py` — shared helpers

| Function | Line | Logic |
|---|---|---|
| `ROOT, SHARED, REMOTION` | 9–11 | paths from this file's location |
| `cfg()` | 17 | loads `shared/config.yaml` once (module-level cache `_cfg`). **The config is read once per process**: a running Studio server doesn't see config edits until restarted. |
| `log(*a)` | 25 | print to stderr, flushed (so the Studio's job log sees it live) |
| `run(cmd, check)` | 30 | `subprocess.run` capturing output; on failure prints the last 4000 chars of stderr and raises `SystemExit("command failed: …")` |
| `ffmpeg(*args, check)` | 40 | `run([ffmpeg, -hide_banner, -nostdin, -y, …])`. `-nostdin` stops ffmpeg from eating terminal input; `-y` overwrites outputs. |
| `probe(path)` | 45 | ffprobe JSON → `{path, width, height, fps, duration, codec, pix_fmt, transfer, primaries, hdr, audio_tracks}`. fps from `avg_frame_rate`. **If the transfer is untagged but the stream is 10-bit BT.2020, it assumes PQ (`smpte2084`)**, because some PS5 files lack the tag. `hdr = transfer in (smpte2084, arib-std-b67)`. |
| `even(x)` | 71 | round to an even number (yuv420 needs even dimensions) |
| `to_sdr(src, w, h)` | 76 | ffmpeg filter string. SDR source: `scale` keeping limited range. HDR source: `zscale` to linear light (`npl=100`), `format=gbrpf32le` (float RGB), `zscale=p=bt709` (gamut), `tonemap=<hable>` (config), `zscale=t=bt709:m=bt709:r=tv`, `format=yuv420p`. |
| `sdr_only(src)` | 86 | same tone-map without scaling (used after a crop, and for 4K thumbnail stills) |
| `video_encode_args(kind)` | 96 | encoder args for re-encodes: `h264_videotoolbox` at the config bitrate (or libx264 CRF). **Always tags `-color_range tv` + bt709**, because videotoolbox otherwise tags full range and players show limited pixels washed out (found in Part 4). |
| `fmt_time(t)` | 110 | `MM:SS.ss` or `H:MM:SS.ss` |
| `parse_time(s)` | 118 | `"1:02:03.5"`, `"12:04"`, `734.2` → seconds |
| `Project` | 129 | a project folder: `dir`, `kind` (`shorts` if the path contains `2-shorts`), `raw` (`source/` for Shorts), `work`, `out`. The constructor creates the three folders. Name resolution: absolute or existing paths are used as given; otherwise it searches `1-long-form/projects` then `2-shorts/jobs` (reversed when `kind="shorts"`). Methods: `path(name)` = `work/name`, `has`, `load`/`save` (JSON, UTF-8, no ASCII escaping), `sources()` = video files in raw/ sorted by name, `media()` = media.json or exit. |
| `split_range(media, start, end)` | 179 | maps a range on the **joined timeline** (several recordings back to back) to `[(source, local_start, local_end)]` pieces. Each source has an `offset` in media.json. |

**Gotcha:** `Project(...)` creates `raw/ work/ output/`. Calling it on a typo'd name creates an empty project
folder. (`./vp prep` on the ambiguous `"gta 6/9"` resolved to the long-form folder; always pass
`2-shorts/jobs/...` for Shorts.)

---

## 2.3 `ingest.py`

**`download(url, job_dir)`** (line 7) runs `yt-dlp -S res:2160,fps --merge-output-format mp4 -o source/%(title).80s.%(ext)s --no-playlist`.

**`ingest(proj_dir, force)`** (line 17):
1. `probe` every source, give each a cumulative `offset`, log specs. Mixed frame rates only produce a warning.
2. Write `media.json` = `{sources: [...], duration, hdr}`.
3. Proxy (skipped if it exists, unless `--force`). Per source:
   ```
   ffmpeg -i SRC -map 0:v:0 -map 0:a:0? -vf "fps=30,<to_sdr 720p>" -c:v h264_videotoolbox -b:v 4M
          -c:a aac -b:a 128k -ar 48000 -ac 2 proxy_partNN.mp4
   ```
   `0:a:0?`: the `?` makes the audio map optional (silent sources don't fail). One part is renamed to `proxy.mp4`; several are joined with the concat demuxer (`-c copy`).
4. `audio16k.wav`: mono 16 kHz from the proxy, for Whisper and loudness analysis.

The proxy is **SDR 720p30**. Everything visual (sheets, frames, analysis, the Studio player) uses it; the 4K
original is only touched by `cut`, `finish`, thumbnails and Shorts.

---

## 2.4 `transcribe.py`

| Function | Line | Logic |
|---|---|---|
| `HALLUCINATIONS` | 7 | regex for typical Whisper hallucinations ("thanks for watching", "subscribe", "amara.org", lone ♪) |
| `romanize(text)` | 12 | Devanagari → rough Roman via `indic_transliteration` IAST, strips diacritics, drops the inherent final schwa. Reference only. |
| `srt_time(t)` | 27 | SRT timestamp |
| `transcribe_file(wav, language)` | 34 | `mlx_whisper.transcribe(model=whisper-large-v3-turbo, word_timestamps=True, language=config (en), initial_prompt=…, condition_on_previous_text=False, no_speech_threshold=0.6, compression_ratio_threshold=2.2, hallucination_silence_threshold=2.0)`. The last option is retried without if the installed version doesn't support it (`TypeError`). `condition_on_previous_text=False` prevents one hallucination from snowballing into the next segments. |
| `clean_segments(res)` | 49 | drops segments with high no-speech probability + low confidence, hallucination matches, or `avg_logprob < -1.2`; keeps words as `{w, s, e}` (rounded to ms) |
| `transcribe(proj_dir, language)` | 65 | writes `transcript.json` (segments + words), `transcript.srt`, `transcript.txt` (`[MM:SS.ss-MM:SS.ss] text`, plus the romanized form for Devanagari) |

**Why `language: en`:** GTA dialogue is English; auto-detect once labelled a file Japanese and produced garbage.
Song lyrics on the radio are transcribed too and count as "dialogue" for placement (use `over_dialogue` over songs).

---

## 2.5 `analyze.py`

| Function | Line | Logic |
|---|---|---|
| `motion_per_second(proxy, duration)` | 14 | decodes the proxy at 4 fps, 160×90 gray (`-f rawvideo`, read into numpy), mean absolute frame difference, averaged per second |
| `loudness_per_second(wav, duration)` | 30 | RMS in 0.25 s hops → dB; per second: energy mean (`10·log10(mean(10^(dB/10)))`) and peak |
| `rolling_median(x, win)` | 49 | `scipy.ndimage.median_filter` |
| `detect_events(proxy)` | 55 | one ffmpeg pass with `blackdetect=d=0.5:pix_th=0.10, freezedetect=n=0.003:d=2, scdet=t=12`; parses black ranges, freeze ranges and scene-cut times from stderr |
| `runs(mask, min_len)` | 70 | boolean mask → `[(start, end)]` runs of at least `min_len` |
| `zscore(x)` | 83 | standardise (0 if constant) |
| `analyze(proj_dir, top)` | 89 | see below |
| `bar(v, lo, hi)` | 157 | 8-char `█·` bar for timeline.md |
| `write_timeline(p, d, speech)` | 164 | writes `timeline.md`: highlight candidates, dead stretches, then one row per 10 s with motion bar, loudness bar, flags (`DEAD`, `BLACK`, `SPIKE×n`, `cuts×n`) and the dialogue spoken in that window |

`analyze()` steps:
- **Spikes:** per-second peak > 31-s rolling median + `spike_db` (8 dB); the rising edge counts.
- **Speech mask:** from the transcript.
- **Dead time:** (motion ≤ 20th percentile AND loudness < 35th percentile AND no speech) OR black OR frozen, for at least `dead_min_seconds` (4).
- **Highlight score:** `z(smoothed motion) + 1.2·z(smoothed loudness) + 1.5·(spike density) + 0.5·(scene-cut density)`, minus 3 in dead time.
- **Candidates:** a greedy pick of the top 12 non-overlapping 45 s windows (−20 s / +25 s around each peak).
- Writes `analysis.json` and `timeline.md`.

Under the "never cut gameplay" rule, dead stretches are informational only (useful to spot long menus or loading
screens).

---

## 2.6 `sheets.py`

`grab(proxy, t, out)` (line 10): `ffmpeg -ss t -i proxy -frames:v 1 -vf scale=320:180 -q:v 4`. Input seeking with
`-ss` before `-i` is fast and frame-accurate when re-encoding.

`sheets(proj_dir, every, start, end, at, name, source)` (line 16):
- Times are either `at` or `arange(start, end, every)`, with `every` defaulting to `max(2, span/48)`.
- Frames go into 4×4 grids of 320×180 tiles, each with a yellow `MM:SS.ss` label (OpenCV), saved as `work/sheets/<name>_NNN.jpg` (JPEG 82). The paths are printed to stdout.
- This is how Claude "watches" the video, and what the strict sync check uses.

---

## 2.7 `render.py` — cut, mix, export

### Cutting

| Function | Line | Logic |
|---|---|---|
| `intermediate_args(kind)` | 11 | for re-encoded pieces: final-quality video + **PCM** audio in `.mov` (concat-safe; AAC would add priming gaps at every join) |
| `encode_piece(src, a, b, vf, out, fade, filter_complex, kind, af_extra, fade_in, fade_out)` | 18 | re-encodes one range: `-ss a -t d -i SRC`; silent sources get an `anullsrc` input; audio `aresample=48000` + optional fades (only if the piece is longer than 3× the fade) + `af_extra` (mutes); video via `-vf` or `-filter_complex [0:v:0]…[v]` |
| `encode_tracked(…)` | 40 | person-blur version: second input = the mask video. Graph: `[pre]split[o][bb]; [bb] downscale ×4, boxblur, upscale [bl]; [mask] scale, gray, fps 60 [m]; [bl][m] alphamerge [ba]; [o][ba] overlay`. The blurred copy shows only where the mask is white. |
| `concat(parts, out, workdir)` | 57 | one part → rename; else the concat demuxer with `-c copy`, then deletes the parts |
| `target_fps(media, kind)` | 71 | max source fps capped at `max_fps` (60) |
| `assembled(p)` | 76 | `assembled.mkv` (stream-copied) or `assembled.mov` (re-encoded), whichever exists |
| `keyframes(path)` | 84 | `ffprobe -show_entries packet=pts_time,flags`, keeps packets flagged `K` → sorted keyframe times. On a 4K file this reads every packet header (a few seconds). |
| `can_copy(media, censors, h)` | 92 | stream copy is possible when `copy_video` is on, there are no censors, HDR is kept (or the sources are SDR), all sources share one codec, and all are already at the target height |
| `copy_segments(media, keep, fade, tmp)` | 101 | **the no-re-encode cut** (below) |
| `load_cutlist(p)` | 134 | cutlist.json with times parsed |
| `cut_long(proj_dir, preview)` | 145 | the `cut` command (below) |

**`copy_segments`**
1. Merges keep ranges that touch (< 0.05 s apart). Chapter markers are separate keep entries, and merging them avoids audio fades at chapter boundaries.
2. For each merged range and each source piece, moves the start **back** to the keyframe at or before it (`max(k ≤ a)`). Stream copy can only start on a keyframe; going back keeps up to ~0.5 s extra and never loses gameplay.
3. Runs `ffmpeg -ss a -i SRC -t d -map 0:v:0 -map 0:a:0 -c:v copy -af <fades> -c:a pcm_s16le -ar 48000 -ac 2 segNNNN.mkv`. The video is copied bit for bit; only the audio is decoded (to PCM, lossless) so fades are click-free. Fades apply only at real cuts: no fade-in on the first range, no fade-out on the last.
4. Builds the **cutmap**: `{src_start, src_end, out_start}` per piece, using the keyframe-adjusted start, so the mapping is exact.

**`cut_long`**
1. If `can_copy` → `copy_segments` → `assembled.mkv`.
2. Otherwise (censors, or HDR tone-mapping) it re-encodes per keep range, splitting each source piece at censor boundaries so the slow 4K censor filters only run on the censored stretches. Tracked censors call `track.build_mask` then `encode_tracked`; box censors use `censor.video_chain`. Fades are skipped where pieces touch (chapter marks).
3. Deletes the other `assembled.*` (only one at a time) and concatenates.
4. Saves `cutmap.json`. Chapters: each keep entry with a `chapter` label at its mapped start, plus `cl["chapters"]` entries placed anywhere (warns if one falls in a cut). If the first chapter isn't at 0, an "Intro" chapter is inserted (YouTube requires the first chapter at 0:00). Writes `output/chapters.txt` (`MM:SS title`).
5. `--preview` uses the proxy as the source and writes `preview.mov`.

### Timeline helpers

| Function | Line | Logic |
|---|---|---|
| `dialogue_intervals(p, merge_gap, timeline)` | 228 | every transcript word `(s, e)`, sorted; words less than 0.8 s apart merge into one interval. For `assembled`, each interval is clipped to every cutmap piece it touches and shifted by `out_start − src_start`. |
| `gaps(p, min_len, timeline)` | 252 | the complement of the dialogue intervals over the total length, keeping windows ≥ `min_len` |
| `map_time(cutmap, t)` | 264 | source second → assembled second (±0.01 s tolerance), `None` if cut |

### Export

| Function | Line | Logic |
|---|---|---|
| `P3_D65_1000` | 272 | ST 2086 mastering display string: P3 primaries, D65 white, 1000 nits max / 0.0001 min (the usual PS5/consumer HDR master) |
| `hdr10_levels(video, cache, every)` | 275 | **measures MaxCLL/MaxFALL**: grabs a frame every 20 s at 960×540 as 10-bit RGB (`scale=…:in_range=tv:out_range=pc,format=gbrp10le`), converts code values to nits with the PQ EOTF (constants m1, m2, c1, c2, c3 from SMPTE ST 2084) on max(R,G,B) per pixel. MaxCLL = the highest 99.99th-percentile pixel over all frames (ignores single hot pixels); MaxFALL = the highest frame average. Cached in `work/hdr_levels.json`, keyed by the video path. |
| `finish(video_in, out, kind, narration, overlays, music, music_db, audio_only)` | 314 | the final mix (below) |
| `export_check(out, source)` | 398 | the PASS/FAIL delivery report (below) |
| `video_name(p)` | 441 | `gta 6/12` → `gta-6_12` |
| `vo_paths(p, lang)` | 448 | `en`/None → `voiceover.json`, `vo/`; `hi` → `voiceover_hi.json`, `vo_hi/` |
| `finish_long(proj_dir, music, lang, video)` | 455 | picks the narration for the language. A language other than `long.video_lang` (hi) without `--video` produces **audio only**: `output/<name>_audio_<lang>.m4a` + srt. Otherwise renders `<name>_final_<lang>.mp4`, runs `export_check` (wrapped so a check error never fails a finished render), copies the captions srt, and extracts the full mix as `<name>_audio_<lang>.m4a` (`-c:a copy`). |
| `thumbnails(proj_dir, n)` | 489 | 40 frames from the final video; score = Laplacian variance (sharpness) × (1 + mean saturation/128); keeps the best `n`, at least `duration/(2n)` apart |

**`finish` step by step**
1. `copy_video = not overlays`. If copying an HDR source: measure `hdr10_levels` and prepend the **input** options `-mastering_display:v P3_D65_1000 -content_light:v CLL,FALL`. These must come *before* `-i`: they attach HDR10 side data to the copied stream.
2. Overlays (Shorts only, in practice): each extra input is shifted with `setpts=PTS-STARTPTS+start/TB` and stacked with `overlay=eof_action=pass`.
3. Audio graph:
   - `[0:a]` → 48 kHz stereo `[g]`.
   - With narration, `asplit` it: one copy is the **sidechain** for `sidechaincompress=threshold=0.02:ratio=4:attack=15:release=400` on the game audio (the game dips while the voice talks), the other is mixed in.
   - Music (optional): looped (`-stream_loop -1`) at −22 dB.
   - `amix=normalize=0` (no automatic level halving).
4. **Loudness, three passes, audio only (fast):**
   - Pass 1: `loudnorm` in measure mode gives the integrated loudness of the mix. `gain = −14 − measured`.
   - Passes 2–3: apply `volume=gain`, upsample to 192 kHz, `alimiter` at true-peak −1.5 dB minus `audio.limiter_headroom` (2.5 dB; AAC overshoots, most on gunfire), back to 48 kHz, and measure with `ebur128`. If it's more than 0.3 LU off (the limiter lowers loudness on peaky game audio), correct the gain and re-measure once.
5. Video args: copy, or `video_encode_args` when overlays exist. When copying VP9 with `long.fix_vp9_range`, add `-bsf:v vp9_metadata=color_range=tv -color_range tv` (**the PS5 range fix**) plus explicit container tags (`bt2020` / `smpte2084` / `bt2020nc` for HDR).
6. `audio_only`: just the mix as AAC 320k (the English track). The encoder comes from `aac_encoder()`: Apple AudioToolbox `aac_at` (config `audio.aac_encoder`) when ffmpeg has it, else the native `aac`. The native encoder put a +0.7 dBFS burst into Part 13 (28:33) although the mix peaked at −3.95; `aac_at` gave −3.7 on the same mix.
7. Otherwise: `-c:a <aac_encoder()> -b:a 320k -movflags +faststart -shortest`. `faststart` moves the index to the front so YouTube can start processing before the upload finishes.

**`export_check`**
- ffprobe for the video stream (codec, size, rate, pix_fmt, colour tags, side data) and the audio stream.
- For VP9 it decodes 0.05 s with `-bsf:v trace_headers` and reads the `color_range` bit from the bitstream itself: the flag YouTube trusts.
- Loudness via `ebur128=peak=true` on audio only (`-vn`).
- Rows: resolution ≥ 2160; colour range tv and primaries bt2020/bt709; stream range bit = 0 ("limited (correct)"); HDR10 mastering display and MaxCLL/MaxFALL present; audio AAC; loudness within ±0.5 of −14 with peak < −1; codec same as the recording ("stream-copied").
- Written to `output/<name>_hi_export_check.txt`.

---

## 2.8 `voice.py` — TTS, placement, own voice

### Engines

| Function | Line | Logic |
|---|---|---|
| `profile(name)` | 30 | `config voice.profiles[name]` or None |
| `_pipe(lang)` | 38 | cached Kokoro `KPipeline` per language code (`en→a`, `hi→h`) |
| `_blend(pipe, spec)` | 47 | weighted average of Kokoro voice embeddings (the channel voice = 50% am_puck + 50% am_fenrir) |
| `kokoro_tts(text, voice, speed, lang)` | 54 | profile → blended voice + speed; stock voices starting with `h` are Hindi; returns float32, 24 kHz |
| `voice_fx(y, prof)` | 73 | `rubberband` pitch shift with preserved formants + the profile's ffmpeg `fx` chain (high-pass, EQ, compressor), via temp wavs |
| `parler_tts(text, description)` | 91 | Indic Parler-TTS on MPS; the voice is chosen by a text *description* (speaker "Rohit", tone, pace); fixed seed 7 for repeatability |
| `GeminiUnavailable` | 114 | raised when Gemini can't be used (cap or balance), which triggers the free fallback |
| `_gemini_budget(add)` | 118 | daily counter in `shared/brand/.gemini_usage.json` (`{date: n}`; the file only keeps today), returns `(used, daily_limit)` |
| `gemini_tts(text, style, voice, model)` | 133 | see below |

**`gemini_tts`**
1. Reads the key from `~/.config/gemini_key` (never logged; replaced by `<key>` in error messages).
2. Prompt format: `### DIRECTOR'S NOTES` (persona, the mood's style line, accent, "only speak the transcript") then `#### TRANSCRIPT <text>`. Earlier, a plain "Say this…" prefix got read aloud; separating notes from transcript fixed it.
3. POST to `generativelanguage.googleapis.com/v1beta/models/<model>:generateContent` with `responseModalities: [AUDIO]` and the prebuilt voice (Puck).
4. Refuses with `GeminiUnavailable` if today's count ≥ `daily_limit` (80).
5. Up to 5 attempts:
   - Success: increment the counter, sleep `pace_seconds` (4) to stay under the per-minute limit.
   - **429:** parse `details[].violations[].quotaId` and `retryDelay`. A per-minute limit (and wait ≤ 120 s) means wait and retry; a daily/billing limit raises `GeminiUnavailable`.
   - 402/403 mentioning billing/prepay/balance → `GeminiUnavailable`.
   - 500/503 → back off 8 s × attempt.
   - Anything else → `SystemExit`.
6. Decodes base64 16-bit little-endian PCM; the sample rate comes from the `mimeType` (`rate=24000`).

### Audio utilities

| Function | Line | Logic |
|---|---|---|
| `to_sr(y, sr)` | 191 | librosa resample to 24 kHz |
| `trim(y, db)` | 199 | trim leading/trailing silence (40 dB) |
| `tempo(y, factor)` | 206 | ffmpeg `atempo` (speed without pitch change) |
| `strip_noise_bursts(y, sr, max_ms, min_centroid)` | 218 | **Gemini appends ~100–150 ms of loud digital noise after the last word.** Splits on silence (35 dB); if the first/last non-silent chunk is ≤ 300 ms and hissy (spectral centroid > 4200 Hz), cuts it; repeats up to 4 times; then a 10 ms fade at both ends. Also applied to cached Gemini lines (older caches predate the fix). |
| `tighten(y, max_pause)` | 245 | shortens pauses **inside** a line to `max_pause` (0.14 s): splits on silence, keeps each chunk with 8 ms fades, inserts at most 0.14 s of silence between chunks. TTS engines pause too long at commas, which sounds robotic. |
| `fix_pronunciation(text, lang)` | 263 | string replacements from `voice.pronounce.<lang>`; called twice: shared `hi`, then engine-specific `hi_parler` (Parler says "6" as "chhe", so it gets spelled out) |

### `synth(text, engine, voice, cache_dir, mood)` (line 270) — one line of TTS
1. **Mood merge:** the mood's `description` (Parler), `gemini` style line, `speed`, `pitch` override the profile.
2. Engine from the profile (`hindi` → gemini); pronunciation fixes.
3. **Cache key** = SHA-1 of engine, voice, merged profile, mood, `max_pause`, a version tag `v2`, and the text. The same line in the same mood is never synthesised twice (this is what keeps Gemini costs down on re-runs). Changing any of those inputs, including config values, creates a new key. To force a fresh take, rename the cached wav (that's how single lines were regenerated).
4. Gemini: synth + `strip_noise_bursts`; no extra speed/pitch (Gemini acts the mood itself). On `GeminiUnavailable` it recurses with the Parler fallback, so a job never fails or overspends.
5. Then `trim → to_sr → tighten`, `tempo` for non-Kokoro profiles with speed ≠ 1, `voice_fx`, normalise the peak to 0.89 × mood gain (soft moods sit quieter), write to the cache.

### Placement

| Function | Line | Logic |
|---|---|---|
| `find_slot(at, length, avoid, margin)` | 318 | earliest start ≥ `at` where `[start, start+length]` doesn't touch any avoid interval ± margin (0.35 s): jump to the end of the clashing interval and retry (max 500 hops) |
| `build_narration(script_path, total, out_dir, avoid)` | 404 | the voiceover engine (below) |

**`build_narration`** per line, in order:
1. Logs `PROGRESS line n/N` (for the Studio).
2. `at = max(line.at, cursor)`: a line can't start before the previous one ends plus `gap` (0.15 s); if it had to wait, the note says "pushed".
3. Audio = the user's recording (`recorded_line`) or `synth(...)`.
4. If `until` is set and the line is longer than its slot, speed it up to fit, but at most `max_speed` (1.12). Real voices are never sped up.
5. If not `over_dialogue` and `avoid` is given: `find_slot` with margin 0.35. A shift > `max_dialogue_shift` (8 s) is reported as **MOVED** ("check it still matches the picture"); smaller ones as "moved".
6. **LATE**: if `event_end` is set and the final start is more than `max_event_delay` (3 s) after it.
7. **OVERFLOWS** past `until` / **RUNS PAST THE END**.
8. Adds the samples into one float track (overlaps sum).
9. **Caption word timing:** words get time proportional to their length (+2), spread over the line, written to `words.json` (used by the Shorts caption overlay).
10. SRT entry, report line `#NN start–end (len, xspeed) note`.

Outputs: `narration.wav` (24 kHz mono, clipped to ±1), `words.json`, `captions.srt`, `report.txt`.

### Own voice

| Function | Line | Logic |
|---|---|---|
| `recorded_line(path, cache)` | 329 | enhance (cached by path+mtime+preset), then `silenceremove` at both ends (reverse trick: remove leading silence, reverse, remove again, reverse back) |
| `record_guide(script_path, out_md)` | 346 | markdown table of lines to record (`line_01.m4a` …) |
| `recorded_take(path, cache)` | 363 | enhance without trimming (a take's timing is exact) |
| `mix_takes(out_dir, work_dir, total)` | 378 | adds each free take (`myvoice/takes.json [{at, file}]`) into `narration.wav` at its time **without moving it away from dialogue** (the user's voice has priority; `finish` ducks the game under it); appends `TAKE …` lines to the report |
| `voice_test(text)` | 471 | the same text in hm_omega, hm_psi, hf_alpha, hf_beta and Parler → `shared/brand/voice_samples/` |
| `enhance_my_voice(src, out)` | 493 | to mono 48 kHz → Demucs `htdemucs --two-stems=vocals` (isolate the voice) → `rubberband pitch=0.95 formant=shifted` (slightly deeper) + the `my_voice.chain` (high-pass, FFT denoise, EQ, high shelf, de-esser, compressor, gate, low shelf) → measure loudness → gain to −16 LUFS + limiter. The source is never modified. |

---

## 2.9 `shorts.py`

| Function | Line | Logic |
|---|---|---|
| `follow_path(p, start, end, src, crop_w)` | 25 | for `layout: follow`: proxy at 10 fps 320×180 gray; frame differences with the top/bottom 12% (HUD) zeroed; per frame the motion-weighted horizontal centroid, pulled back to centre when motion is weak (confidence weighting); Gaussian-smoothed over ~1.2 s; clamped so the crop stays inside the frame → `[(t, x_px)]` |
| `reframe_filter(src, layout, offset, crop_path, fps, tmpdir)` | 53 | crop width = `even(src_h × 1080/1920)`. **blur**: a full frame scaled to 1080 wide in the middle over a blurred, darkened, 9:16-filled copy of itself. **follow**: `sendcmd` file of `crop@c x <px>` commands at each time + `crop@c`. **center**: a fixed crop at centre + `offset` × half the slack. All end with `to_sdr` to 1080×1920. Returns `(filter, uses_filter_complex)`. |
| `transcript_words(p, start, end)` | 72 | transcript words inside a range, relative to the clip start (romanized) |
| `clip_segments(clip)` | 86 | a clip is one range or several `segments` (each may override layout/offset/volume) stitched together; returns segments with their `out` offset and the total duration |
| `segment_words(p, segs)` | 101 | transcript words on the stitched clip timeline |
| `segment_dialogue(p, segs)` | 116 | game speech on the clip timeline (narration avoids it) |
| `slugify(s)` | 128 | file-safe slug, max 40 chars |
| `audio_plan(clip, voice_mode, voice_profile)` | 133 | `original` (keep the audio, transcript captions, no narration) or `custom` (narrate the `voiceover` lines; `remove_voice` default true = strip speech with Demucs; captions default `voiceover`). The channel's Shorts style uses `custom` with `remove_voice: false`: narration over the kept game audio. |
| `make(proj_dir, ids, music, voice_mode, voice_profile)` | 153 | per clip: re-encode each segment with `reframe_filter` (`encode_piece`, kind `shorts`: videotoolbox 30M, 50 ms fades) → concat → optional Demucs voice removal → narration via `build_narration` (with `avoid` = game speech when the voice is kept) → captions (`voiceover` / `transcript` / `both` / `none`) → Remotion overlay (`ShortOverlay`: captions + hook + progress bar, or `EditOverlay` for music edits) → `finish` (overlay forces a re-encode, which Shorts need anyway). Writes `output/short_XX_<slug>.mp4`; `_original-voice` suffix when forced original on a narrated clip. Then `build_metadata`. |
| `build_metadata(proj_dir)` | 244 | per rendered Short: description = clip description + follow line + (credit only if `include_credit`) + hashtags; tags joined; checks YouTube limits (title 100, description 5000, tags 500); schedule/order; writes `metadata.json` and `upload.md` (shared settings once, then each Short with ``` copy blocks) |

---

## 2.10 `overlay.py` — Remotion bridge

| Function | Line | Logic |
|---|---|---|
| `render(composition, props, out)` | 9 | writes the props to a temp JSON and runs `npx remotion render src/index.ts <Composition> out --props=… --codec=prores --prores-profile=4444 --pixel-format=yuva444p10le` in `shared/remotion`: a transparent ProRes 4444 video for ffmpeg to overlay |
| `caption_style()` | 25 | `config.captions` |
| `short_overlay(out, duration, fps, words, hook, …)` | 30 | `ShortOverlay` props: size, fps, frames, words, hook text/seconds, progress bar, caption style |
| `long_card(out, kind, text, sub, …)` | 40 | `LongCard` (chapter/title/subscribe), 4K. Unused for long-form finals now. |
| `thumbnail(image, out, mission, title, tag, game, side, focus, …, label)` | 48 | removes letterbox bars (`cropdetect` on the image, then crop), copies the image into `remotion/public/thumbs/<hash>.jpg`, runs `npx remotion still … Thumbnail`, converts the PNG to JPEG (q2, under YouTube's 2 MB), deletes the temp files |
| `edit_overlay(out, duration, fps, texts, accent)` | 85 | `EditOverlay` (timed text cards for music edits) |

Remotion compositions live in `shared/remotion/src/` (`Root.tsx` registers `ShortOverlay`, `LongCard`,
`EditOverlay`, `Thumbnail`; size/fps/duration come from props via `calculateMetadata`). Preview and edit them
with `cd shared/remotion && npm run studio`.

---

## 2.11 `censor.py` — nudity scan and censor filters

| Function | Line | Logic |
|---|---|---|
| `NUDE` | 16 | NudeNet classes that count as nudity (exposed only) |
| `scan(proj_dir, fps, min_score, gap, pad)` | 21 | proxy at 2 fps, 640×360 BGR via a pipe; NudeNet on each frame; hits ≥ 0.45 → union box; hits less than 1.5 s apart merge into scenes; boxes padded 6%/8%; times padded 0.6 s → `nudity.json`; sheets of the flagged frames (`nudity_*.jpg`) for review |
| `_box_px(box, w, h)` | 84 | normalised box → even pixel box, at least 16 px, clamped to the frame (no box = full frame) |
| `local_censors(censors, src_offset, a, b)` | 94 | censors overlapping a piece, with `t0/t1` relative to the piece |
| `video_chain(base_vf, items, w, h)` | 105 | a filter graph that chains one step per censor, each with `enable='between(t,t0,t1)'`. **black**: `drawbox` fill (with a box) or a full black card + `drawtext` "Scene skipped" (no box). **pixelate**: crop → downscale ×n (area) → upscale (neighbor) → overlay back. **blur**: crop → `boxblur` (radius from box size) → overlay back. |
| `audio_mutes(items)` | 137 | `volume=0` enabled during censors with `mute: true` |

## 2.12 `track.py` — blur one moving person

Used when a censor has `"track": {"target": [[t,x,y]…], "keep": [[t,x,y]…]}`.

| Function | Line | Logic |
|---|---|---|
| `_overlap(a, b)` | 20 | box intersection area |
| `_hist(img)` | 27 | HSV 3-D colour histogram (18×8×6 bins), L1-normalised: the person's "look" |
| `_frame(p, t)` | 34 | one 1280×720 BGR frame from the proxy |
| `_ref_hists(p, yolo, refs)` | 42 | for each example `[t, x, y]`: YOLO person boxes in that frame, pick the box containing the point (or nearest), histogram of the crop |
| `detect(p, start, end, spec)` | 58 | proxy at 10 fps; YOLOv8n + **ByteTrack** (`track(persist=True)`) gives stable person IDs within a shot. Score per box = max correlation with target examples − max correlation with keep examples. Decision per frame: blur a track if its average score within ±1 s is > 0.03 (IDs can jump at camera cuts, so it's decided per moment, not per ID). |
| `build_mask(p, censor, hold, spread, pad)` | 110 | holds the last box through detection gaps ≤ 1.2 s; union of boxes over ±0.15 s (no flicker); pads 15%; Gaussian-feathered edges; writes a 960×540 gray 10 fps H.264 mask `work/masks/<start>_<end>.mp4` (white = blur), cached |
| `preview(p, censor, out_jpg, at)` | 150 | proxy frames blended with a blurred copy through the mask, in a grid: **always check this before a 4K render** |

## 2.13 `stems.py` and `cleanup.py`

**`stems.remove_voice(video_in, video_out, bed_gain_db)`**
- Extracts the audio, runs Demucs `--two-stems=vocals` on the Apple GPU (`-d mps`), and replaces the clip's audio with `no_vocals.wav` + 10 dB gain (the separated bed is quieter).
- The video is stream-copied.
- Used for third-party footage and `remove_voice` Shorts.

**`cleanup.py`**

| Function | Line | Logic |
|---|---|---|
| `_size`, `_gb` | 12, 19 | sizes for the report |
| `_trash(p)` | 24 | `shutil.move` into `~/.Trash`. If the name exists there, it appends `(<parent folders> HH.MM.SS)` and a counter. Falls back to Finder via `osascript` if the move fails. Restorable until the Trash is emptied. |
| `cleanup(proj_dir, confirm, keep_lang)` | 45 | finds exactly one final `*_hi.mp4` (not an audio file), else exits. Doomed = everything in `output/` except that file, plus `work/` and `raw/`, plus **the original recording**, found by matching inodes of `raw/` files against video files in the game folder, its parent and the config `studio.recordings` folders (`~/temp gta 6`) (the hard-link twin). Space freed is computed per unique inode (a hard-linked file counts once). Prints the plan; with `--confirm` trashes each item and renames the final to `<name>.mp4`. |

The final Hindi video is never in the doomed list **(user rule 2026-11-25)**.
