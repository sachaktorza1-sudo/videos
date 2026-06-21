"""Timeline FIDÈLE au rendu (render.render), avec troncature source.

render trime chaque plan à src_span = out_dur*speed depuis `in`. Si le rush n'a
pas assez de matière, `in` recule ; s'il manque encore, le plan rendu est PLUS
COURT que out_dur. On reproduit exactement ce calcul pour mapper timecode->plan.

Usage : python -m scripts.timeline_real plan3_h.bak.json --title-after 1
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from beatcut.ffmpeg_utils import probe


def fmt(t: float) -> str:
    return f"{int(t // 60)}:{t - int(t // 60) * 60:05.2f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--title-after", type=int, default=1)
    ap.add_argument("--title-dur", type=float, default=3.4)
    args = ap.parse_args()

    plan = json.loads(Path(args.plan).read_text())
    beats = plan["_beats"]
    segs = plan["segments"]
    durs: dict = {}

    cur = 0
    t = 0.0
    rendered = 0
    for n, seg in enumerate(segs):
        nb = int(seg.get("beats", 2))
        if cur + nb >= len(beats):
            break
        out_dur = beats[cur + nb] - beats[cur]
        cur += nb
        if out_dur <= 0.05:
            continue
        speed = float(seg.get("speed", 1.0) or 1.0)
        src_span = out_dur * speed
        clip = seg["clip"]
        if clip not in durs:
            durs[clip] = float(probe(clip)["duration"])
        cdur = durs[clip]
        start = float(seg.get("in", 0.0))
        avail = cdur - start
        if avail < src_span - 0.05:
            start = max(0.0, start - (src_span - avail))
        real_src = cdur - start
        actual = min(out_dur, real_src / max(speed, 1e-6))
        if actual <= 0.05:
            continue
        offset = args.title_dur if (args.title_after and rendered >= args.title_after) else 0.0
        start_tc = t + offset
        trunc = " TRUNC" if actual < out_dur - 0.1 else ""
        print(f"[{n:2d}] {fmt(start_tc)}->{fmt(start_tc + actual)} ({actual:4.1f}s/{out_dur:4.1f}){trunc}"
              f"  {Path(clip).name} in={seg.get('in', 0):6.1f} sp={speed} "
              f"mom={seg.get('_moment')}")
        t += actual
        rendered += 1
    print(f"\nTotal body ~{fmt(t)}  (rendered {rendered} plans)")


if __name__ == "__main__":
    main()
