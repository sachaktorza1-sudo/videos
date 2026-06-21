"""Construit un montage SANS répétition à partir de `shots_scored.json`.

Règles voulues :
- on ne repasse jamais deux fois le même plan/scène ; on privilégie un plan
  DIFFÉRENT par clip (variété maximale), puis, si la musique n'est pas remplie,
  on pioche d'autres MOMENTS distincts du même clip (écart de temps suffisant) ;
- exception : le plan « sortie de l'église/mairie » est placé en OUVERTURE
  (teaser) puis réapparaît à sa place naturelle (la sortie, vers la fin) ;
- juste après le plan d'ouverture, le rendu insère un carton-titre.

Sortie : plan2.json (vertical 1080x1920) + plan2_h.json (paysage 1920x1080).
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import List, Optional

from beatcut.music import analyze_music, beats_for_energy
from beatcut.narrative import _apply_transitions, _near_drop, _section_at
from beatcut.orient import annotate_orientation
from beatcut.scoring import NARRATIVE_ORDER, PEAK_MOMENTS

RANK = {m: i for i, m in enumerate(NARRATIVE_ORDER)}

# mots-clés qui trahissent une "sortie" (église / mairie / haie d'honneur…)
EXIT_KW = ["sortie", "sortent", "sort de", "sortant", "église", "eglise",
           "church", "mairie", "perron", "escalier", "marche", "applaud",
           "confett", "riz", "pétale", "petale", "haie d'honneur", "haie",
           "jet de", "bulles", "félicit", "felicit", "acclam", "foule",
           "cortège", "cortege", "descend"]


def _key(c: dict) -> tuple:
    s, e = c.get("shot", [0.0, 0.0])
    return (c["clip"], round(float(s), 2), round(float(e), 2))


def find_opening(shots: List[dict]) -> Optional[dict]:
    """Repère le meilleur plan de 'sortie' pour l'ouverture (+ debug)."""
    scored = []
    for c in shots:
        why = (c.get("why") or "").lower()
        kw = sum(1 for k in EXIT_KW if k in why)
        moment = c.get("moment", "")
        s = kw * 3.0
        if moment == "exit":
            s += 5.0
        if moment in ("group", "arrival"):
            s += 1.0
        if int(c.get("subjects", 0) or 0) >= 2:
            s += 1.5
        s += 0.3 * float(c.get("quality", 0))
        if s > 0:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    print("Candidats 'sortie/ouverture' (top 10) :")
    for s, c in scored[:10]:
        print(f"  [{s:4.1f}] {Path(c['clip']).name} @{c['shot'][0]:.0f}s "
              f"moment={c.get('moment')} subj={c.get('subjects')} "
              f"q={c.get('quality')} — {c.get('why', '')[:90]}")
    return scored[0][1] if scored else None


def _make_segment(c: dict, music, i: int, min_beats: int, max_beats: int,
                  n: int, base: float = 0.0, force_slow: bool = False) -> Optional[dict]:
    beats, energy, downbeats = music.beats, music.energy, \
        set(round(d, 4) for d in music.downbeats)
    if i + 1 >= n:
        return None
    e = energy[i] if i < len(energy) else 0.5
    moment = c.get("moment", "establishing")
    label = _section_at(music.sections, beats[i]).get("label", "build")
    hold = bool(c.get("hold")) or moment in PEAK_MOMENTS or force_slow
    # ralenti cinématique : sur les plans « héros » (force_slow), quelle que soit
    # la section ; sinon comportement classique (ralenti hors drop).
    speed = 0.5 if (force_slow or (c.get("slowmo")
                    and label in ("intro", "calm", "build"))) else 1.0

    if base <= 0:
        nb = beats_for_energy(e, min_beats, max_beats)
        if label in ("intro", "calm", "outro"):
            nb = max(nb, max_beats - 1)
        if label == "drop":
            nb = min(nb, min_beats + 1)
    else:
        # durée calée sur la TAILLE du vivier (pour tout caser sur la chanson),
        # modulée par la section : drop = plus court, intro/calme = plus tenu.
        factor = {"drop": 0.78, "build": 1.0, "calm": 1.35,
                  "intro": 1.45, "outro": 1.3}.get(label, 1.0)
        factor *= 0.85 + 0.5 * float(e)         # un peu d'énergie -> coupe + courte/longue
        nb = int(round(base * factor))
    if hold:
        nb = max(nb, min(max_beats, nb + 2))
    if force_slow:
        nb = max(nb, 4)            # assez long pour que le ralenti se lise
    nb = max(min_beats, min(nb, n - 1 - i, max_beats))
    if i + nb + 1 < n and round(beats[i + nb], 4) not in downbeats \
            and round(beats[i + nb + 1], 4) in downbeats and nb + 1 <= max_beats:
        nb += 1

    s_sh, e_sh = c.get("shot", [0.0, beats[i + nb] - beats[i]])
    max_dur = max(0.0, (e_sh - s_sh)) / max(speed, 1e-6)
    while nb > min_beats and (beats[i + nb] - beats[i]) > max_dur:
        nb -= 1
    dur = beats[i + nb] - beats[i]
    best = c.get("best_t", (s_sh + e_sh) / 2)
    src_span = dur * speed
    in_pt = max(s_sh, min(best - src_span / 2, max(s_sh, e_sh - src_span)))
    zoom = 0.0
    if hold or c.get("motion") == "static" or label in ("intro", "calm"):
        zoom = 0.06 if hold else 0.04
    seg = {
        "clip": c["clip"], "in": round(max(0.0, in_pt), 3), "beats": nb,
        "speed": speed, "zoom": zoom, "fade_in": 0.0, "fade_out": 0.0,
        "face_center": c.get("face_center", 0.5),
        "_moment": moment, "_section": label,
        "_quality": c.get("quality", 0), "_why": c.get("why", ""),
        "_on_drop": _near_drop(beats[i], music.drops, dur), "_nb": nb,
    }
    return seg


def build_unique_timeline(music, shots: List[dict], opening: Optional[dict],
                          min_beats: int, max_beats: int) -> List[dict]:
    """Chaque plan/scène une seule fois. Le plan de sortie (opening) ouvre le
    film (teaser depuis le noir) puis le clôt (bookend) — la seule répétition
    autorisée. On consomme TOUT le vivier unique, dans l'ordre narratif."""
    n = len(music.beats)
    # Réordonnancement narratif. Quelques moments sont recalés pour rester dans
    # leur bloc visuel : la DANSE/fête sur la terrasse va avec l'apéritif
    # (preparation), la photo de GROUPE juste après la cérémonie — sinon, classés
    # tout à la fin, ils tombaient hors budget et disparaissaient du film.
    ORDER_OVERRIDE = {"dance": 3.5, "party": 3.6, "group": 4.5}

    def _rank(c: dict) -> float:
        m = c.get("moment", "establishing")
        return ORDER_OVERRIDE.get(m, RANK.get(m, 99))

    ordered = sorted(shots, key=lambda c: (_rank(c), -c.get("quality", 0)))
    opening_key = _key(opening) if opening is not None else None
    pool = [c for c in ordered if _key(c) != opening_key]   # corps : sans l'ouverture

    # On plafonne les moments « abondants et répétitifs » (arrivées, apéritif…)
    # en gardant les meilleurs : le film reste varié, nerveux, et surtout le
    # budget musical laisse de la place au climax (cérémonie, baiser, émotion).
    CAPS = {"arrival": 9, "preparation": 7, "establishing": 5, "detail": 1,
            "ceremony": 8, "group": 7, "emotion": 8, "exit": 0}
    seen: dict = {}
    capped = []
    for c in pool:                       # pool déjà trié rang puis qualité ↓
        m = c.get("moment", "establishing")
        if m in CAPS:
            if seen.get(m, 0) >= CAPS[m]:
                continue
            seen[m] = seen.get(m, 0) + 1
        capped.append(c)
    dropped = len(pool) - len(capped)
    pool = capped
    print(f"Plafonnage : {dropped} plans répétitifs écartés, {len(pool)} gardés.")

    # plans « héros » qui passeront au RALENTI cinématique :
    # baiser + danse (toujours), la lettre, et les plus belles émotions.
    slow_keys = {_key(c) for c in shots if c.get("moment") in ("kiss", "dance")}
    emo = sorted([c for c in shots if c.get("moment") in ("emotion", "vows")],
                 key=lambda c: -c.get("quality", 0))
    slow_keys |= {_key(c) for c in emo[:3]}
    for c in shots:
        if c["clip"].endswith("IMG_7309.MOV"):   # lecture de la lettre
            slow_keys.add(_key(c))
    print(f"Ralenti cinématique : {len(slow_keys)} plans héros.")

    # durée de base par plan : on répartit toute la chanson sur TOUT le vivier
    # (+ ouverture + clôture) pour que CHAQUE scène (baiser, lettre, fête, sortie)
    # passe une fois, sans rien tronquer.
    n_segments = len(pool) + (2 if opening is not None else 0)
    # ~15 % de marge : les plans « héros » (ralenti/hold) durent plus que la base ;
    # sans cette marge le budget musical s'épuise et le climax (émotion, lettre)
    # tombe à la trappe.
    base = max(float(min_beats), 0.85 * (n - 2) / max(n_segments, 1))

    segments: List[dict] = []
    i = 0
    last_clip = None

    # 1) OUVERTURE (teaser) : les mariés sortent — depuis le noir, vers le titre.
    # Révélation au ralenti pour une intro stylée.
    if opening is not None:
        seg = _make_segment(opening, music, i, min_beats, max_beats, n, base,
                            force_slow=True)
        if seg:
            seg["zoom"] = max(seg["zoom"], 0.05)
            segments.append(seg)
            i += seg.pop("_nb")
            last_clip = opening["clip"]

    reserve = max_beats if opening is not None else 0

    # 2) corps : on enchaîne les scènes uniques, sans deux fois le même clip d'affilée
    qi = 0
    deferred = 0
    while i + 1 < n - reserve and qi < len(pool):
        c = pool[qi]
        qi += 1
        if c["clip"] == last_clip and deferred < 2 and qi < len(pool):
            pool.insert(qi + 1, c)     # repousse pour éviter l'enchaînement
            deferred += 1
            continue
        deferred = 0
        seg = _make_segment(c, music, i, min_beats, max_beats, n, base,
                            force_slow=_key(c) in slow_keys)
        if not seg:
            break
        segments.append(seg)
        last_clip = c["clip"]
        i += seg.pop("_nb")

    # 3) CLÔTURE : on referme sur la sortie des mariés (bookend, vers le noir)
    if opening is not None and i + 1 < n:
        seg = _make_segment(opening, music, i, min_beats, max_beats, n, base)
        if seg:
            seg["zoom"] = max(seg["zoom"], 0.06)
            seg.pop("_nb", None)
            segments.append(seg)

    for s in segments:
        s.pop("_nb", None)
    _apply_transitions(segments)
    if segments:
        segments[0]["fade_in"] = 0.8
        segments[0]["fade_out"] = max(segments[0].get("fade_out", 0.0), 0.5)
        if len(segments) > 1:
            segments[1]["fade_in"] = max(segments[1].get("fade_in", 0.0), 0.4)
    return segments


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", default="shots_scored.json")
    ap.add_argument("--music", default="kiss_of_fire.mp3")
    ap.add_argument("--look", default="bw-film")
    ap.add_argument("--min-beats", type=int, default=2)
    ap.add_argument("--max-beats", type=int, default=8)
    ap.add_argument("--opening-clip", default=None,
                    help="force le clip d'ouverture (ex: rushes/IMG_7298.MOV)")
    ap.add_argument("--opening-in", type=float, default=None,
                    help="seconde approximative du plan d'ouverture")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--out", default="plan2.json")
    ap.add_argument("--out-h", default="plan2_h.json")
    args = ap.parse_args()

    shots = json.loads(Path(args.shots).read_text())
    print(f"{len(shots)} plans notés chargés.")
    music = analyze_music(Path(args.music))
    print(f"Musique : {music.tempo:.0f} BPM, {len(music.beats)} beats, "
          f"{len(music.sections)} sections.")

    opening = find_opening(shots)
    if args.opening_clip:
        cands = [c for c in shots if c["clip"].endswith(args.opening_clip)
                 or args.opening_clip in c["clip"]]
        if args.opening_in is not None and cands:
            cands.sort(key=lambda c: abs(float(c["shot"][0]) - args.opening_in))
        if cands:
            opening = cands[0]
    if opening is not None:
        print(f"\n>>> OUVERTURE = {Path(opening['clip']).name} @{opening['shot'][0]:.0f}s "
              f"(moment={opening.get('moment')}) — {opening.get('why', '')[:80]}")
    segments = build_unique_timeline(music, shots, opening,
                                     args.min_beats, args.max_beats)
    uniq_clips = len({s["clip"] for s in segments})
    print(f"\n{len(segments)} plans montés, {uniq_clips} clips distincts.")

    base = {
        "music": str(args.music), "fps": args.fps,
        "look": args.look,
        "_tempo": music.tempo, "_sections": music.sections,
        "_drops": music.drops, "_beats": music.beats,
        "_downbeats": music.downbeats, "segments": segments,
    }
    print("Orientation des plans…")
    annotate_orientation(base)

    vert = copy.deepcopy(base); vert["resolution"] = [1080, 1920]
    Path(args.out).write_text(json.dumps(vert, indent=1, ensure_ascii=False))
    horiz = copy.deepcopy(base); horiz["resolution"] = [1920, 1080]
    Path(args.out_h).write_text(json.dumps(horiz, indent=1, ensure_ascii=False))
    print(f"Écrit : {args.out} (vertical) et {args.out_h} (paysage).")


if __name__ == "__main__":
    main()
