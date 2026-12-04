# YouTube video editing pipeline

Gaming channel (PS5 gameplay, mostly 4K, often HDR). **No facecam, no live commentary.**
**Language: English by default** (narration, captions, hooks, titles). Hindi only when the user asks for it
on a video (e.g. the "gta 6" long-form mission: Hindi story narration first, English version second). Then: captions in Roman Hinglish (never Devanagari), TTS text in Devanagari, voice profile `hindi`
(= **Google Gemini TTS**, `gemini-3.8-flash-tts`, voice Puck, key in `~/.config/gemini_key`, chosen 2026-11-27; old Parler
voice = `hindi_parler`). English track keeps the Kokoro `channel` voice. Gemini acts each line's `mood` from director's notes. **Write everyday Hinglish, not shuddh Hindi:** use the English word wherever people
normally would (gun, safety, attack, alert, rent collect, relationship, roof, normal life, risky…). Never use
words like hathiyar, hifazat or vasoolna. Write "GTA 6"; the per-engine pronunciation fixes in config handle it.
After generating, Whisper-check the lines: an English word at the very start of a sentence can be misheard (e.g.
"gun shop"), so rephrase those.
Narration uses the custom **channel voice** = "energetic" (`voice.profiles.channel` in config: a blend of Kokoro voices +
pitch + EQ). Alternatives: `storyteller`, `deep_hype`. Claude (you) does the editorial work:
cut lists, clip picks, scripts. No LLM API.

Third-party footage (used with permission): set `"remove_voice": true` so the original speaker is stripped
(Demucs), narrate in our own words, use only gameplay/trailer shots (no other creator's face), and credit
them in the description.

Two workflows:
- `1-long-form/projects/<game>/<n>/` — full videos from local files (`raw/` → `output/`)
- `2-shorts/jobs/<game>/<n>/` — 9:16 Shorts/Reels from local files or YT links (`source/` → `output/`)

**Folder naming (user rule):** one numbered folder per video, grouped by game: `gta 6/1`, `gta 6/2`, `gta 6/3`…
Use the next number in the SERIES, not just the next free folder: Parts 1–5 of GTA 6 are uploaded (folders 1–3
deleted; `gta 6/4`, `gta 6/5` keep only the Hindi final); Part 6 is `gta 6/6`, so the next new one is `gta 6/7`. Never descriptive names like "gta 6 daily life". Commands take the relative path,
e.g. `./vp prep "gta 6/2"`. Exports are named `<game>_<n>…` (e.g. `gta-6_2_hi.mp4`). The user drops recordings in
`1-long-form/projects/<game>/`; hard-link them into the video's `raw/` (no copy, original untouched). Each video
needs its own folder, because everything in one `raw/` gets joined into a single video.

Everything runs through `./vp <command> <project>` (`./vp -h`). Defaults live in `shared/config.yaml`.
**Developer guide:** `docs/guide/` (overview, every pipeline function, the Studio app, data formats, debugging). Update it when
the code changes (function line numbers, new files, new rules).
**Every function/method has a short one-line doc** (Python docstring, `/** … */` in TS/TSX): what it does, in plain
words. Add one to every new function.

## Rules
- Never modify or delete anything in `raw/` or `source/`.
- Never render a final until the user has approved the cut list / clip list / voiceover script.
- Intermediate files go in `work/`. Each step saves its output there, so re-run only the step that changed.
- Only download YouTube videos the user owns or has rights to.
- Don't clone real people's voices. Keep narration original (YouTube "inauthentic content" policy).
- PS5 HDR is detected automatically. Long-form: **HDR is kept and stream-copied** (`long.hdr: keep`, 2026-11-27) so YouTube
  serves HDR (and makes its own SDR version). The proxy, sheets and thumbnails are tone-mapped to SDR. A censor/blur forces
  a re-encode (then SDR at 100M). Shorts are re-encoded to SDR. Always use the ffmpeg-full binary from config.
- **PS5 VP9 range flag (found 2026-11-28):** PS5 VP9 frames say color_range=1 (full) but the pixels are limited (black ~64).
  YouTube trusts the bitstream flag and washes the video out (grey blacks, weak colours); VLC hides it. `finish` rewrites the
  flag losslessly (`-bsf:v vp9_metadata=color_range=tv`, config `long.fix_vp9_range`). Decoded pixels stay identical.
  **Verified on YouTube 2026-11-29: HDR levels match the original exactly (black 68, avg 335, peak 670) and HDR still
  appears (it can take ~1 day longer).** Parts 5–8 were first uploaded without it; *_COLORFIX / fixed files exist for re-upload.

## Long-form flow
1. User drops files in `1-long-form/projects/<name>/raw/` (multiple files are joined in name order).
2. `./vp prep <name>` → HDR check, 720p SDR proxy, Whisper transcript (in-game dialogue),
   analysis (`work/timeline.md`: motion/loudness bars, DEAD stretches, SPIKEs, scene cuts) and
   overview contact sheets in `work/sheets/`.
3. Claude reads `timeline.md`, `transcript.txt` and views the sheet images. Use
   `./vp sheets <name> --start 12:00 --end 13:00 --every 2 --name zoom` to inspect a section closely.
4. Claude writes `work/cutlist.md` (readable, for the user) and `work/cutlist.json`:
   `{"keep": [{"start": "0:00", "end": "3:12", "label": "mission start", "chapter": "Mission 1: Heist"}]}`.
   Times are on the joined source timeline.
   **USER RULE (2026-11-25): never cut gameplay.** Keep driving, sitting in the car, walking, repetitive work, quiet
   moments: every small in-game detail. The ONLY cuts allowed: the player in settings / map / pause / phone-menu screens
   for a continuous stretch LONGER than 30 seconds (and black/loading screens over 30s). Any menu stretch under 30s stays.
   (Old rule, no longer used: cut idle walking, repeats, respawn waits.)
   **Keep all in-game audio, including radio songs and music** (user rule: it's part of the game). Never cut or mute a
   stretch just because a licensed song plays. Revealing outfits (e.g. Mandy's micro bikini) get the same blur treatment
   as nudity when the camera lingers on the body; normal swimwear in conversation shots stays.
   **Nudity (user rule 2026-11-30): the user tells me when a part has nudity. Don't run the scan by default.** When they do:
   run `./vp nudity <name>` (NudeNet, 2 fps) → `work/nudity.json` + `work/sheets/nudity_*.jpg`.
   Review every flagged scene by eye. Policy (user-approved): **blur** if the scene matters to the story,
   **cut** if it doesn't, black-out card (`"mode": "black"`, no box) when blur would cover most of the frame.
   Add to cutlist.json: `"censor": [{"start","end","mode": "blur|pixelate|black","box": [x,y,w,h] 0..1,"mute": false}]`.
   List every censor/cut in cutlist.md so the user can see it.
   **Blur a whole person that moves** (e.g. Mandy in a bikini through a scene): a tracked censor
   `{"start","end","mode":"blur","track":{"target":[[time,x,y],…],"keep":[[time,x,y],…]}}`. x,y (0..1) = a point on
   the person in that frame. Give 6–12 examples of the person to blur AND of the people to keep (Jason), covering every
   camera angle and lighting in the range (low angle, close-up, wide). YOLO tracks people, colour-histogram similarity to
   the examples decides per moment (±1s) who gets blurred, and a feathered mask is applied in the 4K render
   (`shared/scripts/track.py`, mask cached in `work/masks/`). ALWAYS preview before rendering:
   `track.preview(p, censor, out.jpg, [times])`. Add examples where it misses or blurs the wrong person, and use a
   fixed-box censor on top for close-ups the detector only partly covers. Don't use NudeNet gender cues to pick the
   person: they misread Jason in a tank top as female.
5. **User reviews the cut list.** Optional `./vp cut <name> --preview` (fast 720p) to watch it first.
6. `./vp cut <name>` → `work/assembled.mov` (4K60 SDR) + `work/cutmap.json` + `output/chapters.txt`.
   `./vp map <name> 12:34` converts a source time to an assembled time.
7. Voiceover (optional): Claude writes `work/voiceover.json` (times on the **assembled** timeline,
   format in `shared/scripts/voice.py`), **user approves the script**, then `./vp voiceover <name>`.
   **Narration goes in dialogue-free gaps by default** (`./vp gaps <name>`). User rule 2026-11-27: when an explanation helps
   viewers follow the story (e.g. long talky scenes with no gap), a line may go ON TOP of game dialogue: add
   `"over_dialogue": true` to that line (the game dips under it). **From Part 8 on (user rule 2026-11-27, natural Gemini
   voice): add more engaging explanations, over dialogue too** when it helps viewers follow the story or stay hooked
   (explain who/what/why as it happens). Keep key emotional lines and punchlines audible. Otherwise use the gaps
   (dialogue-free, from the transcript). **Each line must match what is ON SCREEN at that moment or just happened, never
   what comes later** (user rule 2026-11-26. STYLE (user rule 2026-11-27): speak from the player's view with "hum/hame",
   explain what is happening + the next objective + concrete who/why story facts, e.g. "Shark se bach gaye, ab hame boat ke
   paas pahunchna hai"; no filler opinions. **LIVE GAMER REACTIONS (user rule 2026-12-01):** when something happens
   (a thief walks up, a gun comes out, a crash, a surprise), react IN THE MOMENT like a normal gamer, e.g. "Arre, ye banda hame
   lootna chahta hai!", not only an after-the-fact summary. React once it is visible on screen (strict sync rule still applies).
   **HUMAN GAMER COMMENTARY (user rule 2026-12-01, for every future video):** sound like a real person PLAYING, not a narrator:
   in-the-moment reactions ("Arre! Ye kya tha?", "Ohh, gun nikaal li!", "Bach gaye yaar!"), feelings and opinions (surprise,
   excitement, frustration, laughing at funny scenes), player talk ("chalo", "dekhte hain", "jaldi karo"), mixed with short
   who/why story explanations. Still: only what is on screen or just happened, no spoilers, no cheap slang. Polished, no cheap slang; ~1 line per 75-90s.
   **Line 1 of every video = a welcome line** (user rule 2026-11-27): "GTA 6 ke Part <n> mein aapka swagat hai" + what we are
   doing RIGHT NOW at the start (place, who is there, current situation). **No spoilers**: never preview later scenes.
   **Every line gets a `"mood"`** matching its scene (user rule 2026-11-27): warm, funny, excited, action, tense, serious,
   emotional, mystery, scary, calm, curious, victory, sarcastic (config `voice.moods`: tone description + pace for Parler).)
   (Timing rule: e.g. no "Brian looks angry" before Brian appears).
   **STRICT SYNC CHECK (user rule 2026-12-01, after 4 wrong lines in Part 10):** for EVERY line, sheet frames every ~1.5s from
   10s before the line to the line's end (`./vp sheets <p> --start .. --end .. --every 1.5`) and look at what the player actually
   does. (1) Write only what is on screen or has ALREADY happened: past-tense actions ("gir gaya", "package mil gaya") only after
   the frame shows it. (2) Never write from the objective, minimap or dialogue alone: the player may leave the route (Part 10:
   Jason left his route to chase something in the swamp). (3) A line reacting to a call/scene goes within ~5s after it ends
   (use over_dialogue if needed). If no slot is that close, rewrite or drop it; never park it in a later gap.
   **IMMEDIATE COMMENTARY (user rule 2026-12-02):** commentary on a call/scene/action comes AS SOON AS it happens or ends,
   never "after some time" (Part 11: the Brian-call line came 23s later). Every line that reacts to something gets
   `"event_end"` (when that call/scene/action ends); `./vp voiceover` flags **LATE** if the line starts > 3s after it
   (config `voice.max_event_delay`). Fix every LATE (move it right after the event, use over_dialogue) before showing the script. Check frames at every line's time. `./vp voiceover` also enforces it: clashing lines are moved to the next
   clear gap. Check `work/vo/report.txt` for MOVED / OVERFLOWS / RUNS PAST notes and rewrite those lines.
   **Two languages:** `work/voiceover.json` (English, channel voice) and `work/voiceover_hi.json` (Hindi: `tts` in
   Devanagari, `caption` in Roman Hinglish, `hindi` profile), built with `./vp voiceover <name> --lang en|hi`
   → `work/vo/` / `work/vo_hi/`. Story narration on English-dialogue games: Hindi is the priority version.
   **USER RULE (2026-11-27, strict): never use the paid Gemini voice before the user's FINAL review.** Drafts and all
   checks (timing, Whisper pronunciation, on-screen fit) use `./vp voiceover <name> --lang hi` = free Parler voice. Only after
   the user approves the final script: `./vp voiceover <name> --lang hi --final` (Gemini), then finish.
8. Graphics (optional, **NOT for long-form finals**: any card/overlay forces a full re-encode and loses the stream-copied PS5
   quality, found 2026-11-30. Long-form opening = recap + goal in line 1 only): `work/cards.json`
   `[{"kind": "chapter|title|subscribe", "text": "...", "sub": "...", "at": 75.0, "seconds": 3}]`
   → `./vp cards <name>` (Remotion renders transparent overlays).
9. **User rule: only the Hindi video is rendered.** `./vp finish <name> --lang hi` → the 4K video. `./vp finish <name> --lang en`
   → ONLY `output/<name>_audio_en.m4a` (English audio track) + srt, no video. Render an English video
   (`--lang en --video`) only when the user explicitly asks for it.
   Old/general form: `./vp finish <name> [--lang en|hi] [--music shared/brand/music/x.mp3]` → `output/<name>_final_<lang>.mp4`
   + `<name>_<lang>.srt` + `<name>_audio_<lang>.m4a` (full mix, for YouTube multi-language audio tracks).
   Game audio ducked under narration, -14 LUFS. Then `./vp thumbs <name>`.
10. Claude writes `output/metadata.md`: 5 titles, description with chapters, tags.
    **Every copyable item goes in its own ``` code block** (each title, Hinglish description, English title, English
    description, tags), so each one can be copied on its own (the Studio's upload screen will add copy buttons per block).
    **Title format (user rule 2026-11-30):** `GTA 6 Part <n> | <Mission Name> Mission | <hook> | Hindi`. Take the exact name
    from the in-game title card (bottom-right at mission start; read it from frames, never guess). No hashtags in long
    titles (3 go in the description). A part with no mission: descriptive title, discuss with the user.
11. Custom thumbnails: `./vp thumbnail <name> --image <img> --label PART --mission <n> --title "..." --tag "MISSION 1 · HINDI"`
    **Series rule:** the big number is always the series PART = the video's folder number (`gta 6/3` → PART 3), so
    viewers see the watch order. What the video is (MISSION n, DAY IN THE LIFE…) goes in the small `--tag`.
    Titles start with `GTA 6 Part <n> |`. Every upload goes in the series playlist in order.
    Old form: `./vp thumbnail <name> --image <img> --mission N --title "..." [--side left|right] [--focus 0..1]`
    → `output/thumbnail_<name>.jpg` (Remotion `Thumbnail` template: GTA 6 badge, MISSION N, title, HINDI STORY tag;
    letterbox bars auto-cropped). Background: the user's own PS5 screenshots in `shared/brand/thumbs/`, or
    subtitle-free close-ups pulled at full 4K from the raw recording (pick moments with no dialogue). Never Rockstar
    art without asking first. Render 3–4 options with different backgrounds/sides.
12. **After the user says it's uploaded to YouTube:** `./vp cleanup <name>` (dry run: lists what goes + space freed),
    show the user, then `./vp cleanup <name> --confirm`. Keeps ONLY the final Hindi video, renamed `<game>_<n>.mp4`
    in `output/`. raw/, work/, every other output, and the original recording in the game folder (same file as
    raw/) go to the Trash. Never run --confirm before the user confirms the upload. Shorts made from that recording
    must be rendered before cleanup.
    **USER RULE (2026-11-25): the final Hindi video is NEVER deleted, for every part, even after upload.** Cleanup keeps
    `output/<game>_<n>.mp4` permanently. Don't trash it as part of any "clean everything" pass unless the user names that
    exact file.

## Shorts flow
1. Local file in `2-shorts/jobs/<name>/source/`, or `./vp download "<url>" <name>`.
2. `./vp prep <name>` (same as long-form).
3. Claude picks highlights. Start from the `timeline.md` candidates (motion, loudness spikes, cuts),
   confirm by viewing frames, and give each a hook. Write `work/clips.md` (scored list with reasons)
   and `work/clips.json` (format in `shared/scripts/shorts.py`). 15–60s each.
   Layouts: `center` (default, FPS/action at crosshair), `blur` (cutscenes, wide shots, full frame kept),
   `follow` (crop drifts toward motion). `offset` -1..1 shifts a center crop left/right.
   Story recap Shorts: add `voiceover` lines (times relative to clip start) and `"captions": "voiceover"`.
   **Shorts style that works (channel data 2026-11):** feature/secret topics, English narration in the channel voice over the
   KEPT game audio (`"audio":"custom","remove_voice":false,"captions":"voiceover"`), 1 per day, 7 PM IST, spaced out.
   Don't start ANY line with "Lucia" in Shorts (the channel voice's soft L gets lost under game audio: heard as "Usha"); use "She" or put the name mid-sentence.
4. **User approves clips.**
5. `./vp shorts <name> [--ids 1,3] [--voice original|custom] [--voice-profile NAME]`
   → `output/short_XX_<slug>.mp4` (1080x1920, up to 60fps) + `metadata.json`.
   - `--voice original`: keep the video's own voice, captions from the transcript (ignores voiceover lines).
     If a clip also has a voiceover, the file gets an `_original-voice` suffix so both versions can sit side by side.
   - `--voice custom`: strip the original speaker and narrate the clip's `voiceover` lines (fails if a clip has none).
   - No flag: per clip. A clip with `voiceover` lines → custom, otherwise original (or set `"audio"` in the clip).
6. YouTube upload details live in `clips.json`: `title`, `description` (body only), `credit`, `hashtags`
   (3: #GTA6 #Shorts + one topic), and `upload` {tags, game_title, schedule{publish_at, us_eastern, order},
   thumbnail_frame, pinned_comment, playlist}. Channel defaults (category, audience, license, follow line…) are
   under `upload:` in config. `./vp metadata <name>` rebuilds `output/metadata.json` without re-rendering
   (it also runs automatically after `./vp shorts`) plus `output/upload.md` (copy-paste sheet; shared settings once
   at the top). Keep descriptions minimal: no credit line unless `upload.include_credit: true`. User's timezone is IST.
7. **After the user says the Shorts are posted:** move the job's `source/` and `work/` to the Trash (cleanup._trash), keep
   `output/` (Shorts + metadata.json + upload.md). Source files are often hard links to long-form files, and removing the
   link never touches the kept long-form copy.

## Pipeline Studio (the app, phase 1 built 2026-12-02)
`./vp studio` -> http://127.0.0.1:8766 (FastAPI `app/server/` + React/Vite `app/web/`, spec `docs/pipeline-app-spec.md`).
Commentary editor: lines on the video timeline, edit lines (saved to voiceover_hi.json / voiceover.json; any save clears the
script approval), LATE/MOVED/OVERFLOWS + instant checks inline, frame strip per line, play any line at its moment, own voice
per line + free takes, live job queue. **Server-side gate:** Gemini (`final_hi`) only with a valid script approval (hash of the
exact file); final render needs cut list + script approved and the Gemini voice built. Approvals live in `app/app.db` and are
mirrored to work/approvals.json. After building the web app: `cd app/web && npm run build`.

Own voice: per line (`work/myvoice/line_NN.*`) or **free takes anywhere** (`work/myvoice/takes.json`, may overlap game
dialogue: the user's voice has priority, the game dips under it, duck_ratio 4), AI-voice on/off for unrecorded lines
(`myvoice/settings.json`). Approvals are mirrored to `work/approvals.json`: **read it before rendering**.
**Phase 2 built 2026-12-04:** Dashboard, New part (pick a recording from `~/temp gta 6`, next series number enforced,
hard-link + prep, nudity optional), Cut list (keeps as thumbnails, stretches > 30 s cut/restore, shorter ones or any range via "Cut anyway"/"Cut a range" (user override with confirm, threshold `studio.min_cut`) → `cutlist.json` `cuts`,
approve, assemble), Render (readiness, export check table, record guide), Thumbnails (4K still grab, PART locked to the
folder), Upload (metadata.md with a Copy button per block, title checks, checklist, **"I've uploaded it" = the upload
confirmation**, a store flag), Cleanup (locked until uploaded, dry run + typed part name). Claude still writes the cut list,
script and metadata.md in chat; the Studio shows them. Phase 3 (Shorts board) still happens in chat/terminal.

## Tools
- ffmpeg-full (`/opt/homebrew/opt/ffmpeg-full/bin`), yt-dlp, Python 3.12 venv in `.venv` (uv),
  mlx-whisper large-v3-turbo, Kokoro (Hindi voices hm_omega/hm_psi/hf_alpha/hf_beta),
  Indic Parler-TTS (optional engine), Remotion 4 in `shared/remotion` (templates `ShortOverlay`, `LongCard`).
- Preview/tweak templates: `cd shared/remotion && npm run studio`.
- User's own voice: `./vp enhance-voice <recording>` → `<name>_enhanced.wav` (noise removal, studio EQ, slightly deeper
  pitch 0.95, levelled; preset `voice.my_voice` in config). Never modifies the original recording.
- Compare voices: `./vp voice-test "यह मिशन सबसे मुश्किल था"` → `shared/brand/voice_samples/`.
