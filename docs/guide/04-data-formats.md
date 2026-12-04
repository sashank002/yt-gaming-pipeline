# 4. Data formats

All times are seconds (float) unless written as strings like `"12:04.5"` (parsed by `parse_time`).
**Source timeline** = the joined raw recordings. **Assembled timeline** = after the cut (what the viewer sees).
With no cuts the two are identical.

## 4.1 Long-form `work/` files, in creation order

| File | Written by | Content |
|---|---|---|
| `media.json` | ingest | `{sources: [{path, width, height, fps, duration, codec, pix_fmt, transfer, primaries, hdr, audio_tracks, offset}], duration, hdr}`. `offset` = start of this source on the joined timeline. |
| `proxy.mp4` | ingest | 720p30 SDR H.264 4 Mbit/s + AAC. Used for everything visual. |
| `audio16k.wav` | ingest | mono 16 kHz, Whisper + loudness input |
| `transcript.json` | transcribe | `{language, segments: [{start, end, text, roman, words: [{w, s, e}]}]}` (source timeline) |
| `transcript.txt` / `.srt` | transcribe | human-readable versions |
| `analysis.json` | analyze | `{duration, motion[], loud_db[] (per second), spikes[], black[[a,b]], freeze[[a,b]], scenes[], dead[[a,b]], candidates[{peak, start, end, score}]}` |
| `timeline.md` | analyze | candidates, dead stretches, one row per 10 s: `time motion-bar loud-bar flags "dialogue"` |
| `sheets/<name>_NNN.jpg` | sheets | 4×4 frame grids with time labels |
| `cutlist.json` | **Claude** | see §4.2 |
| `assembled.mkv` | cut | stream-copied cut (VP9 video + PCM audio). `assembled.mov` if re-encoded. |
| `cutmap.json` | cut | `[{src_start, src_end, out_start, label}]`, one entry per assembled piece |
| `nudity.json` | nudity | `[{start, end, score, labels[], box[x,y,w,h] 0..1, frames[]}]` |
| `masks/<s>_<e>.mp4` | track | blur mask (white = blur), 960×540 gray 10 fps |
| `voiceover_hi.json` / `voiceover.json` | **Claude** / Studio | see §4.3 |
| `_voiceover_hi.json` | voiceover | generated copy with `audio` keys / draft voice swap. **Never edit.** |
| `vo_hi/`, `vo/` | voiceover | `narration.wav` (24 kHz mono), `report.txt`, `words.json` `[{text, start, end}]`, `captions.srt`, `cache/<hash>.wav` (one per synthesised line), `engine.txt` (`gemini` or `draft`: written by `./vp voiceover --lang hi` and by Studio jobs; the final-render gate reads it) |
| `voiceover_script.md` | Claude / Studio | readable table of the Hindi lines |
| `myvoice/` | Studio | `line_NN.<webm\|m4a\|ogg>` (own recording for line NN), `takes/take_<ms>.<ext>`, `takes.json [{at, file}]`, `settings.json {ai_lines}`, `preview/` (enhanced previews), `removed/` (never deleted) |
| `approvals.json` | Studio | `{script\|cutlist\|clips: {at, note, hash?, by?}, uploaded?: {at, by}}` |
| `upload_checklist.json` | Studio | `{thumbnail_set, audio_track_added, chapters_in_desc, playlist, end_screen, related_video: bool}` (Upload tab) |
| `hdr_levels.json` | finish | `{video, maxcll, maxfall}` |
| `ui_frames/<t>.jpg` | Studio | frame-strip cache |
| `cards.json`, `cards/`, `overlays.json` | cards | chapter/title cards (not used for long-form finals) |
| `thumbsrc/` | Claude | 4K tone-mapped stills for thumbnails |

## 4.2 `cutlist.json`

```json
{
  "keep": [
    {"start": "0:00", "end": "3:06", "label": "Driving to the Swamp", "chapter": "Driving to the Swamp"},
    {"start": "3:06", "end": "13:32.08", "chapter": "Searching the Swamp"}
  ],
  "chapters": [{"at": "7:05", "title": "Kingfishers Fight"}],
  "censor": [
    {"start": "12:03.5", "end": "12:09", "mode": "blur", "box": [0.3, 0.2, 0.4, 0.6], "mute": false, "label": "…"},
    {"start": "4:38", "end": "7:20", "mode": "blur",
     "track": {"target": [["4:40", 0.52, 0.48]], "keep": [["4:41", 0.3, 0.5]]}}
  ]
}
```
- `keep`: ranges on the source timeline. Touching ranges are merged when stream-copying (chapter labels only).
- `cuts` (written by the Studio's Cut list screen): `[{start, end, reason}]`, the ranges taken out of `keep`: detected stretches > `studio.min_cut`, or any range the user picked. Cuts up to `min_cut` are user overrides and their `reason` starts with the user's note and says `user override: N s, under 30 s`. Restoring one puts the range back into `keep`.
- `chapter` on a keep entry = a chapter at that entry's start. `chapters` = extra chapters at any source time.
- `censor`: `mode` blur | pixelate | black; `box` normalised `[x, y, w, h]` (omit = full frame); `track` = person blur (§2.12). **Any censor forces a re-encode** of the whole video.

## 4.3 Commentary script (`voiceover_hi.json` / `voiceover.json`)

```json
{
  "voice": "hindi",
  "lines": [
    {"at": 18.5, "until": 68, "mood": "warm",
     "tts": "जीटीए 6 के पार्ट इलेवन में आपका स्वागत है। …",
     "caption": "GTA 6 ke Part 11 mein aapka swagat hai. …"},
    {"at": 574.9, "until": 580, "mood": "excited", "over_dialogue": true, "event_end": 573.0,
     "tts": "…", "caption": "…"}
  ]
}
```

| Field | Meaning |
|---|---|
| `voice` | profile name: `hindi` (Gemini; swapped to `hindi_parler` unless `--final`), `channel` (English Kokoro) |
| `at` | intended start, **assembled timeline** |
| `until` | optional end of the slot. A longer line is sped up (≤ ×1.12); beyond that → OVERFLOWS. |
| `mood` | one of the 13 in `config voice.moods`: changes Gemini's style line, Parler's description, speed, pitch, gain |
| `tts` | what the voice reads. Hindi: Devanagari. English: same as caption. |
| `caption` | on-screen/SRT text. Hindi: Roman Hinglish (never Devanagari). |
| `over_dialogue` | `true` = may play over game speech (the game is ducked); otherwise it's moved to the next clear gap |
| `event_end` | when the call/scene this line reacts to ends → `LATE` if the line starts > 3 s after it |
| `audio` | (generated in `_voiceover_hi.json` only) the user's recording to use instead of TTS |

**English and Hindi are index-aligned**: line N of `voiceover.json` is the English version of line N of
`voiceover_hi.json`. The Studio relies on this.

## 4.4 `report.txt` (voiceover result)

```
#11 09:34.90–09:39.03 (4.1s, x1.00)  [over game dialogue]
#12 09:52.69–09:57.79 (5.1s, x1.00)  moved +0.2s (dialogue)
#23 27:18.21–27:21.43 (3.2s, x1.00)  MOVED +28.9s to avoid in-game dialogue — check it still matches the picture OVERFLOWS slot by 4.4s — shorten line
TAKE 03:12.00–03:15.50 (3.5s) [your voice, free take]
```
`#NN placed_start–placed_end (length, xSpeed) [your voice]? notes`. Notes: `pushed +Xs`, `[over game dialogue]`,
`moved +Xs (dialogue)` (fine), `MOVED +Xs` (> 8 s: check), `LATE +Xs`, `OVERFLOWS slot by Xs`, `RUNS PAST THE END`.
Parsed by `app/server/projects.read_report` (regex `REPORT_RE`).

## 4.5 Shorts `work/clips.json`

```json
{"clips": [{
  "id": 1, "start": "25:12", "end": "25:54", "layout": "blur", "offset": 0.0,
  "segments": [["17:22", "17:36.6"], {"start": "50:24", "end": "50:33.6", "layout": "blur", "volume_db": -3}],
  "slug": "air-drop", "hook": "You can AIR DROP in GTA 6 ✈️",
  "title": "…#gta6 #shorts #gta6secrets", "description": "…", "hashtags": ["#GTA6", "#Shorts", "#GTA6Secrets"],
  "audio": "custom", "remove_voice": false, "captions": "voiceover", "voice": "channel",
  "voiceover": [{"at": 0.3, "tts": "…", "caption": "…", "mood": "excited", "over_dialogue": true}],
  "texts": [{"text": "6 AM: gym", "start": 0, "end": 2, "kind": "label"}],
  "upload": {"tags": ["gta 6", "…"], "game_title": "Grand Theft Auto VI", "thumbnail_frame": "0:34",
             "pinned_comment": "…", "playlist": "…", "related_video": "GTA 6 Part 13 (long)",
             "schedule": {"publish_at": "7 Dec 2026, 7:00 PM IST", "order": 1}}
}]}
```
`start/end` (or `segments`) are on the **source** timeline; `voiceover.at` is relative to the clip start.
`audio`: `original | custom`. `captions`: `voiceover | transcript | both | none`. `texts` → EditOverlay instead of
captions. `upload.related_video` = the long part to pick in Studio's *Related video* field (growth rule: every Short links to its full part). `upload.tags` must be a **list** (a string gets split into letters by `", ".join`).

Outputs: `output/short_XX_<slug>.mp4`, `metadata.json` (per Short: order, file, post_at, title, description, tags,
thumbnail_frame, pinned_comment), `upload.md`. Per-clip work: `work/clips/clip_XX_vertical.mov`,
`clip_XX_overlay.mov`, `vo_XX/`.

## 4.6 `output/` (long-form)

| File | Meaning |
|---|---|
| `gta-6_12_final_hi.mp4` | the Hindi 4K video (renamed `gta-6_12.mp4` by cleanup, kept forever) |
| `gta-6_12_audio_hi.m4a` / `_audio_en.m4a` | full mixes for YouTube's multi-language audio |
| `gta-6_12_hi.srt` / `_en.srt` | commentary captions |
| `gta-6_12_hi_export_check.txt` | PASS/FAIL delivery report |
| `chapters.txt` | `MM:SS Title` lines for the description |
| `thumbnail_<a..d>.jpg` | thumbnails |
| `metadata.md` | titles, descriptions (Hinglish + English), tags, each in a ``` block (copy buttons) |

## 4.7 Shared state files

| File | Content |
|---|---|
| `shared/brand/.gemini_usage.json` | `{"YYYY-MM-DD": calls}`, only today |
| `~/.config/gemini_key` | the API key (chmod 600, never printed) |
| `app/app.db` | SQLite tables `approvals`, `jobs`, `events` (§3.2) |

## 4.8 `config.yaml` sections

| Section | Keys |
|---|---|
| top | `ffmpeg`, `ffprobe` (ffmpeg-full paths), `tonemap` (hable) |
| `whisper` | `model`, `language` (en), `initial_prompt` |
| `proxy` | `height` 720, `fps` 30 |
| `analysis` | `dead_min_seconds` 4, `spike_db` 8 |
| `long` | `height` 2160, `max_fps` 60, `encoder`, `hdr: keep`, `fix_vp9_range`, `copy_video`, `video_bitrate` 100M (re-encode only), `x264_crf`, `audio_fade` 0.12, `video_lang: hi` |
| `shorts` | 1080×1920, `max_fps` 60, `video_bitrate` 30M, `default_layout`, `min_len`/`max_len` |
| `audio` | `loudness` −14, `true_peak` −1.5, `limiter_headroom` 2.5, `aac_encoder` aac_at, `duck_threshold` 0.02, `duck_ratio` 4 |
| `voice` | `engine`, `language`, `kokoro_voice`, `profiles` (channel/energetic, storyteller, deep_hype, hindi = Gemini Puck, hindi_parler, hindi_kokoro), `moods` (13 × {gemini, speed, pitch, gain, description}), `gemini` (model, voice, key_file, daily_limit 80, fallback, style; `pace_seconds` defaults to 4 in code), `parler_model`, `pronounce` (hi, hi_kokoro, hi_gemini, hi_parler), `my_voice` (isolate, pitch 0.95, chain, loudness −16), `max_pause` 0.14, `max_speed` 1.12, `max_event_delay` 3.0, `gap` 0.15, `dialogue_margin` (default 0.35), `max_dialogue_shift` (default 8) |
| `captions` | Remotion caption style: font, words_per_page, colours, size, position, uppercase |
| `upload` | YouTube defaults for Shorts upload sheets + `timezone`, `follow_line`, `include_credit` |
| `studio` | `min_cut` (30): cut-list cuts up to this length need the user's "Cut anyway" confirm; `recordings`: folders where new recordings are dropped (default `~/temp gta 6`); New part lists them, cleanup trashes the hard-link twin there |

Changing a `voice` value changes the TTS cache key, so lines get re-synthesised (and Gemini spends calls) on the
next build.
