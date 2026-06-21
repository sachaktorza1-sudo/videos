"""Cerveau "réalisateur" : ordonne les plans et construit la timeline.

Entrée : la carte musicale (beats/énergie/sections/drops) + les plans notés.
Sortie : une liste de segments prêts à monter, chacun portant sa durée (en beats),
son point d'entrée, et son traitement ciné (slow-mo, push-in, fondu / dip-to-black).
"""
from __future__ import annotations

from typing import List

from .music import MusicMap, beats_for_energy
from .scoring import NARRATIVE_ORDER, PEAK_MOMENTS


def _section_at(sections: List[dict], t: float) -> dict:
    for s in sections:
        if s["start"] <= t < s["end"]:
            return s
    return sections[-1] if sections else {"label": "build", "energy": 0.5}


def _near_drop(t: float, drops: List[float], dur: float) -> bool:
    return any(t <= d < t + dur for d in drops)


def build_timeline(music: MusicMap, shots: List[dict], min_beats: int,
                   max_beats: int, loop_fill: bool = True) -> List[dict]:
    beats, energy = music.beats, music.energy
    downbeats = set(round(d, 4) for d in music.downbeats)
    n = len(beats)
    rank = {m: i for i, m in enumerate(NARRATIVE_ORDER)}

    ordered = sorted(
        shots, key=lambda c: (rank.get(c.get("moment", "establishing"), 99),
                              -c.get("quality", 0)))

    # Pioche de secours pour finir la chanson si on manque de plans.
    backup = sorted(shots, key=lambda c: -c.get("quality", 0))

    segments: List[dict] = []
    i, k, b = 0, 0, 0          # beat courant, index plan, index backup
    last_clip = None

    while i + 1 < n:
        if k < len(ordered):
            c = ordered[k]; k += 1
        elif loop_fill and backup:
            c = backup[b % len(backup)]; b += 1
            if b > len(backup) * 3:      # garde-fou anti-boucle infinie
                break
        else:
            break
        if c.get("clip") == last_clip and (k < len(ordered) or b < len(backup)):
            # évite deux segments consécutifs du même fichier si possible
            continue
        last_clip = c.get("clip")

        e = energy[i] if i < len(energy) else 0.5
        moment = c.get("moment", "establishing")
        sec = _section_at(music.sections, beats[i])
        label = sec.get("label", "build")
        hold = bool(c.get("hold")) or moment in PEAK_MOMENTS

        # vitesse : ralenti sur les sommets calmes (la coupe rapide suffit en drop)
        speed = 1.0
        if c.get("slowmo") and label in ("intro", "calm", "build"):
            speed = 0.5

        nb = beats_for_energy(e, min_beats, max_beats)
        if label in ("intro", "calm", "outro"):
            nb = max(nb, max_beats - 1)
        if label == "drop":
            nb = min(nb, min_beats + 1)
        if hold:
            nb = max(nb, min(max_beats, nb + 2))
        nb = max(min_beats, min(nb, n - 1 - i, max_beats))

        # cale la coupe sur un downbeat si c'est tout proche
        if i + nb + 1 < n and round(beats[i + nb], 4) not in downbeats \
                and round(beats[i + nb + 1], 4) in downbeats and nb + 1 <= max_beats:
            nb += 1

        # borne la durée par la longueur réelle du plan source (évite gel / désync)
        s_sh, e_sh = c.get("shot", [0.0, beats[i + nb] - beats[i]])
        max_dur = max(0.0, (e_sh - s_sh)) / max(speed, 1e-6)
        while nb > min_beats and (beats[i + nb] - beats[i]) > max_dur:
            nb -= 1

        dur = beats[i + nb] - beats[i]

        # point d'entrée centré sur le meilleur instant
        best = c.get("best_t", (s_sh + e_sh) / 2)
        src_span = dur * speed
        in_pt = best - src_span / 2
        in_pt = max(s_sh, min(in_pt, max(s_sh, e_sh - src_span)))

        # push-in doux sur les plans tenus / statiques
        zoom = 0.0
        if hold or c.get("motion") == "static" or label in ("intro", "calm"):
            zoom = 0.06 if hold else 0.04

        segments.append({
            "clip": c["clip"], "in": round(max(0.0, in_pt), 3), "beats": nb,
            "speed": speed, "zoom": zoom, "fade_in": 0.0, "fade_out": 0.0,
            "face_center": c.get("face_center", 0.5),
            "_moment": moment, "_section": label,
            "_quality": c.get("quality", 0), "_why": c.get("why", ""),
            "_on_drop": _near_drop(beats[i], music.drops, dur),
        })
        i += nb

    _apply_transitions(segments)
    return segments


def _apply_transitions(segments: List[dict]) -> None:
    """Pose les fondus : ouverture, clôture, et dip-to-black aux changements de section."""
    if not segments:
        return
    segments[0]["fade_in"] = 0.8                 # ouverture depuis le noir
    segments[-1]["fade_out"] = 1.2               # clôture vers le noir
    for prev, cur in zip(segments, segments[1:]):
        if cur["_section"] != prev["_section"]:
            prev["fade_out"] = max(prev["fade_out"], 0.22)
            cur["fade_in"] = max(cur["fade_in"], 0.22)
