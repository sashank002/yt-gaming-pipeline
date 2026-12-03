---
name: make-shorts
description: Create YouTube Shorts / Reels from a local gameplay video or a YouTube link using the ./vp pipeline (prep, pick highlights, reframe 9:16, captions, original voice or custom channel-voice narration).
argument-hint: <youtube-url | path-to-video | job-name> [--count N] [--voice original|custom] [--voice-profile NAME] [--auto]
---

Make Shorts following the "Shorts flow" in CLAUDE.md.

Arguments: $ARGUMENTS

Voice options:
- `--voice original`: keep the video's own voice and audio. Captions come from the transcript. No narration script needed.
- `--voice custom`: strip the original speaker (Demucs) and narrate in our channel voice. Write `voiceover`
  lines for every clip (English unless the user asked for Hindi).
- `--voice-profile NAME`: which custom voice to use (`channel` by default; also `storyteller`, `energetic`,
  `deep_hype`, `hindi`).
- If `--voice` isn't given: use `original` for the user's own footage. For someone else's video, ask, and
  suggest `custom`.

1. Work out the job:
   - YouTube URL → check the video's owner first (`yt-dlp --skip-download --print "%(uploader)s"`). If it isn't
     the user's channel, confirm they have permission. Then pick a short job name and run `./vp download "<url>" <job>`.
   - Local file path → create `2-shorts/jobs/<job>/source/` and **copy** the file in (never move the user's original).
   - Existing job name → use it.
2. `./vp prep <job>` (run in the background if the source is over ~20 min).
3. Read `work/timeline.md` and `work/transcript.txt`, view `work/sheets/overview_*.jpg`, then zoom into the
   top candidates with `./vp sheets <job> --start <t-5> --end <t+40> --every 2 --name cand<N>`.
   With `custom` voice on third-party footage, skip shots that show the other creator's face.
4. Write `work/clips.md`: for each clip give the time range, length, score /10, hook text, why it works,
   and the layout. Default to `--count 5` clips. Also write `work/clips.json`. For `custom`, add `voiceover` lines
   timed to the visuals plus a readable `work/voiceover.md`, and dry-run the narration timing before asking.
5. Unless `--auto` was passed, show the clip list (and scripts) and **stop for the user's approval/edits**.
6. `./vp shorts <job> --voice <mode> [--voice-profile NAME]`, verify a few frames, then report the output files and metadata.
