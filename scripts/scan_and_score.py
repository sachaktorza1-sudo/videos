"""Gros tour sur TOUS les rushes : découpe dense + métriques + IA de vision.

Contrairement à `beatcut analyze` (qui ne garde QUE les plans montés), ce script
PERSISTE l'intégralité du vivier de plans notés dans `shots_scored.json`. On peut
ensuite reconstruire le montage autant de fois qu'on veut (sans rappeler l'IA) :
c'est ce qui permet d'éviter les répétitions et d'aller chercher plus de contenu
(scènes restées sur le carreau au premier montage).

Usage :
  python -m scripts.scan_and_score --clips rushes --out shots_scored.json \
      --window 5 --max-windows 24 --max-api-shots 240
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from beatcut.config import DEFAULT_MODEL, get_anthropic_client
from beatcut.dedup import dedupe
from beatcut.ffmpeg_utils import VIDEO_EXTS, extract_jpeg, probe
from beatcut.scenes import local_keep, local_metrics, local_quality, split_into_shots
from beatcut.scoring import combine_quality, vision_score


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", default="rushes")
    ap.add_argument("--out", default="shots_scored.json")
    ap.add_argument("--window", type=float, default=5.0)
    ap.add_argument("--max-windows", type=int, default=24)
    ap.add_argument("--min-shot", type=float, default=1.0)
    ap.add_argument("--min-sharpness", type=float, default=70.0)
    ap.add_argument("--min-motion", type=float, default=0.8)
    ap.add_argument("--dedup-dist", type=int, default=6)
    ap.add_argument("--max-api-shots", type=int, default=240)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--scorer", choices=["api", "local"], default="api")
    args = ap.parse_args()

    clips_dir = Path(args.clips)
    clips = sorted(p for p in clips_dir.iterdir() if p.suffix.lower() in VIDEO_EXTS)
    if not clips:
        raise SystemExit(f"Aucun rush dans {clips_dir}")
    print(f"Scan de {len(clips)} rushes (fenêtres ~{args.window}s, "
          f"max {args.max_windows}/clip)…", flush=True)

    candidates = []
    for ci, clip in enumerate(clips, 1):
        info = probe(clip)
        rot = int(info.get("rotation", 0)) % 360
        dw, dh = info.get("width", 0), info.get("height", 0)
        if rot % 180 == 90:
            dw, dh = dh, dw
        src_portrait = dh >= dw if (dw and dh) else False
        shots = split_into_shots(clip, 27.0, args.min_shot, mode="window",
                                 win=args.window, max_windows=args.max_windows)
        kept = 0
        for (s, e) in shots:
            m = local_metrics(clip, s, e, rotation=rot)
            if m and local_keep(m, args.min_sharpness, args.min_motion):
                m.update(clip=str(clip), shot=[round(s, 3), round(e, 3)],
                         quality=local_quality(m), _rot=rot,
                         _portrait=src_portrait,
                         _has_audio=info.get("has_audio", False))
                candidates.append(m)
                kept += 1
        print(f"  [{ci}/{len(clips)}] {clip.name} : {kept}/{len(shots)} plans nets",
              flush=True)
    print(f"  → {len(candidates)} plans bruts", flush=True)

    print("Déduplication perceptuelle…", flush=True)
    candidates = dedupe(candidates, max_dist=args.dedup_dist)
    candidates.sort(key=lambda x: x["quality"], reverse=True)
    if args.scorer == "api":
        candidates = candidates[: args.max_api_shots]
    print(f"  → {len(candidates)} plans uniques à noter", flush=True)

    out_path = Path(args.out)
    tmp = Path(tempfile.mkdtemp(prefix="bc_score_"))
    client = get_anthropic_client() if args.scorer == "api" else None
    scored = []
    for i, c in enumerate(candidates):
        if args.scorer == "api":
            s_sh, e_sh = c["shot"]
            frames = []
            for j, t in enumerate((c.get("best_t", (s_sh + e_sh) / 2),
                                   (s_sh + e_sh) / 2)):
                jpg = tmp / f"f{i}_{j}.jpg"
                if extract_jpeg(Path(c["clip"]), t, jpg):
                    frames.append(jpg)
            v = vision_score(client, args.model, frames)
            if not v or not v.get("keep", False):
                continue
            c["moment"] = v.get("moment", "establishing")
            c["motion"] = v.get("motion", "slow")
            c["slowmo"] = bool(v.get("slowmo", False))
            c["hold"] = bool(v.get("hold", False))
            c["why"] = v.get("why", "")
            c["emotion"] = v.get("emotion", 0)
            c["composition"] = v.get("composition", 0)
            c["subjects"] = v.get("subjects", 0)
            c["quality"] = combine_quality(v, c)
        else:
            is_static = float(c.get("motion", 99)) < 2.0
            c["moment"] = "establishing"
            c["slowmo"] = c.get("faces", 0) >= 1 and is_static
            c["hold"] = c.get("faces", 0) >= 1
            c["why"] = ""
            c["motion"] = "static" if is_static else "slow"
        c.pop("phash", None)
        scored.append(c)
        if (i + 1) % 10 == 0:
            print(f"      noté {i + 1}/{len(candidates)} "
                  f"(gardés {len(scored)})…", flush=True)
            out_path.write_text(json.dumps(scored, ensure_ascii=False, indent=1))

    out_path.write_text(json.dumps(scored, ensure_ascii=False, indent=1))
    print(f"\n{len(scored)} plans notés -> {out_path}", flush=True)


if __name__ == "__main__":
    main()
