"""Complète le vivier de plans notés (shots_scored.json -> shots_all.json).

- relabellise les pics de DANSE sur la terrasse (IMG_7312) en moment 'dance' ;
- ajoute des plans de CÉRÉMONIE avec les invités + photo de groupe avec le maire
  (clips écartés par le tri auto car statiques/pivotés) pour qu'on « voie tout
  le monde » et qu'il y ait de l'émotion de cérémonie.

Les nouveaux plans héritent de la rotation métadonnée (_rot) ; l'orientation
définitive (xrot) est calculée au build par annotate_orientation.
"""
from __future__ import annotations

import json
from pathlib import Path

from beatcut.ffmpeg_utils import probe

SRC = Path("shots_scored.json")
OUT = Path("shots_all.json")

# Plans à ajouter à la main (repérés visuellement) :
#   (clip, t_centre, durée, moment, qualité, sujets, pourquoi)
EXTRA = [
    # --- cérémonie dans la salle des mariages (on voit tout le monde) ---
    ("rushes/IMG_7294.MOV", 15.0, 5.0, "ceremony", 7.7, 6,
     "Cérémonie dans la salle voûtée, les mariés assis face au maire, invités tout autour"),
    ("rushes/IMG_7294.MOV", 100.0, 4.5, "ceremony", 7.6, 6,
     "Les mariés assis pendant la cérémonie, l'assemblée des invités derrière eux"),
    ("rushes/IMG_7294.MOV", 80.0, 5.0, "vows", 7.5, 4,
     "Moment fort de la cérémonie, les mariés se tiennent la main devant les invités"),
    ("rushes/IMG_7290.MOV", 10.0, 5.0, "ceremony", 7.2, 6,
     "Les mariés assis pendant la cérémonie, beaux regards et invités présents"),
    ("rushes/IMG_7293.MOV", 30.0, 5.0, "ceremony", 7.1, 2,
     "Le maire avec son écharpe tricolore conduit la cérémonie, ambiance officielle"),
    # le marié s'avance vers la table pour signer (présence dans la salle)
    ("rushes/IMG_7296.MOV", 8.0, 4.0, "ceremony", 7.5, 3,
     "Le marié s'avance vers la table de signature dans la salle des mariages, fleurs et invités"),
    ("rushes/IMG_7296.MOV", 55.0, 4.0, "ceremony", 7.3, 5,
     "Le marié et un enfant complices à la table de signature, invités tout autour"),
    ("rushes/IMG_7295.MOV", 30.0, 5.0, "emotion", 7.6, 2,
     "Étreinte émue pendant la cérémonie, forte charge émotionnelle"),
    ("rushes/IMG_7295.MOV", 55.0, 4.0, "emotion", 8.2, 3,
     "Belle étreinte dans la salle de la mairie, émotion sincère et grand-mère souriante"),
    # --- photo de groupe + invités ---
    ("rushes/IMG_7297.MOV", 6.0, 5.0, "group", 7.6, 7,
     "Photo de groupe avec le maire et la famille devant la tapisserie, tout le monde réuni"),
    # --- arrivée : un invité apporte le bouquet ---
    ("rushes/IMG_7279.MOV", 1.5, 4.0, "arrival", 7.6, 3,
     "Un invité apporte un grand bouquet dans la cour de la mairie, scène vivante et joyeuse"),
    # --- échange chaleureux entre invités ---
    ("rushes/IMG_7284.MOV", 1.0, 3.5, "group", 7.9, 2,
     "Embrassades et retrouvailles chaleureuses entre invités devant la mairie"),
    # --- la demoiselle d'honneur fière de son bouquet ---
    ("rushes/IMG_7274.MOV", 2.0, 4.0, "group", 7.6, 5,
     "La demoiselle d'honneur tient fièrement son bouquet, famille et terrasse animée derrière"),
    # --- invités attablés au restaurant en terrasse ---
    ("rushes/IMG_7305.MOV", 7.0, 4.0, "group", 7.5, 6,
     "Invités attablés en terrasse au restaurant, éventails et ambiance conviviale"),
    ("rushes/IMG_7305.MOV", 11.0, 4.0, "group", 7.2, 6,
     "Grande tablée d'invités au restaurant en terrasse ensoleillée, ambiance détendue"),
]

# Plans à écarter du vivier (mal cadrés / gros écart caméra / dos à l'objectif),
# repérés par (clip, seconde approx du début de fenêtre).
BLACKLIST = {
    ("rushes/IMG_7289.MOV", 74.0),   # maire salle voûtée, flou/bougé (q5.7)
}
# … et par mots-clés dans la description IA :
BLACKLIST_KW = ("de dos", "cadrage de dos", "photographe", "très penché",
                "bougé", "flou et", "image floue")


def _is_bad(s: dict) -> bool:
    """Plan mal cadré / instable à écarter."""
    if (s["clip"], round(float(s["shot"][0]), 0)) in {
            (c, round(t, 0)) for c, t in BLACKLIST}:
        return True
    w = s.get("why", "").lower()
    if any(k in w for k in BLACKLIST_KW):
        return True
    if float(s.get("quality", 0)) < 6.3:   # bas de gamme → souvent mal cadré
        return True
    return False


def main() -> None:
    shots = json.loads(SRC.read_text())

    before = len(shots)
    shots = [s for s in shots if not _is_bad(s)]
    print(f"Écartés (mal cadrés / instables / faibles) : {before - len(shots)}.")

    # 1) DANSE : relabel des pics terrasse IMG_7312 (~26 s et ~52 s)
    dance_n = 0
    for s in shots:
        if s["clip"].endswith("IMG_7312.MOV"):
            t0 = float(s["shot"][0])
            if 24 <= t0 <= 28 or 50 <= t0 <= 58:
                s["moment"] = "dance"
                s["quality"] = max(float(s.get("quality", 0)), 7.8)
                s["slowmo"] = True
                s["why"] = "Danse spontanée sur la terrasse, énergie joyeuse"
                dance_n += 1
    print(f"Danse : {dance_n} plans IMG_7312 relabellisés 'dance'.")

    # 1b) LETTRE : la lecture de la lettre (IMG_7309) est un sommet d'émotion ;
    # on rehausse sa note pour qu'elle survive au plafonnage et reste au montage.
    for s in shots:
        if s["clip"].endswith("IMG_7309.MOV") and s.get("moment") == "emotion":
            s["quality"] = max(float(s.get("quality", 0)), 8.4)
            s["slowmo"] = True

    # 2) plans ajoutés (cérémonie / groupe)
    rot_cache: dict = {}
    added = 0
    have = {(x["clip"], round(float(x["shot"][0]), 1)) for x in shots}
    for clip, t, dur, moment, q, subj, why in EXTRA:
        key = (clip, round(t - dur / 2, 1))
        if key in have:
            continue
        if clip not in rot_cache:
            info = probe(Path(clip))
            dw, dh = info.get("width", 0), info.get("height", 0)
            rot = int(info.get("rotation", 0)) % 360
            if rot % 180 == 90:
                dw, dh = dh, dw
            rot_cache[clip] = (rot, dh >= dw if (dw and dh) else False,
                               info.get("has_audio", False))
        rot, portrait, has_audio = rot_cache[clip]
        shots.append({
            "clip": clip, "shot": [round(t - dur / 2, 3), round(t + dur / 2, 3)],
            "best_t": round(t, 3), "moment": moment, "motion": "slow",
            "slowmo": moment in ("emotion", "vows"), "hold": True,
            "why": why, "quality": q, "emotion": q, "composition": q - 0.5,
            "subjects": subj, "faces": min(subj, 3), "face_center": 0.5,
            "sharpness": 200.0, "brightness": 128.0, "contrast": 40.0,
            "_rot": rot, "_portrait": portrait, "_has_audio": has_audio,
        })
        added += 1
    print(f"Ajout : {added} plans cérémonie/groupe.")

    OUT.write_text(json.dumps(shots, ensure_ascii=False, indent=1))
    print(f"{len(shots)} plans -> {OUT}")


if __name__ == "__main__":
    main()
