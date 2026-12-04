"""Whisper (mlx, Apple GPU) transcription with word timestamps. Hindi/English auto-detect."""
import re
import unicodedata

from common import Project, cfg, fmt_time, log

HALLUCINATIONS = re.compile(
    r"(thank(s| you) for watching|subscribe|like and share|please like|"
    r"amara\.org|subtitles by|♪+$|^\W*$)", re.I)


def romanize(text):
    """Rough Devanagari -> Roman (reference only; final captions are written by hand/Claude)."""
    if not re.search(r"[ऀ-ॿ]", text):
        return text
    from indic_transliteration import sanscript
    iast = sanscript.transliterate(text, sanscript.DEVANAGARI, sanscript.IAST)
    plain = "".join(c for c in unicodedata.normalize("NFD", iast) if not unicodedata.combining(c))
    words = []
    for w in plain.split():
        if len(w) > 3 and w.endswith("a") and w[-2] not in "aeiou":
            w = w[:-1]  # drop inherent schwa: "sina" -> "sin"
        words.append(w)
    return " ".join(words).lower()


def srt_time(t):
    """Seconds -> SRT subtitle time 'hh:mm:ss,mmm'."""
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def transcribe_file(wav, language=None):
    """Run Whisper on a wav and return its raw result (segments with word timings)."""
    import mlx_whisper
    w = cfg()["whisper"]
    kwargs = dict(path_or_hf_repo=w["model"], word_timestamps=True,
                  language=language or w.get("language"),
                  initial_prompt=w.get("initial_prompt"),
                  condition_on_previous_text=False,  # stops one hallucination from snowballing into the next segments
                  no_speech_threshold=0.6, compression_ratio_threshold=2.2)
    try:
        return mlx_whisper.transcribe(str(wav), hallucination_silence_threshold=2.0, **kwargs)
    except TypeError:
        return mlx_whisper.transcribe(str(wav), **kwargs)


def clean_segments(res):
    """Drop silence, music and typical Whisper hallucinations; keep text + word timings."""
    out = []
    for s in res.get("segments", []):
        text = s["text"].strip()
        if s.get("no_speech_prob", 0) > 0.6 and s.get("avg_logprob", 0) < -0.8:  # probably silence/music, low confidence -> drop
            continue
        if HALLUCINATIONS.search(text) or s.get("avg_logprob", 0) < -1.2:
            continue
        words = [{"w": x["word"].strip(), "s": round(x["start"], 3), "e": round(x["end"], 3)}
                 for x in s.get("words", []) if x["word"].strip()]
        out.append({"start": round(s["start"], 3), "end": round(s["end"], 3),
                    "text": text, "roman": romanize(text), "words": words})
    return out


def transcribe(proj_dir, language=None):
    """Transcribe work/audio16k.wav -> transcript.json, transcript.txt and an .srt."""
    p = Project(proj_dir)
    wav = p.path("audio16k.wav")
    if not wav.exists():
        raise SystemExit("run ingest first")
    log("transcribing (first run downloads nothing — model is cached) ...")
    res = transcribe_file(wav, language)
    segs = clean_segments(res)
    data = {"language": res.get("language"), "segments": segs}
    p.save("transcript.json", data)
    with open(p.path("transcript.srt"), "w") as f:
        for n, s in enumerate(segs, 1):
            f.write(f"{n}\n{srt_time(s['start'])} --> {srt_time(s['end'])}\n{s['text']}\n\n")
    with open(p.path("transcript.txt"), "w") as f:
        f.write(f"# language detected: {data['language']}  segments: {len(segs)}\n")
        for s in segs:
            f.write(f"[{fmt_time(s['start'])}-{fmt_time(s['end'])}] {s['text']}\n")
            if s["roman"] != s["text"]:
                f.write(f"{'':>20}({s['roman']})\n")
    log(f"transcript: {len(segs)} segments, language={data['language']}")
    return data
