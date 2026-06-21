"""Analyse de l'audio *des rushes* (pas la musique) pour repérer l'émotion réelle.

Un baiser suivi d'applaudissements, un éclat de rire, un "oui" ému : ça s'entend.
On extrait, par fenêtre temporelle, un petit score d'"excitation sonore" qui sert
ensuite à privilégier ces instants et à mieux centrer le `best_t` d'un plan.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional


def audio_excitement(clip: Path, start: float, end: float) -> Optional[dict]:
    """Retourne {score 0..1, peak_t} pour le segment audio, ou None si pas d'audio."""
    try:
        import librosa
        import numpy as np
    except Exception:  # noqa: BLE001
        return None

    dur = max(0.0, end - start)
    if dur < 0.3:
        return None
    try:
        y, sr = librosa.load(str(clip), sr=22050, mono=True,
                             offset=max(0.0, start), duration=dur)
    except Exception:  # noqa: BLE001
        return None
    if y.size < sr // 4 or float(np.max(np.abs(y))) < 1e-4:
        return {"score": 0.0, "peak_t": round((start + end) / 2, 3)}

    rms = librosa.feature.rms(y=y, hop_length=512)[0]
    t = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=512)
    flat = librosa.feature.spectral_flatness(y=y)[0]  # bruyant/foule -> plus plat
    onset = librosa.onset.onset_strength(y=y, sr=sr)

    loud = float(np.percentile(rms, 90))
    loud_n = min(loud / 0.18, 1.0)
    crowd = float(np.mean(flat))               # applaudissements/foule = spectre dense
    crowd_n = min(crowd / 0.12, 1.0)
    punch = float(np.mean(onset)) / 6.0
    punch_n = min(punch, 1.0)

    score = 0.5 * loud_n + 0.3 * crowd_n + 0.2 * punch_n
    peak_idx = int(np.argmax(rms)) if len(rms) else 0
    peak_t = start + float(t[peak_idx]) if len(t) else (start + end) / 2
    return {"score": round(float(min(score, 1.0)), 3), "peak_t": round(peak_t, 3)}
