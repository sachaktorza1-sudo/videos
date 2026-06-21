"""Découpage en plans (PySceneDetect) + métriques locales riches (gratuit, sans IA).

Les métriques servent à : (1) jeter les plans techniquement ratés avant tout appel
IA (donc moins cher), (2) nourrir le scoring/ordre, (3) repérer le meilleur instant.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

from .ffmpeg_utils import probe


def _windows(d: float, win: float, min_shot: float, max_windows: int) -> List[tuple]:
    """Fenêtres de longueur ~win réparties sur toute la durée d (nombre borné)."""
    if d <= win:
        return [(0.0, round(d, 3))] if d >= min_shot else []
    n = min(int(d // win), max_windows)
    n = max(n, 1)
    step = d / n
    out = []
    for i in range(n):
        s = i * step
        e = min(s + win, d)
        if e - s >= min_shot:
            out.append((round(s, 3), round(e, 3)))
    return out


def split_into_shots(clip: Path, threshold: float, min_shot: float,
                     mode: str = "window", win: float = 5.0,
                     max_windows: int = 20) -> List[tuple]:
    """Liste de (début, fin) en secondes pour chaque plan candidat du rush.

    mode="window" (défaut) : fenêtres régulières — rapide, idéal pour des rushes
        de téléphone (souvent un seul plan continu) et la 4K (pas de décodage total).
    mode="scene" : détection de coupes par PySceneDetect (plus fin, mais lent en 4K).
    """
    d = probe(clip)["duration"]
    if d <= 0:
        return []
    if mode == "scene":
        try:
            from scenedetect import detect, ContentDetector
            scenes = detect(str(clip), ContentDetector(threshold=threshold))
            out = [(s.get_seconds(), e.get_seconds()) for s, e in scenes]
            out = [(s, e) for (s, e) in out if e - s >= min_shot]
            if out:
                return out
        except Exception as ex:  # noqa: BLE001
            sys.stderr.write(f"  [info] {clip.name}: scenedetect indispo ({ex}).\n")
    return _windows(d, win, min_shot, max_windows)


_FACE = None


def _face_detector():
    global _FACE
    if _FACE is None:
        import cv2
        path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        _FACE = cv2.CascadeClassifier(path)
    return _FACE


def _colorfulness(bgr) -> float:
    """Métrique de colorfulness (Hasler & Süsstrunk)."""
    import numpy as np
    b, g, r = bgr[..., 0].astype("float"), bgr[..., 1].astype("float"), bgr[..., 2].astype("float")
    rg = r - g
    yb = 0.5 * (r + g) - b
    return float(np.sqrt(rg.std() ** 2 + yb.std() ** 2)
                 + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))


def _upright(fr, rotation: int):
    """Applique la rotation des métadonnées (OpenCV ne le fait pas tout seul)."""
    import cv2
    r = rotation % 360
    if r == 90:
        return cv2.rotate(fr, cv2.ROTATE_90_CLOCKWISE)
    if r == 180:
        return cv2.rotate(fr, cv2.ROTATE_180)
    if r == 270:
        return cv2.rotate(fr, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return fr


def local_metrics(clip: Path, start: float, end: float, n: int = 5,
                  rotation: int = 0) -> Optional[dict]:
    """Échantillonne n images : netteté, expo, contraste, mouvement, visages, compo."""
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(clip))
    ts = [start + (end - start) * (i + 0.5) / n for i in range(n)]
    sharp, bright, contrast, color, mot = [], [], [], [], []
    faces_max, face_area_max, face_center = 0, 0.0, 0.5
    prev = None
    best_t, best_score = start, -1.0

    for t in ts:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if not ok or fr is None:
            continue
        if rotation:
            fr = _upright(fr, rotation)
        h, w = fr.shape[:2]
        g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        s = float(cv2.Laplacian(g, cv2.CV_64F).var())
        sharp.append(s)
        bright.append(float(g.mean()))
        contrast.append(float(g.std()))
        small = cv2.resize(fr, (160, 90))
        color.append(_colorfulness(small))
        m = 0.0
        if prev is not None and prev.shape == g.shape:
            m = float(np.abs(g.astype(int) - prev.astype(int)).mean())
            mot.append(m)
        prev = g

        # visages (sur image réduite pour la vitesse)
        gs = cv2.resize(g, (320, int(320 * h / w))) if w else g
        try:
            fc = _face_detector().detectMultiScale(gs, 1.2, 4, minSize=(24, 24))
        except Exception:  # noqa: BLE001
            fc = []
        if len(fc):
            faces_max = max(faces_max, len(fc))
            fx, fy, fw, fh = max(fc, key=lambda r: r[2] * r[3])
            area = (fw * fh) / float(gs.shape[0] * gs.shape[1])
            if area > face_area_max:
                face_area_max = area
                face_center = (fx + fw / 2) / gs.shape[1]

        # "meilleur instant" : net, contrasté, mouvement modéré, visage bonus
        score = s * (1 + 0.6 * (len(fc) > 0)) / (1 + 0.04 * m)
        if score > best_score:
            best_score, best_t = score, t

    cap.release()
    if not sharp:
        return None
    return {
        "sharpness": round(float(np.median(sharp)), 1),
        "brightness": round(float(np.median(bright)), 1),
        "contrast": round(float(np.median(contrast)), 1),
        "colorfulness": round(float(np.median(color)) if color else 0.0, 1),
        "motion": round(float(np.median(mot)) if mot else 0.0, 2),
        "faces": int(faces_max),
        "face_area": round(float(face_area_max), 4),
        "face_center": round(float(face_center), 3),
        "best_t": round(float(best_t), 3),
    }


def local_keep(m: dict, min_sharpness: float, min_motion: float) -> bool:
    """True si le plan passe le tri technique (sinon flou / mal exposé / figé)."""
    if m["sharpness"] < min_sharpness:
        return False
    if not (22 <= m["brightness"] <= 238):
        return False
    if m["contrast"] < 12:           # image plate / écran noir
        return False
    # un plan avec visage net peut être quasi immobile : on tolère
    if m["motion"] < min_motion and m["faces"] == 0:
        return False
    return True


def local_quality(m: dict) -> float:
    """Note 0..10 purement locale (utilisée par --scorer local)."""
    sharp = min(m["sharpness"], 1500) / 1500
    expo = 1 - min(abs(m["brightness"] - 128) / 128, 1)
    contrast = min(m["contrast"] / 70, 1)
    motion = 1 - min(abs(float(m["motion"]) - 8) / 12, 1)
    face = min(m["faces"], 3) / 3 * 0.5 + min(m["face_area"] * 4, 1) * 0.5
    q = 3.2 * sharp + 1.6 * expo + 1.4 * contrast + 1.3 * motion + 2.5 * face
    return round(min(q, 10.0), 3)
