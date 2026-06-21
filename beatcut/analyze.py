"""Étape ANALYZE : musique + scènes + métriques + scoring -> plan.json.

C'est l'orchestrateur. Il produit un plan.json riche et éditable, prêt pour
`render` (ou enchaîné automatiquement par la commande `auto`).
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .audio_rushes import audio_excitement
from .config import get_anthropic_client
from .dedup import dedupe
from .ffmpeg_utils import VIDEO_EXTS, extract_jpeg, probe
from .music import analyze_music
from .narrative import build_timeline
from .orient import annotate_orientation
from .scenes import local_keep, local_metrics, local_quality, split_into_shots
from .scoring import combine_quality, vision_score


def analyze(args) -> dict:
    if getattr(args, "portrait", False):      # 9:16 vertical (reel)
        args.width, args.height = 1080, 1920
    music, clips_dir = Path(args.music), Path(args.clips)
    if not music.exists():
        raise SystemExit(f"Musique introuvable : {music}")
    clips = sorted(p for p in clips_dir.iterdir() if p.suffix.lower() in VIDEO_EXTS)
    if not clips:
        raise SystemExit(f"Aucun rush dans {clips_dir}")

    print("1/5 — Musique : tempo, beats, énergie, sections…")
    mm = analyze_music(music)
    print(f"      {mm.tempo:.0f} BPM · {len(mm.beats)} beats · "
          f"{len(mm.sections)} sections · {len(mm.drops)} drops")

    print(f"2/5 — Découpe ({args.cut}) + métriques locales ({len(clips)} rushes)…")
    candidates = []
    for ci, clip in enumerate(clips, 1):
        info = probe(clip)
        rot = info.get("rotation", 0)
        # orientation d'affichage (en tenant compte de la rotation du téléphone)
        dw, dh = info.get("width", 0), info.get("height", 0)
        if rot % 180 == 90:
            dw, dh = dh, dw
        src_portrait = dh >= dw if (dw and dh) else False
        kept_here = 0
        shots = split_into_shots(clip, args.scene_threshold, args.min_shot,
                                 mode=args.cut, win=args.window)
        for (s, e) in shots:
            m = local_metrics(clip, s, e, rotation=rot)
            if m and local_keep(m, args.min_sharpness, args.min_motion):
                m.update(clip=str(clip), shot=[round(s, 3), round(e, 3)],
                         quality=local_quality(m), _rot=rot,
                         _portrait=src_portrait, _has_audio=info.get("has_audio", False))
                candidates.append(m)
                kept_here += 1
        print(f"      [{ci}/{len(clips)}] {clip.name} : "
              f"{kept_here}/{len(shots)} plans gardés", flush=True)
    print(f"      → {len(candidates)} plans exploitables")
    if not candidates:
        raise SystemExit("Rien ne passe le pré-filtre — assouplis "
                         "--min-sharpness/--min-motion.")

    print("3/5 — Déduplication perceptuelle…")
    candidates = dedupe(candidates, max_dist=args.dedup_dist)
    candidates.sort(key=lambda x: x["quality"], reverse=True)
    if args.scorer == "api":
        candidates = candidates[: args.max_api_shots]
    print(f"      {len(candidates)} plans uniques retenus")

    if not args.no_rush_audio:
        print("4/5 — Audio des rushes (pics d'émotion)…")
        for c in candidates:
            if c.get("_has_audio"):
                a = audio_excitement(Path(c["clip"]), *c["shot"])
                if a:
                    c["audio"] = a["score"]
                    if a["score"] > 0.5:          # recentre sur le pic sonore
                        c["best_t"] = a["peak_t"]
    else:
        print("4/5 — Audio des rushes : ignoré (--no-rush-audio)")

    portrait = bool(getattr(args, "portrait", False)) or args.height > args.width
    vhint = ""
    if portrait:
        vhint = ("\nIMPORTANT : le film final est VERTICAL 9:16. Les plans larges "
                 "(paysage) seront recadrés au centre pour remplir l'écran. "
                 "Mets keep=false si le plan ne fonctionne PAS une fois recadré "
                 "en vertical (sujet sur les côtés, action coupée).")

    print(f"5/5 — Notation ({args.scorer})…")
    scored = []
    tmp = Path(tempfile.mkdtemp(prefix="bc_frames_"))
    client = get_anthropic_client() if args.scorer == "api" else None
    for i, c in enumerate(candidates):
        if args.scorer == "api":
            s_sh, e_sh = c["shot"]
            frames = []
            for j, t in enumerate((c["best_t"], (s_sh + e_sh) / 2)):
                jpg = tmp / f"f{i}_{j}.jpg"
                if extract_jpeg(Path(c["clip"]), t, jpg):
                    frames.append(jpg)
            v = vision_score(client, args.model, frames, extra=vhint)
            if not v or not v.get("keep", False):
                continue
            c["moment"] = v.get("moment", "establishing")
            c["motion"] = v.get("motion", "slow")
            c["slowmo"] = bool(v.get("slowmo", False))
            c["hold"] = bool(v.get("hold", False))
            c["why"] = v.get("why", "")
            c["quality"] = combine_quality(v, c)
        else:
            is_static = float(c.get("motion", 99)) < 2.0   # motion encore numérique
            c["moment"] = "establishing"
            c["slowmo"] = c.get("faces", 0) >= 1 and is_static
            c["hold"] = c.get("faces", 0) >= 1
            c["quality"] = local_quality(c)                 # utilise motion numérique
            c["motion"] = "static" if is_static else "slow"  # puis label pour la timeline
        if c.get("audio", 0) > 0.6:               # bonus instant fort à l'oreille
            c["quality"] = round(min(c["quality"] + 0.6, 10.0), 3)
        scored.append(c)
        if (i + 1) % 10 == 0:
            print(f"      {i + 1}/{len(candidates)}…")
    print(f"      {len(scored)} plans retenus")
    if not scored:
        raise SystemExit("Aucun plan retenu par la notation.")

    print("→ Ordre narratif + pacing calé sur la musique…")
    segments = build_timeline(mm, scored, args.min_beats, args.max_beats,
                              loop_fill=not args.no_loop_fill)

    plan = {
        "music": str(music), "fps": args.fps,
        "resolution": [args.width, args.height], "look": args.look,
        "_tempo": mm.tempo, "_sections": mm.sections, "_drops": mm.drops,
        "_beats": mm.beats, "_downbeats": mm.downbeats, "segments": segments,
    }

    # orientation par plan (métadonnées de rotation parfois fausses / tel. tourné)
    print("→ Orientation des plans (redressement auto)…")
    annotate_orientation(plan)

    Path(args.plan).write_text(json.dumps(plan, indent=2, ensure_ascii=False))
    print(f"\nPlan écrit dans {args.plan} ({len(segments)} plans montés).")
    return plan
