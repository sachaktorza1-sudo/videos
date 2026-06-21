"""Génère des rushes synthétiques + une musique rythmée pour tester beatcut."""
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from static_ffmpeg import run as _sf

FF, _ = _sf.get_or_fetch_platform_executables_else_raise()
ROOT = Path(__file__).resolve().parent.parent
RUSHES = ROOT / "rushes"
RUSHES.mkdir(exist_ok=True)

# --- Musique : 24 s, 120 BPM, clics + accord (beats nets pour librosa) --------
sr = 44100
dur = 24.0
t = np.linspace(0, dur, int(sr * dur), endpoint=False)
chord = sum(0.06 * np.sin(2 * np.pi * f * t) for f in (220, 277, 330))
env = 0.3 + 0.7 * (t / dur) ** 1.5          # montée d'énergie intro -> drop


def _burst(freq, length, decay, noise=False):
    n = int(length * sr)
    tt = np.linspace(0, length, n, endpoint=False)
    sig = np.random.randn(n) if noise else np.sin(2 * np.pi * freq * tt)
    return sig * np.exp(-decay * tt)


bpm = 120
spb = 60.0 / bpm                              # secondes par beat
kick = _burst(60, 0.18, 26)
snare = _burst(0, 0.12, 30, noise=True) * 0.7
hat = _burst(0, 0.04, 80, noise=True) * 0.25
drums = np.zeros_like(t)
n_beats = int(dur / spb)
for n in range(n_beats):
    i = int(n * spb * sr)
    seg = kick if n % 2 == 0 else snare       # kick / snare en alternance
    if i + len(seg) < len(drums):
        drums[i:i + len(seg)] += seg
    ih = int((n + 0.5) * spb * sr)            # charleston sur les contretemps
    if ih + len(hat) < len(drums):
        drums[ih:ih + len(hat)] += hat
audio = chord * env + drums * (0.6 + 0.4 * env)
audio = 0.9 * audio / np.max(np.abs(audio))
sf.write(str(ROOT / "music.wav"), audio.astype("float32"), sr)
print("music.wav OK")

# --- Rushes : sources de test variées (taille/orientation/mouvement/audio) ----
clips = [
    ("rush01_testsrc2.mp4", "testsrc2=s=1280x720:r=30", 8, 330),
    ("rush02_mandelbrot.mp4", "mandelbrot=s=1920x1080:r=30", 7, 440),
    ("rush03_portrait.mp4", "smptebars=s=720x1280:r=30", 6, None),
    ("rush04_square.mp4", "rgbtestsrc=s=1080x1080:r=30", 6, 550),
    ("rush05_life.mp4", "life=s=1280x720:r=30:mold=10:life_color=0xccccff", 9, 660),
    ("rush06_small.mp4", "testsrc=s=640x480:r=30", 6, None),
    ("rush07_grad.mp4", "gradients=s=1920x1080:r=30", 7, 300),
    ("rush08_cell.mp4", "cellauto=s=1280x720:r=30", 6, 770),
]
for name, src, d, freq in clips:
    out = RUSHES / name
    cmd = [FF, "-y", "-f", "lavfi", "-i", src]
    if freq:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={freq}:r=44100"]
    cmd += ["-t", str(d), "-pix_fmt", "yuv420p"]
    if freq:
        cmd += ["-shortest", "-c:a", "aac"]
    cmd += ["-c:v", "libx264", "-crf", "20", str(out)]
    subprocess.run(cmd, check=True, capture_output=True)
    print(f"{name} OK")
print("\nMédias de test générés.")
