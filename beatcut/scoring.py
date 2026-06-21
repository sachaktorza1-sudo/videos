"""Notation des plans par un modèle de vision : le "goût" (émotion, compo, moment).

On envoie 1 à 3 images d'un même plan au modèle, qui renvoie un JSON structuré :
émotion, composition, qualité, type de "moment" (pour l'arc narratif), et des
recommandations de réalisation (slow-motion, plan à tenir long, etc.).
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import List, Optional

# Vocabulaire des "moments" -> ordre narratif du film.
NARRATIVE_ORDER = [
    "detail", "establishing", "arrival", "preparation",
    "ceremony", "vows", "ring", "kiss", "emotion",
    "group", "toast", "dance", "party", "exit",
]

# Moments "sommets" émotionnels : on les tient plus longtemps / slow-mo possible.
PEAK_MOMENTS = {"vows", "ring", "kiss", "emotion", "toast"}

VISION_PROMPT = """Tu es chef monteur ET directeur de la photographie pour un
court-métrage de mariage haut de gamme. On te montre une ou plusieurs images
issues d'UN MÊME plan vidéo. Juge ce plan pour un montage cinéma.

Réponds UNIQUEMENT en JSON valide, sans texte autour, au format EXACT :
{"keep": true/false,
 "quality": 0-10, "emotion": 0-10, "composition": 0-10,
 "moment": "<un seul mot parmi: detail, establishing, arrival, preparation, ceremony, vows, ring, kiss, emotion, group, toast, dance, party, exit>",
 "subjects": <nombre de personnes au premier plan, entier>,
 "motion": "<static|slow|dynamic>",
 "slowmo": true/false,
 "hold": true/false,
 "why": "<raison courte>"}

Règles :
- keep=false si flou, sur/sous-exposé, vide d'intérêt, raté ou redondant.
- slowmo=true seulement pour un instant fort/émouvant qui gagnerait au ralenti.
- hold=true si le plan mérite d'être tenu longtemps (intro, émotion, respiration).
- Sois exigeant : on ne garde QUE ce qui mérite un film de mariage soigné."""


def _img_block(jpeg: Path) -> dict:
    data = base64.standard_b64encode(jpeg.read_bytes()).decode("utf-8")
    return {"type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def vision_score(client, model: str, jpegs: List[Path], extra: str = "") -> Optional[dict]:
    """Envoie 1..n images d'un plan au modèle ; renvoie le dict noté (ou None)."""
    jpegs = [j for j in jpegs if j.exists()]
    if not jpegs:
        return None
    content = [_img_block(j) for j in jpegs[:3]]
    content.append({"type": "text", "text": VISION_PROMPT + extra})
    try:
        msg = client.messages.create(
            model=model, max_tokens=350,
            messages=[{"role": "user", "content": content}],
        )
    except Exception as ex:  # noqa: BLE001
        import sys
        sys.stderr.write(f"  [warn] appel vision échoué : {ex}\n")
        return None
    txt = "".join(b.text for b in msg.content if b.type == "text").strip()
    txt = txt.replace("```json", "").replace("```", "").strip()
    try:
        d = json.loads(txt)
    except json.JSONDecodeError:
        # tente d'isoler le premier objet JSON
        a, b = txt.find("{"), txt.rfind("}")
        if a >= 0 and b > a:
            try:
                d = json.loads(txt[a:b + 1])
            except json.JSONDecodeError:
                return None
        else:
            return None
    return d


def combine_quality(v: dict, local: dict) -> float:
    """Mélange le goût (IA) et la qualité technique locale en une note 0..10."""
    emo = float(v.get("emotion", 0))
    comp = float(v.get("composition", 0))
    qual = float(v.get("quality", 0))
    base = 0.5 * emo + 0.3 * comp + 0.2 * qual
    # bonus visage net / présence sujet
    if local.get("faces", 0) >= 1:
        base += 0.4
    if v.get("subjects", 0) and int(v.get("subjects", 0)) >= 1:
        base += 0.2
    return round(min(base, 10.0), 3)
