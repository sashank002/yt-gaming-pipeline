"""Remove speech from a clip's audio (Demucs), keeping game sound / music as a bed."""
import subprocess
import sys
import tempfile
from pathlib import Path

from common import ffmpeg, log


def remove_voice(video_in, video_out, bed_gain_db=10):
    """Replace the audio of video_in with its no-vocals stem (+gain) -> video_out (video stream copied)."""
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        wav = d / "a.wav"
        ffmpeg("-i", video_in, "-vn", "-ac", "2", "-ar", "44100", wav)
        log("removing original voice (demucs) ...")
        r = subprocess.run([sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs",
                            "-d", "mps", "-o", str(d), str(wav)], capture_output=True, text=True)
        if r.returncode:
            log(r.stderr[-2000:])
            raise SystemExit("demucs failed")
        bed = d / "htdemucs" / "a" / "no_vocals.wav"
        ffmpeg("-i", video_in, "-i", bed, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
               "-af", f"volume={bed_gain_db}dB,aresample=48000", "-c:a", "pcm_s16le", "-ac", "2", video_out)
    return video_out
