"""Applique les retouches demandées sur plan3.json (vertical) et plan3_h.json (paysage).

Deux étapes distinctes :
  1) REMPLACEMENTS de plans (groupe / autre / câlin) — sur LES DEUX formats
     (échange clip/in/xrot/speed/moment ; on garde `beats` et les fondus => le
     rythme et la durée totale sont conservés). On NE fixe PAS crop_y ici : il
     est recalculé ensuite par scripts.crop_anchor (détection de visage).
  2) RECADRAGES crop_y (descendre/remonter la caméra) — PAYSAGE uniquement,
     appliqués APRÈS crop_anchor via `--reframes` (sinon ils seraient écrasés).

Le mapping index<->timecode vient de scripts.timeline_map (carton-titre après
le plan 0).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

VERT = Path("plan3.json")
HORIZ = Path("plan3_h.json")

# --- 1) Remplacements de scènes (DEUX formats) ---
# Indices ÉTABLIS via scripts.measure_durations (timeline fidèle au rendu : les
# plans en ralenti sont raccourcis, ce qui décale les timecodes). Vérifié : le
# BAISER (seg43) est préservé.
REPLACE = {
    # 0:08 plan « chien » (illustratif) -> FAMILLE + MAMIE + bouquet (+ chien)
    1: dict(clip="rushes/IMG_7272.MOV", in_=31.5, xrot=270, speed=1.0,
            moment="group",
            why="Portrait de famille en terrasse : les mariés, la fillette au bouquet et la grand-mère, le chien aux pieds"),
    # 0:24 -> GROUPE : grande tablée d'invités (on voit tout le monde)
    5: dict(clip="rushes/IMG_7305.MOV", in_=9.0, xrot=0, speed=1.0,
            moment="group",
            why="Grande tablée d'invités en terrasse ensoleillée, tout le monde réuni"),
    # 0:51 -> GROUPE : la fillette fière de son bouquet, famille autour
    11: dict(clip="rushes/IMG_7274.MOV", in_=1.5, xrot=0, speed=1.0,
             moment="group",
             why="La fillette présente fièrement son bouquet, famille et chien en terrasse animée"),
    # 1:39 -> AUTRE scène (on coupe la danse/terrasse) : deux invitées au bouquet sous l'arche
    26: dict(clip="rushes/IMG_7272.MOV", in_=48.0, xrot=270, speed=1.0,
             moment="group",
             why="Deux invitées complices avec le bouquet sous l'arche en pierre, ambiance terrasse"),
    # 2:43 -> CÂLIN : belle étreinte père-fille dans la salle de la mairie (grand-mère présente)
    42: dict(clip="rushes/IMG_7295.MOV", in_=54.0, xrot=270, speed=0.5,
             moment="emotion",
             why="Tendre câlin père-fille dans la salle de la mairie, grand-mère émue à côté"),
    # ~2:59 (dédoublonnage du câlin) : on garde l'autre moment de 7295 (sourire complice)
    47: dict(clip="rushes/IMG_7295.MOV", in_=28.0, xrot=270, speed=1.0,
             moment="emotion",
             why="Sourire ému et complice dans la salle de la mairie, instant de tendresse"),
}

# --- 2) Recadrages (crop_y), PAYSAGE uniquement, appliqués APRÈS crop_anchor ---
# crop_y plus GRAND = on descend la caméra (montre plus bas) ; plus PETIT = on remonte.
RECROP_H = {
    6: 0.58,    # 0:28 descendre pour centrer le couple
    9: 0.57,    # 0:41 descendre pour centrer le couple
    32: 0.58,   # 2:02 baisser légèrement la caméra
    35: 0.45,   # 2:12 remonter la caméra pour centrer les sujets
    37: 0.55,   # 2:20 baisser la caméra pour mieux centrer les sujets
}


def apply_replace(seg: dict, r: dict, horiz: bool) -> None:
    seg["clip"] = r["clip"]
    seg["in"] = r["in_"]
    seg["xrot"] = r["xrot"]
    seg["speed"] = r["speed"]
    seg["_moment"] = r["moment"]
    seg["_why"] = r["why"]
    seg.pop("crop_y", None)   # recalculé par crop_anchor (paysage) / défaut (vertical)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reframes", action="store_true",
                    help="n'applique QUE les recadrages crop_y au plan paysage")
    args = ap.parse_args()

    if args.reframes:
        plan = json.loads(HORIZ.read_text())
        for idx, cy in RECROP_H.items():
            plan["segments"][idx]["crop_y"] = cy
        HORIZ.write_text(json.dumps(plan, indent=1, ensure_ascii=False))
        print(f"{HORIZ}: {len(RECROP_H)} recadrages crop_y appliqués.")
        return

    for path, horiz in ((VERT, False), (HORIZ, True)):
        plan = json.loads(path.read_text())
        for idx, r in REPLACE.items():
            apply_replace(plan["segments"][idx], r, horiz)
        path.write_text(json.dumps(plan, indent=1, ensure_ascii=False))
        print(f"{path}: {len(REPLACE)} remplacements appliqués.")


if __name__ == "__main__":
    main()
