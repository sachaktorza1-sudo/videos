"""Affiche la timeline d'un plan (mapping timecode -> segment), comme au rendu.

Reproduit la logique de render.render : durée d'un segment = beats[cur+nb]-beats[cur],
insertion d'un carton-titre (3.4 s) après le plan n° `--title-after`.

Usage : python -m scripts.timeline_map plan3_h.json --title-after 1
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def fmt(t: float) -> str:
    m = int(t // 60)
    s = t - m * 60
    return f"{m}:{s:05.2f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--title-after", type=int, default=1)
    ap.add_argument("--title-dur", type=float, default=3.4)
    args = ap.parse_args()

    plan = json.loads(Path(args.plan).read_text())
    beats = plan["_beats"]
    segs = plan["segments"]
    cur = 0
    t = 0.0
    for n, seg in enumerate(segs):
        nb = int(seg.get("beats", 2))
        if cur + nb >= len(beats):
            print(f"  (stop: plus assez de beats à seg {n})")
            break
        out_dur = beats[cur + nb] - beats[cur]
        cur += nb
        if out_dur <= 0.05:
            continue
        # carton-titre inséré APRÈS le plan title_after (décale tout ce qui suit
        # d'un offset CONSTANT, pas cumulatif)
        offset = args.title_dur if (args.title_after and n >= args.title_after) else 0.0
        start = t + offset
        end = start + out_dur
        clip = Path(seg["clip"]).name
        print(f"[{n:2d}] {fmt(start)} -> {fmt(end)}  ({out_dur:4.1f}s)  "
              f"{clip} in={seg.get('in', 0):6.1f} sp={seg.get('speed', 1)} "
              f"xrot={seg.get('xrot', 0)} crop_y={seg.get('crop_y', '-')} "
              f"mom={seg.get('_moment')} :: {(seg.get('_why') or '')[:70]}")
        t += out_dur


if __name__ == "__main__":
    main()
