"""vp — video pipeline CLI.  Run via ./vp <command> ...  (see CLAUDE.md for the workflow)."""
import argparse
import json
import sys
import time

sys.path.insert(0, __import__("os").path.dirname(__file__))

from common import Project, cfg, fmt_time, log, parse_time, probe  # noqa: E402


def cmd_prep(a):
    """./vp prep: ingest + transcribe + analyze + overview sheets."""
    from analyze import analyze
    from ingest import ingest
    from sheets import sheets
    from transcribe import transcribe
    t0 = time.time()
    ingest(a.project, force=a.force)
    transcribe(a.project, a.lang)
    analyze(a.project)
    sheets(a.project, name="overview")
    log(f"prep done in {time.time() - t0:.0f}s — read work/timeline.md, work/transcript.txt, work/sheets/")


def cmd_voiceover(a):
    """./vp voiceover: build narration from the script (free draft voice unless --final, own recordings used where present)."""
    import json as _json
    from render import dialogue_intervals, vo_paths
    from voice import build_narration
    p = Project(a.project)
    script, vo_dir = vo_paths(p, a.lang)
    if not script.exists():
        raise SystemExit(f"write work/{script.name} first (times on the assembled timeline)")
    data = _json.loads(script.read_text())
    if a.lang == "hi" and "voice" not in data:  # Hindi defaults to the hindi profile
        data["voice"] = "hindi"
    # USER RULE (2026-11-27): Gemini (paid) only AFTER the user's final review of the script. Drafts use the free voice.
    from voice import profile as _profile
    if (_profile(data.get("voice", "")) or {}).get("engine") == "gemini" and not a.final:
        data["voice"] = cfg()["voice"].get("gemini", {}).get("fallback", "hindi_parler")
        log("DRAFT voice (free Parler): Gemini is used only with --final, after the user approves the script")
    rec = p.path("myvoice")                     # the user's own recordings: myvoice/line_01.m4a ...
    if rec.is_dir():
        mine = 0
        for n, line in enumerate(data["lines"], 1):
            f = next((x for x in sorted(rec.glob(f"line_{n:02d}.*")) if x.suffix.lower() != ".md"), None)
            if f:
                line["audio"] = f"myvoice/{f.name}"
                mine += 1
        log(f"using YOUR voice for {mine}/{len(data['lines'])} lines (myvoice/)")
        st = _json.loads((rec / "settings.json").read_text()) if (rec / "settings.json").exists() else {}
        if st.get("ai_lines") is False:          # user chose: only my voice, no AI for unrecorded lines
            data["lines"] = [ln for ln in data["lines"] if ln.get("audio")]
            log("AI voice off: only your recorded lines are used")
    if data != _json.loads(script.read_text()):
        script = p.path(f"_{script.name}")
        script.write_text(_json.dumps(data, ensure_ascii=False))
    total = probe(__import__("render").assembled(p))["duration"]
    avoid = dialogue_intervals(p)
    log(f"[{a.lang or 'en'}] keeping narration clear of {len(avoid)} in-game dialogue stretches")
    build_narration(script, total, vo_dir, avoid=avoid)
    if a.lang == "hi":   # which voice built this narration (Studio + final-render gate read it)
        eng = (_profile(data.get("voice", "")) or {}).get("engine")
        (vo_dir / "engine.txt").write_text("gemini" if eng == "gemini" else "draft")
    if a.lang in (None, "hi"):                    # free takes are recorded against the Hindi (main) video
        from voice import mix_takes
        mix_takes(vo_dir, p.work, total)


def cmd_gaps(a):
    """./vp gaps: print dialogue-free windows where narration can go."""
    from render import gaps
    p = Project(a.project)
    tl = "source" if a.source else "assembled"
    g = gaps(p, a.min, tl)
    print(f"# dialogue-free windows >= {a.min}s on the {tl} timeline ({len(g)})")
    for s, e in g:
        print(f"{fmt_time(s)} – {fmt_time(e)}  ({e - s:.1f}s)")


def cmd_cards(a):
    """./vp cards: render cards.json as Remotion overlays -> overlays.json."""
    from overlay import long_card
    p = Project(a.project)
    info = probe(__import__("render").assembled(p))
    cards = p.load("cards.json")
    od = p.path("cards")
    od.mkdir(exist_ok=True)
    overlays = []
    for n, c in enumerate(cards, 1):
        out = od / f"card_{n:02d}_{c['kind']}.mov"
        long_card(out, c["kind"], c["text"], c.get("sub"), c.get("seconds", 3.0),
                  fps=round(info["fps"]), width=info["width"], height=info["height"])
        overlays.append({"file": str(out), "start": parse_time(c["at"])})
    p.save("overlays.json", overlays)


def cmd_map(a):
    """./vp map: convert a source time to the assembled time."""
    from render import map_time
    p = Project(a.project)
    t = map_time(p.load("cutmap.json"), parse_time(a.time))
    print("cut out" if t is None else fmt_time(t))


def cmd_status(a):
    """./vp status: show which pipeline files exist for a project."""
    p = Project(a.project)
    print(f"{p.kind} project: {p.dir}")
    print("sources:", [s.name for s in p.sources()])
    for f in ["media.json", "proxy.mp4", "transcript.json", "analysis.json", "timeline.md",
              "cutlist.json", "assembled.mkv", "assembled.mov", "voiceover.json", "vo/narration.wav", "cards.json",
              "overlays.json", "clips.json"]:
        print(f"  [{'x' if p.has(f) else ' '}] work/{f}")
    print("output:", sorted(x.name for x in p.out.iterdir()))


def main():
    """Define every ./vp command and run the one asked for."""
    ap = argparse.ArgumentParser(prog="vp")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_, *args):
        """Register one sub-command with its arguments and handler."""
        s = sub.add_parser(name, help=help_)
        for spec in args:
            s.add_argument(*spec[0], **spec[1])
        s.set_defaults(fn=fn)
        return s

    P = (["project"], {})
    add("download", lambda a: __import__("ingest").download(a.url, a.project), "YT link -> shorts job source/",
        (["url"], {}), P)
    add("ingest", lambda a: __import__("ingest").ingest(a.project, a.force), "probe + HDR->SDR proxy",
        P, (["--force"], {"action": "store_true"}))
    add("transcribe", lambda a: __import__("transcribe").transcribe(a.project, a.lang), "whisper",
        P, (["--lang"], {"default": None}))
    add("analyze", lambda a: __import__("analyze").analyze(a.project), "motion/loudness/dead time/highlights", P)
    add("prep", cmd_prep, "ingest + transcribe + analyze + overview sheets",
        P, (["--lang"], {"default": None}), (["--force"], {"action": "store_true"}))
    add("sheets", lambda a: __import__("sheets").sheets(
        a.project, a.every, parse_time(a.start), parse_time(a.end) if a.end else None,
        [parse_time(x) for x in a.at.split(",")] if a.at else None, a.name, a.source),
        "contact sheets of frames", P, (["--every"], {"type": float}), (["--start"], {"default": "0"}),
        (["--end"], {}), (["--at"], {}), (["--name"], {"default": "sheet"}),
        (["--source"], {"default": "proxy.mp4"}))
    add("cut", lambda a: __import__("render").cut_long(a.project, a.preview), "cutlist.json -> assembled.mov",
        P, (["--preview"], {"action": "store_true"}))
    add("map", cmd_map, "source time -> assembled time", P, (["time"], {}))
    add("voiceover", cmd_voiceover, "voiceover[_hi].json -> vo[_hi]/narration.wav", P,
        (["--lang"], {"choices": ["en", "hi"], "default": None,
                      "help": "en = work/voiceover.json, hi = work/voiceover_hi.json (Hindi voice)"}),
        (["--final"], {"action": "store_true",
                       "help": "use the paid Gemini voice (ONLY after the user's final approval of the script)"}))
    add("cards", cmd_cards, "cards.json -> Remotion overlays", P)
    add("finish", lambda a: __import__("render").finish_long(a.project, a.music, a.lang, a.video), "final long-form export",
        P, (["--music"], {}), (["--lang"], {"choices": ["en", "hi"], "default": None,
                                             "help": "which narration to use -> <name>_final_<lang>.mp4"}),
        (["--video"], {"action": "store_true", "help": "also render the full video for a non-Hindi language (only if asked)"}))
    add("thumbs", lambda a: __import__("render").thumbnails(a.project), "thumbnail candidates", P)
    add("shorts", lambda a: __import__("shorts").make(
        a.project, [int(x) for x in a.ids.split(",")] if a.ids else None, a.music,
        voice_mode=a.voice, voice_profile=a.voice_profile),
        "clips.json -> finished shorts", P, (["--ids"], {}), (["--music"], {}),
        (["--voice"], {"choices": ["original", "custom"],
                       "help": "original = keep the video's own voice + transcript captions; "
                               "custom = strip it and narrate in our channel voice (default: per clip in clips.json)"}),
        (["--voice-profile"], {"help": "voice profile from config for custom narration "
                                       "(channel, storyteller, energetic, deep_hype, hindi)"}))
    add("nudity", lambda a: __import__("censor").scan(a.project), "scan for nudity -> work/nudity.json + sheets", P)
    add("gaps", cmd_gaps, "dialogue-free windows where narration can go", P,
        (["--min"], {"type": float, "default": 4.0}), (["--source"], {"action": "store_true"}))
    add("metadata", lambda a: __import__("shorts").build_metadata(a.project),
        "rebuild output/metadata.json (YouTube upload details) without re-rendering", P)
    add("thumbnail", lambda a: __import__("overlay").thumbnail(
        a.image, Project(a.project).out / f"thumbnail_{a.name}.jpg", a.mission, a.title, a.tag, a.game,
        a.side, a.focus, label=a.label), "custom thumbnail from an image", P,
        (["--label"], {"default": "MISSION", "help": "word above the number: MISSION, DAY, PART…"}),
        (["--image"], {"required": True, "help": "background image (game art / PS5 screenshot)"}),
        (["--mission"], {"required": True}), (["--title"], {"required": True}),
        (["--tag"], {"default": "HINDI STORY"}), (["--game"], {"default": "GTA 6"}),
        (["--side"], {"choices": ["left", "right"], "default": "left", "help": "which side the text sits on"}),
        (["--focus"], {"type": float, "default": 0.6, "help": "0..1 horizontal focus of the image"}),
        (["--name"], {"default": "1"}))
    add("cleanup", lambda a: __import__("cleanup").cleanup(a.project, a.confirm),
        "AFTER UPLOAD: keep only the final Hindi video, move the rest to Trash (dry run unless --confirm)", P,
        (["--confirm"], {"action": "store_true", "help": "actually move files to the Trash"}))
    add("voice-test", lambda a: __import__("voice").voice_test(a.text), "compare Hindi AI voices",
        (["text"], {}))
    add("studio", lambda a: (__import__("sys").path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "app")),
                           __import__("server.main", fromlist=["serve"]).serve(a.port, not a.no_open)),
        "open Pipeline Studio, the full app (http://127.0.0.1:8766)",
        (["--port"], {"type": int, "default": 8766}), (["--no-open"], {"action": "store_true"}))
    add("record-guide", lambda a: __import__("voice").record_guide(
        __import__("render").vo_paths(Project(a.project), a.lang)[0],
        (lambda d: (d.mkdir(exist_ok=True), d / "GUIDE.md")[1])(Project(a.project).path("myvoice"))),
        "list the commentary lines for YOU to record -> work/myvoice/GUIDE.md", P,
        (["--lang"], {"choices": ["en", "hi"], "default": "hi"}))
    add("enhance-voice", lambda a: __import__("voice").enhance_my_voice(a.file, a.out),
        "clean up YOUR recorded voice (noise removal, studio EQ, slightly deeper, levelled)",
        (["file"], {}), (["--out"], {"default": None}))
    add("status", cmd_status, "show project progress", P)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
