# 5. Debugging

## 5.1 Inspect any stage

```bash
./vp status "1-long-form/projects/gta 6/12"         # which work files exist
./vp sheets "1-long-form/projects/gta 6/12" --start 3:40 --end 4:40 --every 2 --name zoom   # see a stretch
./vp gaps "1-long-form/projects/gta 6/12"           # where narration can go
./vp map "1-long-form/projects/gta 6/12" 12:34      # source → assembled time
cat "1-long-form/projects/gta 6/12/work/vo_hi/report.txt"   # where each line was placed, and why
```

Useful one-liners (ffmpeg-full is at `/opt/homebrew/opt/ffmpeg-full/bin`):

```bash
ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate,pix_fmt,color_range,color_transfer -of compact FILE
ffmpeg -t 0.05 -i FILE -map 0:v:0 -c copy -bsf:v trace_headers -f null - 2>&1 | grep color_range   # VP9 range bit (0 = limited)
ffmpeg -i FILE -vn -af ebur128=peak=true -f null - 2>&1 | tail -12                                  # loudness
```

Every command logs to stderr; failures from `common.run` print the last 4000 chars of the tool's stderr.

## 5.2 Common problems

| Symptom | Cause | Fix |
|---|---|---|
| `./vp prep "gta 6/9"` ran on the long-form folder instead of the Shorts job | `Project()` searches long-form first for a bare name | Pass the full path: `./vp prep "2-shorts/jobs/gta 6/9"` |
| Shorts prep rewrote the long video's transcript | Shorts `work/` files were hard links to the long-form ones and prep re-ran Whisper in place | Copy rather than hard-link `work/` files for Shorts, or don't re-run prep there |
| Video looks washed out on YouTube (grey blacks) | PS5 VP9 full-range flag | Must be the `finish` stream-copy path with `long.fix_vp9_range: true`; check the export report row "Range flag inside stream" |
| Final render re-encoded (slow, quality loss) | overlays (`overlays.json` / cards) or censors exist | Remove `work/overlays.json` / `cards.json` for long-form; censors are a deliberate re-encode |
| A line plays in the wrong place | `MOVED` (pushed past dialogue) or `pushed` (previous line long) in report.txt | Shorten the line, set `over_dialogue`, or move `at`; check `LATE` with `event_end` |
| Gemini line sounds clipped or doubled, or Whisper hears it oddly | TTS variance | Rename that line's `vo_hi/cache/<hash>.wav` (the key is SHA-1 of engine/voice/profile/mood/max_pause/text, see `synth`) and re-run `--final`: only that line is regenerated |
| `"Lucia"` heard as "Usha" in Shorts | the channel voice's soft L under game audio | Don't start a line with the name |
| Gemini stops mid-build, the rest in the Parler voice | daily cap (`voice.gemini.daily_limit`) or balance → `GeminiUnavailable` fallback | Check `shared/brand/.gemini_usage.json`; delete the fallback lines' cache files and re-run later |
| Gemini 429 waits in the log | per-minute rate limit | Automatic retry; `pace_seconds` spaces calls |
| Studio: "Gemini voice is locked" | no approval, or the script changed after approval (hash mismatch) | Approve again in the Studio |
| Studio shows estimates instead of exact timing | `report.txt` older than the script (`stale`) | Run "Build free draft" |
| Studio port 8766 busy | an old `./vp studio` still running | `lsof -nP -iTCP:8766 -sTCP:LISTEN`, kill that PID |
| Studio job "failed" right after a restart | `store.init()` marks jobs that were running when the server stopped as failed | Re-run the job |
| Config change not picked up | `cfg()` caches the config per process | Restart `./vp studio` |
| `Permission denied`/missing model on Whisper/Kokoro | the HF cache is missing models (the Studio runs with `HF_HUB_OFFLINE=1`) | Run the same `./vp` command once from a terminal (online) to download |
| Cleanup frees little space | other hard links to the recording still exist (e.g. a Shorts job's `source/`) | Clean the Shorts job too; space is freed when the last link goes and the Trash is emptied |

## 5.3 Test recipes

**Test the Studio without touching a real part.** Make a throw-away project of hard links:
```bash
cd "1-long-form/projects" && mkdir -p zz-test/1/{work,raw,output}
for f in assembled.mkv transcript.json cutmap.json media.json proxy.mp4; do ln "gta 6/11/work/$f" zz-test/1/work/; done
cp "gta 6/11/work/voiceover"*.json zz-test/1/work/
```
Run jobs on `zz-test/1` (e.g. `draft_en`, free), then move the folder to the Trash and delete its DB rows
(`DELETE FROM approvals/jobs/events WHERE project LIKE 'zz-test%'`).

**Check the approval gate from the shell:**
```bash
curl -s -X POST localhost:8766/api/jobs -H 'Content-Type: application/json' -d '{"name":"gta 6/12","action":"final_hi"}'
# → 403 {"error":"The Gemini voice is locked until you approve the script.","locked":true}
```

**Check the LATE detection** without TTS cost: add `event_end` to a line in a scratch copy of `voiceover.json`
(English, free) and call `voice.build_narration(script, total, scratch_dir)`; the report shows `LATE +Xs`.

**Verify a final is bit-identical to the recording:** frame-hash both with
`ffmpeg -i FILE -map 0:v -f framemd5 -` over the same range (stream copy → identical hashes; the range-flag bitstream
filter changes headers only, not the decoded pixels).

## 5.4 Where to change things

| To change… | Edit |
|---|---|
| a threshold, bitrate, voice, mood, loudness | `shared/config.yaml` |
| what counts as a commentary warning | `app/server/projects.py check_lines`, `voice.py build_narration` |
| what the app may run / the gate rules | `app/server/jobs.py ACTIONS`, `guard` |
| the narration placement rules | `voice.py find_slot`, `build_narration` |
| the final mix (ducking, loudness) | `render.py finish` |
| caption look in Shorts | `config captions` + `shared/remotion/src/ShortOverlay.tsx` |
| thumbnail design | `shared/remotion/src/Thumbnail.tsx` |
| UI screens | `app/web/src/components/*` then `npm run build` |
