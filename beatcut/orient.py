"""Détection d'orientation par plan.

Certains rushes ont une métadonnée de rotation fausse ou changent d'orientation
en cours (téléphone tourné pendant la prise). L'auto-rotation ffmpeg ne suffit
alors pas. On détecte ici une rotation corrective SUPPLÉMENTAIRE (xrot) en
testant les 4 orientations et en gardant celle qui présente le plus de visages
droits (les visages sont un repère fiable du « haut »).

xrot suit la convention de scenes._upright / grade._rotate_filters :
    90 = horaire, 180 = 180°, 270 = anti-horaire.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Optional

from .scenes import _face_detector


def _rot_cv(fr, k: int):
    import cv2
    if k == 90:
        return cv2.rotate(fr, cv2.ROTATE_90_CLOCKWISE)
    if k == 180:
        return cv2.rotate(fr, cv2.ROTATE_180)
    if k == 270:
        return cv2.rotate(fr, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return fr


def _face_score(fr) -> tuple:
    """(surface cumulée des visages, nombre) sur une image réduite."""
    import cv2
    h, w = fr.shape[:2]
    if not w:
        return 0.0, 0
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    gs = cv2.resize(g, (320, max(1, int(320 * h / w))))
    try:
        fc = _face_detector().detectMultiScale(gs, 1.15, 5, minSize=(26, 26))
    except Exception:  # noqa: BLE001
        return 0.0, 0
    if not len(fc):
        return 0.0, 0
    area = sum(fw * fh for (_, _, fw, fh) in fc) / float(gs.shape[0] * gs.shape[1])
    return area, len(fc)


def shot_face_counts(clip: Path, start: float, end: float,
                     samples: int = 6) -> dict:
    """Compte les visages détectés dans chaque orientation (0/90/180/270).

    Les images sont extraites via ffmpeg (DÉJÀ autorotées, comme au rendu)."""
    import cv2
    span = max(end - start, 0.1)
    ts = [start + span * (i + 0.5) / samples for i in range(samples)]
    faces = {0: 0, 90: 0, 180: 0, 270: 0}
    tmp = Path(tempfile.mkdtemp(prefix="bc_orient_"))
    try:
        from .ffmpeg_utils import extract_jpeg
        for i, t in enumerate(ts):
            jp = tmp / f"f{i}.jpg"
            if not extract_jpeg(clip, max(0.0, t), jp, longedge=900):
                continue
            fr = cv2.imread(str(jp))
            if fr is None:
                continue
            for k in (0, 90, 180, 270):
                _, n = _face_score(_rot_cv(fr, k))
                faces[k] += n
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return faces


# On ne considère QUE les pivots de 90°. Une vidéo de mariage filmée à 180°
# (à l'envers) n'existe pas en pratique, alors que la détection de visages
# déclenche facilement de faux positifs sur une image retournée à 180° :
# on bannit donc 180 pour éviter de retourner par erreur des plans déjà droits.
_ORIENTS = (0, 90, 270)


def _shot_decision(f: dict) -> Optional[int]:
    """Décision d'orientation d'un plan d'après ses comptes de visages.

    Renvoie 0 (droit), 90/270 (pivot net) ou None (preuve insuffisante)."""
    best = max(_ORIENTS, key=lambda k: f[k])
    others0 = max(f[90], f[270])
    if f[0] >= 2 and f[0] >= others0 + 1:          # clairement droit
        return 0
    if best != 0 and f[best] >= 3:
        second = max(f[k] for k in _ORIENTS if k != best)
        if f[best] >= f[0] + 3 and f[best] >= second + 2:
            return best
    return None


def detect_extra_rotation(clip: Path, start: float, end: float,
                          base_rotation: int = 0, samples: int = 6) -> int:
    """Rotation corrective d'un seul plan (0 si preuve insuffisante)."""
    d = _shot_decision(shot_face_counts(clip, start, end, samples))
    return d or 0


def _clip_decision(f: dict) -> Optional[int]:
    """Décision d'orientation d'un clip (comptes cumulés sur tout le clip).

    Renvoie 0 (droit), 90/270 (pivot net) ou None (preuve insuffisante)."""
    best = max((90, 270), key=lambda k: f[k])
    other = 90 if best == 270 else 270
    if f[0] >= 2 and f[0] >= f[90] + f[270]:           # clairement droit
        return 0
    if f[best] >= 3 and f[best] >= 2 * f[0] and f[best] >= f[other] + 2:
        return best                                    # pivot net
    return None                                        # incertain


def annotate_orientation(plan: dict, samples: int = 10,
                         verbose: bool = True) -> int:
    """Ajoute seg['xrot'] à chaque segment. Renvoie le nb de plans redressés.

    Orientation décidée PAR CLIP (échantillonnage dense sur toute sa durée, via
    les visages droits parmi 0/90/270 — le 180 est exclu, faux positifs). Les
    clips sans visage exploitable héritent de la correction APPRISE pour leur
    valeur de métadonnée de rotation (les capteurs d'orientation du téléphone se
    trompent souvent de façon systématique sur une même session de tournage).
    """
    from collections import Counter, defaultdict

    from .ffmpeg_utils import probe

    clips = sorted({seg["clip"] for seg in plan.get("segments", [])})
    counts: dict = {}
    meta: dict = {}
    for clip in clips:
        info = probe(Path(clip))
        meta[clip] = int(info.get("rotation", 0)) % 360
        dur = float(info.get("duration", 0.0)) or 4.0
        counts[clip] = shot_face_counts(Path(clip), 0.0, dur, samples)

    decision = {c: _clip_decision(counts[c]) for c in clips}

    # carte apprise : métadonnée de rotation -> pivot majoritaire (clips sûrs)
    votes: dict = defaultdict(Counter)
    for c in clips:
        if decision[c] is not None:
            votes[meta[c]][decision[c]] += 1
    learned = {r: cnt.most_common(1)[0][0] for r, cnt in votes.items()}

    clip_rot = {}
    for c in clips:
        clip_rot[c] = decision[c] if decision[c] is not None else learned.get(meta[c], 0)

    corrected = 0
    for seg in plan.get("segments", []):
        xrot = clip_rot.get(seg["clip"], 0)
        seg["xrot"] = xrot
        if xrot:
            corrected += 1
    if verbose:
        nclips = sum(1 for c in clips if clip_rot[c])
        print(f"      orientation : {corrected} plans redressés "
              f"({nclips}/{len(clips)} clips), carte apprise={learned or '∅'}")
    return corrected
