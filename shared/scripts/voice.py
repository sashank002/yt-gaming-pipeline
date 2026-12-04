"""AI Hindi voiceover: script -> TTS lines -> timed narration.wav + caption words + .srt.

Script format (JSON):
{
  "engine": "kokoro",            # optional, overrides config
  "voice": "hm_omega",           # optional
  "lines": [
    {"at": 2.0, "until": 9.5,    # seconds on the target timeline (until = optional slot end)
     "tts": "यहाँ से कहानी पलट जाती है।",          # Devanagari for correct pronunciation
     "caption": "Yahan se kahani palat jaati hai",  # Roman Hinglish shown on screen
     "event_end": 1.5}            # optional: when the call/scene/action this line reacts to ENDS (or happens).
  ]                               # The report flags LATE if the line starts > voice.max_event_delay s after it.
}
"""
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from common import SHARED, cfg, ffmpeg, fmt_time, log, parse_time

SR = 24000
_engines = {}


def profile(name):
    """Custom channel voice profile from config (blend of Kokoro voices + speed/pitch/fx), or None."""
    return (cfg()["voice"].get("profiles") or {}).get(name)


LANG_CODES = {"en": "a", "en-us": "a", "en-gb": "b", "hi": "h"}


def _pipe(lang):
    """Load (once) the Kokoro pipeline for a language."""
    from kokoro import KPipeline
    code = LANG_CODES.get(lang, lang)
    if f"kokoro_{code}" not in _engines:
        _engines[f"kokoro_{code}"] = KPipeline(lang_code=code, repo_id="hexgrad/Kokoro-82M")
    return _engines[f"kokoro_{code}"]


def _blend(pipe, spec):
    """Mix several Kokoro voices by weight into one new voice."""
    import torch
    total = sum(spec.values())
    return sum(pipe.load_single_voice(n) * (w / total) for n, w in spec.items()).to(torch.float32)  # weighted average of voice style embeddings = a new voice


def kokoro_tts(text, voice=None, speed=None, lang=None):
    """Speak text with Kokoro (stock voice or a blended profile) -> audio at 24 kHz."""
    v = cfg()["voice"]
    voice = voice or v["kokoro_voice"]
    prof = profile(voice) if isinstance(voice, str) else None
    lang = lang or (prof or {}).get("lang") or v.get("language", "en")
    if not prof and isinstance(voice, str) and voice[:1] == "h":
        lang = "hi"  # stock Hindi voices (hm_*, hf_*)
    pipe = _pipe(lang)
    if prof:
        voice = _blend(pipe, prof["blend"])
        speed = speed or prof.get("speed", 1.0)
    elif isinstance(voice, dict):
        voice = _blend(pipe, voice)
    chunks = [np.asarray(a, dtype=np.float32) for _, _, a in
              pipe(text, voice=voice, speed=speed or v["kokoro_speed"])]
    return np.concatenate(chunks), 24000


def voice_fx(y, prof):
    """Signature sound: formant-preserving pitch shift + presence EQ + gentle compression."""
    if not prof:
        return y
    chain = []
    if abs(prof.get("pitch", 1.0) - 1) > 0.001:
        chain.append(f"rubberband=pitch={prof['pitch']}:formant=preserved:pitchq=quality")  # change pitch but keep formants, so it doesn't sound chipmunk/robotic
    chain += prof.get("fx", [])
    if not chain:
        return y
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "a.wav", Path(d) / "b.wav"
        sf.write(a, y, SR)
        ffmpeg("-i", a, "-af", ",".join(chain), "-ar", str(SR), b)
        y2, _ = sf.read(b, dtype="float32")
    return y2


def parler_tts(text, description=None, **_):
    """Speak text with Indic Parler-TTS (free Hindi voice); the description sets tone and style."""
    import torch
    from parler_tts import ParlerTTSForConditionalGeneration
    from transformers import AutoTokenizer
    v = cfg()["voice"]
    if "parler" not in _engines:
        dev = "mps" if torch.backends.mps.is_available() else "cpu"
        model = ParlerTTSForConditionalGeneration.from_pretrained(v["parler_model"]).to(dev)
        tok = AutoTokenizer.from_pretrained(v["parler_model"])
        dtok = AutoTokenizer.from_pretrained(model.config.text_encoder._name_or_path)
        _engines["parler"] = (model, tok, dtok)
    model, tok, dtok = _engines["parler"]
    dev = model.device
    d = dtok(description or v["parler_description"], return_tensors="pt").to(dev)
    pr = tok(text, return_tensors="pt").to(dev)
    torch.manual_seed(7)  # fixed seed: the same text gives the same Parler take
    with torch.no_grad():
        gen = model.generate(input_ids=d.input_ids, attention_mask=d.attention_mask,
                             prompt_input_ids=pr.input_ids, prompt_attention_mask=pr.attention_mask)
    return gen.cpu().numpy().squeeze().astype(np.float32), model.config.sampling_rate


class GeminiUnavailable(Exception):
    """Gemini can't be used right now (daily cap reached, quota/balance exhausted): fall back to the free voice."""


def _gemini_budget(add=0):
    """Daily call counter (shared/brand/.gemini_usage.json) against voice.gemini.daily_limit."""
    import datetime
    f = SHARED / "brand" / ".gemini_usage.json"
    today = datetime.date.today().isoformat()
    try:
        d = json.loads(f.read_text())
    except Exception:
        d = {}
    n = d.get(today, 0) + add
    if add:
        f.write_text(json.dumps({today: n}))
    return n, cfg()["voice"].get("gemini", {}).get("daily_limit", 80)


def gemini_tts(text, style=None, voice=None, model=None, **_):
    """Google Gemini TTS (API key in ~/.config/gemini_key, never printed). Natural voice that follows a spoken style
    instruction, which is what the per-line moods need. Returns float32 mono + sample rate."""
    import base64, os, time, urllib.error, urllib.request
    g = cfg()["voice"].get("gemini", {})
    key = open(os.path.expanduser(g.get("key_file", "~/.config/gemini_key"))).read().strip()
    model = model or g.get("model", "gemini-3.8-flash-tts")
    # director's notes are separated from the words to speak, so the model acts them instead of reading them aloud
    notes = (style or g.get("style", "")).rstrip(":").replace("Say this in Hindi", "Speak in Hindi").strip()  # turn the mood line into a director's note (not something to read aloud)
    prompt = (f"### DIRECTOR'S NOTES\nVoice: a male Indian gaming YouTuber narrating his GTA 6 playthrough.\n"
              f"Style: {notes}\nAccent: natural Indian Hindi, English words pronounced the Indian way.\n"
              f"Only speak the transcript below, never the notes.\n\n#### TRANSCRIPT\n{text}")  # notes and words separated, or Gemini reads the notes aloud
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {
                "prebuiltVoiceConfig": {"voiceName": voice or g.get("voice", "Puck")}}}}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                 data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    used, limit = _gemini_budget()
    if used >= limit:
        raise GeminiUnavailable(f"daily Gemini limit reached ({used}/{limit}, voice.gemini.daily_limit)")
    for attempt in range(5):
        try:
            d = json.load(urllib.request.urlopen(req, timeout=120))
            _gemini_budget(add=1)
            time.sleep(cfg()["voice"].get("gemini", {}).get("pace_seconds", 4))   # stay under the per-minute limit
            break
        except urllib.error.HTTPError as e:
            msg_full = e.read().decode(errors="ignore").replace(key, "<key>")  # never let the API key reach a log
            msg = msg_full[:300]
            if e.code == 429:
                try:
                    det = json.loads(msg_full).get("error", {}).get("details", [])
                except Exception:
                    det = []
                ids = " ".join(v.get("quotaId", "") for x in det for v in x.get("violations", []))  # which quota was hit (per-minute vs per-day)
                wait = next((float(str(x["retryDelay"]).rstrip("s")) for x in det if x.get("retryDelay")), 20.0)  # server-suggested wait, e.g. '17s'
                per_minute = "PerMinute" in ids or (not ids and "billing" not in msg.lower())  # short limit = wait and retry; daily/billing = give up to the free voice
                if per_minute and attempt < 4 and wait <= 120:      # short rate limit: wait, then retry
                    log(f"Gemini rate limit, waiting {wait:.0f}s")
                    time.sleep(wait + 1)
                    continue
                raise GeminiUnavailable(f"Gemini daily quota/balance exhausted ({ids or 'no id'}): {msg[:100]}")
            if e.code in (402, 403) and ("billing" in msg.lower() or "prepay" in msg.lower() or "balance" in msg.lower()):
                raise GeminiUnavailable(f"Gemini billing/balance problem: {msg[:120]}")
            if e.code in (429, 500, 503) and attempt < 4:
                time.sleep(8 * (attempt + 1))
                continue
            raise SystemExit(f"Gemini TTS error {e.code}: {msg}")
    part = d["candidates"][0]["content"]["parts"][0]["inlineData"]
    rate = int(next((x.split("=")[1] for x in part.get("mimeType", "").split(";") if x.strip().startswith("rate=")), 24000))  # mimeType like 'audio/L16;codec=pcm;rate=24000'
    pcm = np.frombuffer(base64.b64decode(part["data"]), dtype="<i2").astype(np.float32) / 32768  # 16-bit little-endian PCM -> float -1..1
    return pcm, rate


ENGINES = {"kokoro": kokoro_tts, "parler": parler_tts, "gemini": gemini_tts}


def to_sr(y, sr):
    """Resample audio to the pipeline's sample rate (SR) if needed."""
    if sr == SR:
        return y
    import librosa
    return librosa.resample(y, orig_sr=sr, target_sr=SR)


def trim(y, db=40):
    """Cut silence from the start and end of a clip."""
    import librosa
    yt, _ = librosa.effects.trim(y, top_db=db)
    return yt


def tempo(y, factor):
    """Speed audio up or slow it down without changing pitch (ffmpeg atempo)."""
    if abs(factor - 1) < 0.01:
        return y
    with tempfile.TemporaryDirectory() as d:
        a, b = Path(d) / "a.wav", Path(d) / "b.wav"
        sf.write(a, y, SR)
        ffmpeg("-i", a, "-filter:a", f"atempo={factor:.4f}", b)
        y2, _ = sf.read(b, dtype="float32")
    return y2


def strip_noise_bursts(y, sr=SR, max_ms=300, min_centroid=4200):
    """Gemini TTS appends ~100-150 ms of loud digital noise after the last word (and can start with one).
    Drop short, hissy (high spectral centroid) segments at the start/end, then fade the cut."""
    import librosa
    for _ in range(4):
        iv = librosa.effects.split(y, top_db=35, frame_length=512, hop_length=64)  # non-silent chunks [start, end) in samples
        if len(iv) < 2:
            break
        changed = False
        for edge in (-1, 0):
            a, b = iv[edge]
            seg = y[a:b]
            if (b - a) / sr * 1000 <= max_ms and len(seg) > 256 and \
                    float(np.mean(librosa.feature.spectral_centroid(y=seg, sr=sr))) > min_centroid:  # short + hissy (high centroid) = the noise burst, not speech
                y = y[:iv[-2][1]] if edge == -1 else y[iv[1][0]:]   # the burst starts only ~8 ms after the speech
                changed = True
                break
        if not changed:
            break
    f = min(int(0.010 * sr), len(y) // 4)
    if f > 0:
        y = y.copy()
        y[-f:] *= np.linspace(1, 0, f)
        y[:f] *= np.linspace(0, 1, f)
    return y


def tighten(y, max_pause=None, top_db=32):
    """Natural flow: shorten the pauses INSIDE a line (TTS stalls at commas/phrase breaks) to at most max_pause seconds."""
    import librosa
    max_pause = cfg()["voice"].get("max_pause", 0.14) if max_pause is None else max_pause
    iv = librosa.effects.split(y, top_db=top_db, frame_length=1024, hop_length=128)  # speech chunks; the gaps between them are the pauses
    if len(iv) < 2:
        return y
    fade, keep, out = int(0.008 * SR), int(max_pause * SR), []
    for i, (a, b) in enumerate(iv):
        seg = y[max(0, a - fade):min(len(y), b + fade)].copy()
        seg[:fade] *= np.linspace(0, 1, min(fade, len(seg)))
        seg[-fade:] *= np.linspace(1, 0, min(fade, len(seg)))
        out.append(seg)
        if i < len(iv) - 1:
            out.append(np.zeros(min(keep, iv[i + 1][0] - b), np.float32))  # pause = original gap, but never longer than max_pause
    return np.concatenate(out).astype(np.float32)


def fix_pronunciation(text, lang):
    """Replace words the TTS gets wrong (config voice.pronounce.<lang>: {written: spoken})."""
    for a, b in ((cfg()["voice"].get("pronounce") or {}).get(lang) or {}).items():
        text = text.replace(a, b)
    return text


def synth(text, engine, voice, cache_dir, mood=None):
    """Speak one line with the right engine/voice + mood, cached by text so unchanged lines aren't redone."""
    prof = profile(voice) if isinstance(voice, str) else None
    m = (cfg()["voice"].get("moods") or {}).get(mood) if mood else None
    if m and prof:   # the scene's mood changes how the line is spoken (tone via description, pace via speed)
        prof = {**prof, **({"description": m["description"]} if m.get("description") else {}),
                **({"style": m["gemini"]} if m.get("gemini") else {}),
                "speed": m.get("speed", prof.get("speed", 1.0)), "pitch": m.get("pitch", prof.get("pitch", 1.0))}
    lang = (prof or {}).get("lang") or ("hi" if isinstance(voice, str) and voice[:1] == "h" else
                                        cfg()["voice"].get("language", "en"))
    engine = (prof or {}).get("engine", engine)
    # shared fixes first, then engine-specific ones (each TTS engine mispronounces different words)
    text = fix_pronunciation(fix_pronunciation(text, lang), f"{lang}_{engine}")  # shared fixes, then engine-specific ones
    key = hashlib.sha1(f"{engine}|{voice}|{json.dumps(prof, sort_keys=True)}|{json.dumps(m, sort_keys=True)}|{cfg()['voice'].get('max_pause')}|v2|{text}".encode()).hexdigest()[:16]  # cache key: any change to text/voice/mood/settings = a new synthesis
    f = cache_dir / f"{key}.wav"
    if f.exists():
        y, _ = sf.read(f, dtype="float32")
        return strip_noise_bursts(y) if engine == "gemini" else y   # also cleans lines cached before the fix
    if engine == "kokoro":
        y, sr = kokoro_tts(text, voice=voice, speed=(m or {}).get("speed"))
    elif engine == "gemini":   # acts the mood itself: no extra pitch/speed tricks on top
        try:
            y, sr = gemini_tts(text, style=(prof or {}).get("style"), voice=(prof or {}).get("voice"))
            y = strip_noise_bursts(y, sr)
            prof = {**prof, "speed": (prof or {}).get("gemini_speed", 1.0), "pitch": 1.0}  # Gemini acts the mood itself: no extra speed/pitch on top
        except GeminiUnavailable as why:     # never spend more / never get stuck: use the free local voice
            log(f"Gemini unavailable ({why}) -> free Parler voice for this line")
            return synth(text, "parler", cfg()["voice"]["gemini"].get("fallback", "hindi_parler"), cache_dir, mood)  # cap/balance reached: same line in the free voice
    else:  # parler: the voice is chosen by a text description (speaker name, pace, tone)
        y, sr = parler_tts(text, description=(prof or {}).get("description"))
    y = tighten(trim(to_sr(y, sr)))  # 24 kHz, trim edges, shorten inner pauses
    if prof and engine != "kokoro" and abs(prof.get("speed", 1.0) - 1) > 0.01:
        y = tempo(y, prof["speed"])
    y = voice_fx(y, prof)
    peak = np.abs(y).max() or 1
    y = y / peak * 0.89 * (m or {}).get("gain", 1.0)   # soft moods (emotional, scary) sit a bit quieter
    cache_dir.mkdir(parents=True, exist_ok=True)
    sf.write(f, y, SR)
    return y


def srt_time(t):
    """Seconds -> SRT subtitle time 'hh:mm:ss,mmm'."""
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"


def find_slot(at, length, avoid, margin):
    """Earliest start >= at where [start, start+length] stays clear of every avoid interval (+margin)."""
    start = at
    for _ in range(500):
        clash = next((iv for iv in avoid if iv[0] - margin < start + length and iv[1] + margin > start), None)  # first dialogue interval (+margin) overlapping the candidate span
        if not clash:
            return start
        start = clash[1] + margin  # jump past it and try again
    return start


def recorded_line(path, cache):
    """A line the user recorded themself: enhanced with the my_voice preset (cached), silence trimmed, at SR."""
    path = Path(path)
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(f"{path.resolve()}|{path.stat().st_mtime}|{json.dumps(cfg()['voice']['my_voice'])}".encode()).hexdigest()[:16]
    enh, trimmed = cache / f"rec_{key}.wav", cache / f"rec_{key}_trim.wav"
    if not enh.exists():
        enhance_my_voice(path, enh)
    if not trimmed.exists():
        cut = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08"
        subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-i", str(enh), "-af",
                        f"{cut},areverse,{cut},areverse", "-ac", "1", "-ar", str(SR), str(trimmed)], check=True)  # remove leading silence, reverse, remove again (= trailing), reverse back
    y, _ = sf.read(trimmed, dtype="float32")
    return y


def record_guide(script_path, out_md):
    """Numbered list of lines for the user to record (file names line_01.m4a, line_02.m4a ...)."""
    script = json.loads(Path(script_path).read_text())
    rows = ["# Record your voice", "",
            "Record each line as a separate file and put them in this folder, named `line_01.m4a`, `line_02.m4a` ...",
            "(any audio format is fine). Say it in your own words: the suggestion is only a guide. Keep each one about as",
            "long as its window. Quiet room, phone a hand's width from your mouth, fan/AC off. Missing numbers keep the AI voice.", "",
            "| # | Video time | Window | Suggested line |", "|---|---|---|---|"]
    for n, line in enumerate(script["lines"], 1):
        a = parse_time(line["at"])
        win = f"{parse_time(line['until']) - a:.0f}s" if line.get("until") is not None else "-"
        rows.append(f"| {n:02d} | {fmt_time(a).split('.')[0]} | {win} | {line.get('caption') or line['tts']} |")
    Path(out_md).write_text("\n".join(rows) + "\n")
    log(f"recording guide -> {out_md}")
    return out_md


def recorded_take(path, cache):
    """A free take (recorded at any moment, may overlap game dialogue): enhanced, timing kept exactly (no trim)."""
    path, cache = Path(path), Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(f"{path.resolve()}|{path.stat().st_mtime}|{json.dumps(cfg()['voice']['my_voice'])}".encode()).hexdigest()[:16]
    enh, wav = cache / f"take_{key}.wav", cache / f"take_{key}_sr.wav"
    if not enh.exists():
        enhance_my_voice(path, enh)
    if not wav.exists():
        subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-i", str(enh), "-ac", "1", "-ar", str(SR),
                        str(wav)], check=True)
    y, _ = sf.read(wav, dtype="float32")
    return y


def mix_takes(out_dir, work_dir, total):
    """Add the user's free takes (work/myvoice/takes.json [{at, file}], assembled timeline) on top of narration.wav.
    Takes are NOT moved away from in-game dialogue: the user's voice has priority; finish ducks the game under it."""
    work_dir, out_dir = Path(work_dir), Path(out_dir)
    takes = json.loads((work_dir / "myvoice" / "takes.json").read_text()) if (work_dir / "myvoice" / "takes.json").exists() else []
    if not takes:
        return []
    nar = out_dir / "narration.wav"
    track, _ = sf.read(nar, dtype="float32") if nar.exists() else (np.zeros(int(total * SR), np.float32), SR)
    track = track if track.ndim == 1 else track.mean(1)
    if len(track) < int(total * SR):
        track = np.pad(track, (0, int(total * SR) - len(track)))
    report = []
    for t in sorted(takes, key=lambda x: x["at"]):
        y = recorded_take(work_dir / "myvoice" / t["file"], out_dir / "cache")
        s0 = int(float(t["at"]) * SR)
        seg = y[:max(0, len(track) - s0)]
        track[s0:s0 + len(seg)] += seg
        report.append(f"TAKE {fmt_time(float(t['at']))}–{fmt_time(float(t['at']) + len(y) / SR)} ({len(y) / SR:.1f}s) [your voice, free take]")
    sf.write(nar, np.clip(track, -1, 1), SR)
    with open(out_dir / "report.txt", "a") as f:
        f.write("\n".join(report) + "\n")
    log("\n".join(report))
    return report


def build_narration(script_path, total, out_dir, avoid=None):
    """Returns words list [{text,start,end}] and writes narration.wav, words.json, captions.srt.
    avoid: [(start, end), ...] on the target timeline (e.g. in-game dialogue). Lines never overlap them:
    a clashing line is moved to the next clear gap, and the report says so."""
    script = json.loads(Path(script_path).read_text())
    v = cfg()["voice"]
    engine = script.get("engine", v["engine"])
    voice = script.get("voice", v["kokoro_voice"])
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache = out_dir / "cache"
    track = np.zeros(int((total + 1) * SR), np.float32)
    words, report, srt, cursor = [], [], [], 0.0
    for n, line in enumerate(script["lines"], 1):
        log(f"PROGRESS line {n}/{len(script['lines'])}")   # parsed by the Studio app for its progress bar
        at = max(parse_time(line["at"]), cursor)  # never start before the previous line has finished (+gap)
        own = bool(line.get("audio"))   # the user's own recorded voice instead of TTS
        y = recorded_line(Path(script_path).parent / line["audio"], cache) if own else synth(line["tts"], engine, voice, cache,
                                                                                               line.get("mood"))
        length = len(y) / SR
        speed = 1.0
        if line.get("until") is not None and not own:   # never speed up a real voice
            slot = parse_time(line["until"]) - at
            if length > slot > 0:
                speed = min(v["max_speed"], length / slot)  # speed up to fit the slot, but at most max_speed
                y = tempo(y, speed)
                length = len(y) / SR
        note = ""
        if parse_time(line["at"]) < at - 0.01:
            note += f" pushed +{at - parse_time(line['at']):.1f}s (previous line ran long)"
        if line.get("over_dialogue"):   # explanation deliberately on top of game speech (game dips under it)
            note += " [over game dialogue]"
        elif avoid:
            slot_at = find_slot(at, length, avoid, v.get("dialogue_margin", 0.35))  # earliest start that doesn't touch game speech
            if slot_at > at + 0.01:
                shift = slot_at - at
                at = slot_at
                note += (f" MOVED +{shift:.1f}s to avoid in-game dialogue — check it still matches the picture"
                         if shift > v.get("max_dialogue_shift", 8) else f" moved +{shift:.1f}s (dialogue)")
        if line.get("event_end") is not None:   # commentary must follow its event right away (user rule 2026-12-02)
            late = at - parse_time(line["event_end"])  # how long after its event the line actually starts
            if late > v.get("max_event_delay", 3.0):
                note += f" LATE +{late:.1f}s after its event — move it right after the event (over_dialogue if needed)"
        if line.get("until") is not None and at + length > parse_time(line["until"]) + 0.05:
            note += f" OVERFLOWS slot by {at + length - parse_time(line['until']):.1f}s — shorten line"
        if at + length > total:
            note += " RUNS PAST THE END — shorten or move earlier"
        s0 = int(at * SR)
        seg = y[:max(0, len(track) - s0)]
        track[s0:s0 + len(seg)] += seg
        cap = line.get("caption") or line["tts"]
        toks = cap.split()
        weights = np.array([len(t) + 2 for t in toks], float)  # caption word timing: longer words get more time
        edges = at + np.concatenate([[0], np.cumsum(weights) / weights.sum()]) * length  # word boundaries spread over the line's duration
        for t, a, b in zip(toks, edges[:-1], edges[1:]):
            words.append({"text": t, "start": round(float(a), 3), "end": round(float(b), 3)})
        srt.append(f"{n}\n{srt_time(at)} --> {srt_time(at + length)}\n{cap}\n")
        report.append(f"#{n:02d} {fmt_time(at)}–{fmt_time(at + length)} ({length:.1f}s, x{speed:.2f}){' [your voice]' if own else ''} {note}")
        cursor = at + length + v["gap"]  # the next line can start after this one + a small gap
    sf.write(out_dir / "narration.wav", np.clip(track[:int(total * SR)], -1, 1), SR)
    (out_dir / "words.json").write_text(json.dumps(words, ensure_ascii=False, indent=1))
    (out_dir / "captions.srt").write_text("\n".join(srt))
    (out_dir / "report.txt").write_text("\n".join(report) + "\n")
    log("\n".join(report))
    return words


def voice_test(text, caption=None, out=None):
    """Same line in every free Hindi voice, so you can compare."""
    out = Path(out or SHARED / "brand" / "voice_samples")
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for voice in ["hm_omega", "hm_psi", "hf_alpha", "hf_beta"]:
        y, sr = kokoro_tts(text, voice=voice)
        f = out / f"kokoro_{voice}.wav"
        sf.write(f, y, sr)
        made.append(f)
        log("made", f.name)
    try:
        y, sr = parler_tts(text)
        f = out / "parler_indic.wav"
        sf.write(f, y, sr)
        made.append(f)
        log("made", f.name)
    except Exception as e:  # model download / gating issues
        log(f"parler skipped: {e}")
    return made


def enhance_my_voice(src, out=None):
    """User's own recorded voice -> cleaned, slightly deeper, levelled wav (config voice.my_voice).
    Demucs isolation -> pitch -> EQ/de-ess/compress/gate -> exact loudness + limiter. The source is never modified."""
    import shutil
    c = cfg()["voice"]["my_voice"]
    src = Path(src)
    out = Path(out) if out else src.with_name(src.stem + "_enhanced.wav")
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        wav = td / "in.wav"
        subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-i", str(src), "-ac", "1", "-ar", "48000", str(wav)], check=True)
        if c.get("isolate", True):
            import sys
            subprocess.run([sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs", "-o", str(td), str(wav)],  # isolate the voice from room noise/background
                           check=True, capture_output=True)
            wav = next(td.rglob("vocals.wav"))
        af = (f"rubberband=pitch={c['pitch']}:formant=shifted," if c.get("pitch", 1.0) != 1.0 else "") + c["chain"]  # slightly deeper voice, then the studio EQ/compression chain
        mid = td / "mid.wav"
        subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-i", str(wav), "-ac", "1", "-af", af,
                        "-ar", "48000", str(mid)], check=True)
        r = subprocess.run([cfg()["ffmpeg"], "-nostdin", "-i", str(mid), "-af", "ebur128", "-f", "null", "-"],
                           capture_output=True, text=True)
        import re
        got = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])
        subprocess.run([cfg()["ffmpeg"], "-nostdin", "-loglevel", "error", "-y", "-i", str(mid), "-af",
                        f"volume={c.get('loudness', -16) - got:.2f}dB,alimiter=limit=0.84:level=false", str(out)], check=True)  # exact gain to the target loudness + safety limiter
    log(f"enhanced voice -> {out}")
    return out
