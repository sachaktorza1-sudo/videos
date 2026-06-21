"""Déduplication perceptuelle : on évite deux plans quasi identiques à la suite.

aHash (average hash) 8x8 sur l'image du meilleur instant + distance de Hamming.
On garde, parmi les quasi-doublons, celui de meilleure qualité.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional


def ahash(clip: Path, t: float, rotation: int = 0) -> Optional[int]:
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(clip))
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
    ok, fr = cap.read()
    cap.release()
    if not ok or fr is None:
        return None
    if rotation % 360:
        from .scenes import _upright
        fr = _upright(fr, rotation)
    g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (8, 8), interpolation=cv2.INTER_AREA)
    bits = (g > g.mean()).flatten()
    h = 0
    for b in bits:
        h = (h << 1) | int(b)
    return h


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def dedupe(candidates: List[dict], max_dist: int = 6) -> List[dict]:
    """Calcule les hash et retire les quasi-doublons (garde la meilleure qualité).

    `candidates` doivent avoir : clip, best_t, quality. Renvoie la liste filtrée.
    """
    for c in candidates:
        if "phash" not in c:
            c["phash"] = ahash(Path(c["clip"]), c.get("best_t", 0.0),
                               c.get("_rot", 0))

    kept: List[dict] = []
    for c in sorted(candidates, key=lambda x: x.get("quality", 0), reverse=True):
        h = c.get("phash")
        if h is None:
            kept.append(c)
            continue
        dup = any(k.get("phash") is not None and hamming(h, k["phash"]) <= max_dist
                  for k in kept)
        if not dup:
            kept.append(c)
    return kept
