"""Mesure la durée RÉELLE de chaque plan rendu (pour un mapping timecode exact).

On reproduit le timing EXACT de render.render (mêmes -ss/-t/setpts/fps) mais en
sortie minuscule sans étalonnage (la durée ne dépend que du trim/vitesse/fps).
On probe ensuite la durée de chaque petit clip -> timeline fidèle.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from beatcut.ffmpeg_utils import ffmpeg_bin, probe
from beatcut.grade import build_segment_filter

plan_path = Path(sys.argv[1] if len(sys.argv) > 1 else "plan3_h.bak.json")
TITLE_AFTER = 1
TITLE_DUR = 3.4
MW, MH = 192, 108   # petite résolution, mais MÊME graphe (zoompan/fps) => durée fidèle

plan = json.loads(plan_path.read_text())
beats = plan["_beats"]
segs = plan["segments"]
work = Path(tempfile.mkdtemp(prefix="bc_meas_"))
fps = int(plan.get("fps", 24))

cur = 0
durs = []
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
    clip = Path(seg["clip"])
    start = float(seg.get("in", 0.0))
    cinfo = probe(clip)
    avail = cinfo["duration"] - start
    if avail < src_span - 0.05:
        start = max(0.0, start - (src_span - avail))
    xrot = int(seg.get("xrot", 0)) % 360
    graph, label = build_segment_filter(seg, plan.get("look", "bw-film"), MW, MH,
                                        fps, out_dur, True, True, "cover",
                                        rotation=xrot)
    out = work / f"s{n}.mp4"
    cmd = [ffmpeg_bin(), "-y", "-ss", f"{start:.4f}", "-t", f"{src_span+0.3:.4f}",
           "-i", str(clip), "-an", "-filter_complex", graph, "-map", f"[{label}]",
           "-t", f"{out_dur:.4f}", "-c:v", "libx264", "-preset", "ultrafast", str(out)]
    subprocess.run(cmd, capture_output=True)
    d = probe(out)["duration"]
    durs.append((n, out_dur, d, seg))
    rendered += 1

def fmt(t):
    return f"{int(t//60)}:{t-int(t//60)*60:05.2f}"

t = 0.0
print(f"{'idx':>3} {'start':>7} {'end':>7} {'real':>5}/{'th':<5} clip")
tl = []
for i, (n, od, d, seg) in enumerate(durs):
    off = TITLE_DUR if i >= TITLE_AFTER else 0.0
    st = t + off
    en = st + d
    tl.append((n, st, en, seg))
    print(f"{n:3d} {fmt(st):>7} {fmt(en):>7} {d:4.1f}/{od:4.1f} {Path(seg['clip']).name} mom={seg.get('_moment')}")
    t += d
print(f"\nTotal body {fmt(t)} (+title {TITLE_DUR}) -> film ~{fmt(t+TITLE_DUR)}")

targets = {"0:24":24,"0:28":28,"0:41":41,"0:51":51,"1:39":99,"2:02":122,"2:12":132,"2:20":140,"2:43":163}
print("\n=== MAPPING ===")
for label, T in targets.items():
    for n, st, en, seg in tl:
        if st <= T < en:
            print(f"USER {label:5} -> seg[{n}] {Path(seg['clip']).name} mom={seg.get('_moment')} :: {(seg.get('_why') or '')[:55]}")
            break

import shutil
shutil.rmtree(work, ignore_errors=True)
