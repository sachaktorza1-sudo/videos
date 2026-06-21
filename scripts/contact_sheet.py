"""Génère des planches-contacts (grilles d'images) des rushes pour repérer
visuellement des moments (lancer de bouquet, câlins, grand-mère, famille…).

Usage : python -m scripts.contact_sheet IMG_7272 IMG_7283 ...   (sans extension)
        python -m scripts.contact_sheet --all
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import cv2
import numpy as np

from beatcut.ffmpeg_utils import probe
from beatcut.scenes import _upright

RUSHES = Path("rushes")
OUT = Path("_frames")
TILE_W = int(os.environ.get("CS_W", "360"))
N_PER_CLIP = int(os.environ.get("CS_N", "4"))
COLS = int(os.environ.get("CS_COLS", "8"))


def grab(clip: Path, fracs):
    info = probe(clip)
    dur = float(info.get("duration", 0)) or 1.0
    rot = int(info.get("rotation", 0)) % 360
    cap = cv2.VideoCapture(str(clip))
    out = []
    for fr in fracs:
        t = dur * fr
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok or frame is None:
            out.append((t, None))
            continue
        frame = _upright(frame, rot)
        h, w = frame.shape[:2]
        nh = int(TILE_W * h / w)
        frame = cv2.resize(frame, (TILE_W, nh))
        label = f"{clip.stem} {t:.0f}s"
        cv2.rectangle(frame, (0, 0), (TILE_W, 22), (0, 0, 0), -1)
        cv2.putText(frame, label, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                    (0, 255, 255), 1, cv2.LINE_AA)
        out.append((t, frame))
    cap.release()
    return out


def main() -> None:
    OUT.mkdir(exist_ok=True)
    args = sys.argv[1:]
    if args == ["--all"] or not args:
        clips = sorted(RUSHES.glob("IMG_*.MOV"))
    else:
        clips = [RUSHES / f"{a}.MOV" for a in args]
    fracs = [(i + 0.5) / N_PER_CLIP for i in range(N_PER_CLIP)]
    tiles = []
    for c in clips:
        if not c.exists():
            continue
        for t, fr in grab(c, fracs):
            if fr is None:
                fr = np.zeros((TILE_W * 9 // 16, TILE_W, 3), np.uint8)
            # uniformise hauteur tuile
            tiles.append(fr)
    # hauteur commune = max
    th = max(f.shape[0] for f in tiles)
    norm = []
    for f in tiles:
        pad = np.zeros((th, TILE_W, 3), np.uint8)
        pad[: f.shape[0]] = f
        norm.append(pad)
    rows = []
    for i in range(0, len(norm), COLS):
        chunk = norm[i:i + COLS]
        while len(chunk) < COLS:
            chunk.append(np.zeros((th, TILE_W, 3), np.uint8))
        rows.append(np.hstack(chunk))
    sheet = np.vstack(rows)
    prefix = os.environ.get("CS_PREFIX", "sheet")
    # découpe en plusieurs PNG si trop haut (max ~16 lignes par image)
    max_h = th * int(os.environ.get("CS_ROWS", "6"))
    n = 0
    y = 0
    while y < sheet.shape[0]:
        part = sheet[y:y + max_h]
        p = OUT / f"{prefix}_{n}.png"
        cv2.imwrite(str(p), part)
        print(f"écrit {p} ({part.shape[1]}x{part.shape[0]})")
        y += max_h
        n += 1


if __name__ == "__main__":
    main()
