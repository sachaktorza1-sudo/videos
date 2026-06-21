"""Analyse musicale : beats, downbeats, énergie et sections (intro/montée/drop).

Tout ce qui pilote le *pacing* du montage vient d'ici :
  - `beats`      : tous les temps (s) -> grille de coupe ;
  - `downbeats`  : 1er temps de chaque mesure -> coupes "fortes" privilégiées ;
  - `energy`     : énergie 0..1 à chaque beat -> coupe rapide (haute) / plan tenu (basse) ;
  - `sections`   : segments macro avec un label (intro/build/drop/outro) -> arc du film ;
  - `drops`      : instants de "lâcher" (gros saut d'énergie) -> moments clés à appuyer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List


@dataclass
class MusicMap:
    tempo: float
    beats: List[float]
    downbeats: List[float]
    energy: List[float]          # énergie normalisée 0..1 alignée sur `beats`
    sections: List[dict] = field(default_factory=list)  # {start,end,label,energy}
    drops: List[float] = field(default_factory=list)     # instants de drop (s)
    duration: float = 0.0


def _smooth(x, win: int):
    import numpy as np
    if win <= 1:
        return x
    k = np.ones(win) / win
    return np.convolve(x, k, mode="same")


def analyze_music(music: Path) -> MusicMap:
    import librosa
    import numpy as np

    y, sr = librosa.load(str(music), mono=True)
    duration = float(len(y) / sr)

    # --- Tempo + beats ------------------------------------------------------
    tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr, units="frames", trim=False)
    beats = librosa.frames_to_time(beat_frames, sr=sr)
    tempo_val = float(np.atleast_1d(tempo)[0])
    if len(beats) < 2:  # repli : grille régulière (beats non détectés)
        tempo_val = tempo_val if tempo_val > 30 else 120.0
        beats = np.arange(0.0, duration, 60.0 / tempo_val)
    elif tempo_val <= 1.0:  # repli : tempo depuis l'intervalle médian des beats
        tempo_val = 60.0 / float(np.median(np.diff(beats)))

    # --- Énergie (RMS) interpolée sur les beats -----------------------------
    rms = librosa.feature.rms(y=y, hop_length=512)[0]
    rms_t = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=512)
    e_beats = np.interp(beats, rms_t, rms)
    e_norm = (e_beats - e_beats.min()) / (e_beats.max() - e_beats.min() + 1e-9)

    # --- Downbeats : plus forte phase sur 4 temps ---------------------------
    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    onset_t = librosa.frames_to_time(np.arange(len(onset_env)), sr=sr)
    onset_at_beat = np.interp(beats, onset_t, onset_env)
    downbeats = _pick_downbeats(beats, onset_at_beat, meter=4)

    # --- Drops : grosses montées d'énergie ----------------------------------
    env_s = _smooth(np.asarray(e_norm), 4)
    drops = []
    for i in range(2, len(env_s)):
        jump = env_s[i] - env_s[max(0, i - 3)]
        if jump > 0.28 and env_s[i] > 0.6:
            drops.append(float(beats[i]))
    drops = _dedupe_close(drops, min_gap=4.0)

    # --- Sections macro (structure) -----------------------------------------
    sections = _segment_sections(y, sr, duration)

    return MusicMap(
        tempo=round(tempo_val, 2),
        beats=[round(float(t), 4) for t in beats],
        downbeats=[round(float(t), 4) for t in downbeats],
        energy=[round(float(x), 3) for x in e_norm],
        sections=sections,
        drops=[round(d, 3) for d in drops],
        duration=round(duration, 3),
    )


def _pick_downbeats(beats, strength, meter: int = 4):
    """Choisit la phase (0..meter-1) qui maximise la force d'onset cumulée."""
    import numpy as np
    best_phase, best_sum = 0, -1.0
    for phase in range(meter):
        s = float(np.sum(strength[phase::meter]))
        if s > best_sum:
            best_sum, best_phase = s, phase
    return [beats[i] for i in range(best_phase, len(beats), meter)]


def _dedupe_close(times, min_gap: float):
    out = []
    for t in sorted(times):
        if not out or t - out[-1] >= min_gap:
            out.append(t)
    return out


def _segment_sections(y, sr, duration: float) -> List[dict]:
    """Découpe la musique en sections macro et leur attribue un label d'arc."""
    import librosa
    import numpy as np
    try:
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13)
        rms = librosa.feature.rms(y=y)[0]
        n = min(mfcc.shape[1], len(rms))
        feat = np.vstack([mfcc[:, :n], rms[np.newaxis, :n]])
        k = int(np.clip(round(duration / 22.0), 3, 7))  # ~ une section / 22 s
        bounds = librosa.segment.agglomerative(feat, k)
        bt = librosa.frames_to_time(bounds, sr=sr)
        edges = sorted(set([0.0] + [float(t) for t in bt] + [duration]))
    except Exception:  # noqa: BLE001
        # repli : 4 sections égales
        edges = [duration * i / 4 for i in range(5)]

    # énergie moyenne par section -> label d'arc
    rms = librosa.feature.rms(y=y)[0]
    rms_t = librosa.frames_to_time(np.arange(len(rms)), sr=sr)
    secs = []
    for a, b in zip(edges[:-1], edges[1:]):
        if b - a < 1.5:
            continue
        mask = (rms_t >= a) & (rms_t < b)
        en = float(np.mean(rms[mask])) if mask.any() else 0.0
        secs.append({"start": round(a, 3), "end": round(b, 3), "energy_raw": en})
    if not secs:
        return [{"start": 0.0, "end": round(duration, 3),
                 "label": "build", "energy": 0.5}]

    ens = np.array([s["energy_raw"] for s in secs])
    lo, hi = ens.min(), ens.max()
    for i, s in enumerate(secs):
        e = (s["energy_raw"] - lo) / (hi - lo + 1e-9)
        s["energy"] = round(float(e), 3)
        if i == 0:
            s["label"] = "intro"
        elif i == len(secs) - 1:
            s["label"] = "outro"
        elif e >= 0.72:
            s["label"] = "drop"      # climax / refrain
        elif e <= 0.4:
            s["label"] = "calm"
        else:
            s["label"] = "build"
        del s["energy_raw"]
    return secs


def beats_for_energy(energy: float, lo: int, hi: int) -> int:
    """Énergie haute -> coupes rapides (peu de beats) ; basse -> plan tenu (lent)."""
    return int(round(hi - (hi - lo) * energy))
