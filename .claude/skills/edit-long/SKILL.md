---
name: edit-long
description: Edit a full-length gameplay video from local files with the ./vp pipeline — cut dead time, assemble 4K60, optional Hindi AI story voiceover, chapter cards, final export with chapters and metadata.
argument-hint: <project-name> [--voiceover] [--game "<game, mission>"]
---

Edit a long-form video following the "Long-form flow" in CLAUDE.md.

Arguments: $ARGUMENTS

1. Project = `1-long-form/projects/<name>/`. If `raw/` is empty, tell the user where to put the files and stop.
2. `./vp prep <name>` (in the background for long recordings; tell the user roughly how long it will take).
3. Review `work/timeline.md`, `work/transcript.txt` and the overview sheets. Zoom into unclear sections with
   `./vp sheets`.
4. Write `work/cutlist.md` (KEEP/CUT lines with reasons, the estimated final length, and chapters) plus
   `work/cutlist.json`. **Stop for the user's review.**
5. After approval: `./vp cut <name>`.
6. If a voiceover is wanted: work out the story from the game/mission name, the transcript and the frames, write
   `work/voiceover.md` (readable) + `work/voiceover.json` (Devanagari `tts`, Roman Hinglish `caption`,
   times on the assembled timeline via `./vp map`). **Stop for script approval.** Then run `./vp voiceover <name>`
   and fix any overflowing lines.
7. Optional `work/cards.json` → `./vp cards <name>`.
8. `./vp finish <name>`, `./vp thumbs <name>`, and write `output/metadata.md` (titles, description with
   chapters, tags).
