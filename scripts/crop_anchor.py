"""Calcule, pour chaque segment d'un plan, l'ancre verticale du sujet (crop_y).

But : en sortie paysage, les rushes verticaux sont recadrés (cover). Plutôt
qu'un offset fixe qui coupe les têtes, on détecte le visage (ou, à défaut, la
zone la plus nette/contrastée) et on stocke sa position verticale `crop_y`
(fraction 0..1 dans l'image SOURCE redressée). `grade.build_segment_filter`
s'en sert pour caler le sujet dans le tiers haut du cadre.

Usage : python -m scripts.crop_anchor plan_h.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

from beatcut.ffmpeg_utils import probe
from beatcut.scenes import _face_detector, _upright


def _interest_anchor(gs) -> float:
    """Position verticale (0..1) de la zone la plus « riche » (gradient).

    Sans visage, on cale le recadrage sur la bande la plus détaillée de l'image
    (sujet, horizon) plutôt que sur un offset fixe — ça évite de couper un sujet
    placé en bas du cadre. On borne à [0.32, 0.68] pour rester raisonnable.
    """
    gx = cv2.Sobel(gs, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gs, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    row = mag.mean(axis=1)
    row = cv2.GaussianBlur(row.reshape(-1, 1), (1, 9), 0).ravel()
    tot = float(row.sum())
    if tot <= 1e-6:
        return 0.45
    ys = np.arange(len(row), dtype="float")
    com = float((row * ys).sum() / tot) / max(len(row) - 1, 1)
    return min(max(com, 0.32), 0.68)


def _anchor_for_frame(fr) -> float | None:
    """Renvoie la position verticale (0..1) du sujet, ou None si trame illisible."""
    h, w = fr.shape[:2]
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    gs = cv2.resize(g, (320, int(320 * h / w))) if w else g
    try:
        fc = _face_detector().detectMultiScale(gs, 1.2, 4, minSize=(24, 24))
    except Exception:
        fc = []
    if len(fc):
        fx, fy, fw, fh = max(fc, key=lambda r: r[2] * r[3])
        # centre du visage + un peu d'épaules -> on vise un poil sous le centre
        return float((fy + fh * 0.6) / gs.shape[0])
    return _interest_anchor(gs)


def anchor_for_segment(clip: Path, t_in: float, rot: int) -> float | None:
    cap = cv2.VideoCapture(str(clip))
    dur = probe(clip)["duration"]
    cands = []
    for dt in (0.15, 0.6, 1.2, 2.0):
        t = min(t_in + dt, max(0.0, dur - 0.05))
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, fr = cap.read()
        if not ok or fr is None:
            continue
        if rot:
            fr = _upright(fr, rot)
        a = _anchor_for_frame(fr)
        if a is not None:
            cands.append(a)
    cap.release()
    if cands:
        return round(float(np.median(cands)), 4)
    return None


def main() -> None:
    plan_path = Path(sys.argv[1] if len(sys.argv) > 1 else "plan_h.json")
    plan = json.loads(plan_path.read_text())
    rot_cache: dict[str, int] = {}
    n_face = 0
    for i, seg in enumerate(plan["segments"]):
        clip = Path(seg["clip"])
        if not clip.exists():
            continue
        if str(clip) not in rot_cache:
            rot_cache[str(clip)] = int(probe(clip).get("rotation", 0)) % 360
        meta_rot = rot_cache[str(clip)]
        xrot = int(seg.get("xrot", 0)) % 360
        eff_rot = (meta_rot + xrot) % 360
        a = anchor_for_segment(clip, float(seg.get("in", 0.0)), eff_rot)
        if a is not None:
            seg["crop_y"] = a
            n_face += 1
        else:
            seg.pop("crop_y", None)
        print(f"  [{i + 1}/{len(plan['segments'])}] {clip.name} "
              f"in={seg.get('in', 0):.1f} rot={eff_rot} -> "
              f"crop_y={seg.get('crop_y', '—')}", flush=True)
    plan_path.write_text(json.dumps(plan, indent=1, ensure_ascii=False))
    print(f"\nVisage trouvé pour {n_face}/{len(plan['segments'])} plans. "
          f"Écrit dans {plan_path}.")


if __name__ == "__main__":
    main()
