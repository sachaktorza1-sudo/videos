"""Looks cinéma + construction du filtergraph ffmpeg de chaque segment.

Chaque segment passe par : (vitesse) -> mise à l'échelle/cadre -> push-in ->
étalonnage (look) -> halation/bloom -> grain + vignette -> letterbox -> fondus.
On renvoie un filter_complex qui transforme [0:v] en [vout].
"""
from __future__ import annotations

from typing import Tuple

from .ffmpeg_utils import has_filter

# Chaque look : chaîne d'étalonnage + réglages bloom/grain/vignette par défaut.
LOOKS = {
    "bw-film": {
        "grade": ("hue=s=0,"
                  "curves=master='0/0.02 0.22/0.16 0.5/0.5 0.78/0.86 1/0.98',"
                  "eq=contrast=1.1:gamma=0.98"),
        "bloom": 0.42, "grain": 9.0, "vignette": 0.32,
    },
    "bw-clean": {
        "grade": "hue=s=0,eq=contrast=1.06",
        "bloom": 0.0, "grain": 4.0, "vignette": 0.18,
    },
    "noir": {
        "grade": ("hue=s=0,"
                  "curves=master='0/0 0.25/0.12 0.5/0.5 0.75/0.9 1/1',"
                  "eq=contrast=1.18:gamma=0.92"),
        "bloom": 0.5, "grain": 11.0, "vignette": 0.5,
    },
    "teal-orange": {
        "grade": ("eq=contrast=1.08:saturation=1.12:gamma=0.99,"
                  "curves=r='0/0.02 0.5/0.48 1/1':"
                  "g='0/0.01 0.5/0.5 1/0.99':"
                  "b='0/0.10 0.5/0.5 1/0.90'"),
        "bloom": 0.30, "grain": 6.0, "vignette": 0.30,
    },
    "warm-film": {
        "grade": ("eq=contrast=1.06:saturation=1.05,"
                  "curves=r='0/0.03 0.5/0.53 1/1':b='0/0.0 0.5/0.47 1/0.95'"),
        "bloom": 0.28, "grain": 7.0, "vignette": 0.28,
    },
    "color": {
        "grade": "eq=contrast=1.03:saturation=1.05",
        "bloom": 0.0, "grain": 3.0, "vignette": 0.15,
    },
}


def _rotate_filters(rotation: int) -> list:
    """Rotation corrective SUPPLÉMENTAIRE (xrot), en plus de l'auto-rotation
    ffmpeg, pour les plans filmés en tournant le téléphone. Convention =
    scenes._upright (90 = horaire, 270 = anti-horaire)."""
    r = rotation % 360
    if r == 90:
        return ["transpose=1"]            # 90° horaire
    if r == 180:
        return ["transpose=1", "transpose=1"]
    if r == 270:
        return ["transpose=2"]            # 90° anti-horaire
    return []


def build_segment_filter(seg: dict, look: str, w: int, h: int, fps: int,
                         out_dur: float, letterbox: bool, cinematic: bool,
                         fit: str = "contain", rotation: int = 0) -> Tuple[str, str]:
    """Construit le filter_complex d'un segment. Renvoie (graph, label_sortie).

    fit="cover"   : on agrandit puis recadre pour REMPLIR le cadre (centré sur
                    le visage si connu) — idéal en vertical (pas de bandes).
    fit="contain" : on rétrécit et on ajoute des bandes (aucune perte d'image).
    rotation      : rotation corrective par plan (xrot : 0/90/180/270).
    """
    cfg = LOOKS.get(look, LOOKS["bw-film"])
    speed = float(seg.get("speed", 1.0) or 1.0)
    zoom = float(seg.get("zoom", 0.0) or 0.0)
    fin = float(seg.get("fade_in", 0.0) or 0.0)
    fout = float(seg.get("fade_out", 0.0) or 0.0)
    fc = float(seg.get("face_center", 0.5) or 0.5)
    fc = min(max(fc, 0.0), 1.0)

    pre = []  # géométrie + vitesse, AVANT l'étalonnage
    # 1) redressement orientation (doit précéder scale/crop)
    pre.extend(_rotate_filters(rotation))
    if abs(speed - 1.0) > 1e-3:
        pre.append(f"setpts={1.0 / speed:.5f}*PTS")
    if fit == "cover":
        # remplit le cadre : recadrage horizontal centré sur le visage.
        # Verticalement : si on connaît la hauteur du sujet (crop_y, fraction
        # 0..1 dans l'image source redressée), on cale le sujet à ~42 % du
        # cadre (têtes dans le tiers haut, avec un peu d'air au-dessus) ;
        # sinon on garde le biais « léger vers le haut » par défaut (0.40).
        pre.append(f"scale={w}:{h}:force_original_aspect_ratio=increase")
        cy = seg.get("crop_y", None)
        if cy is None:
            y_expr = "(ih-oh)*0.40"
        else:
            cy = min(max(float(cy), 0.0), 1.0)
            # place le sujet à 0.42*oh, borné dans [0, ih-oh].
            # NB : virgules échappées (sinon ffmpeg les lit comme séparateurs
            # de filtres dans le filter_complex).
            y_expr = f"clip({cy:.4f}*ih-0.42*oh\\,0\\,ih-oh)"
        pre.append(f"crop={w}:{h}:(iw-ow)*{fc:.3f}:{y_expr}")
    else:
        pre.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease")
        pre.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
    pre.append("setsar=1")
    if zoom > 0 and has_filter("zoompan"):
        frames = max(int(out_dur * fps), 1)
        k = zoom / frames
        zmax = 1.0 + zoom
        pre.append(
            f"zoompan=z='min(1.0+{k:.6f}*on,{zmax:.4f})':d=1:"
            f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps}")

    grade = cfg["grade"]

    post = []  # APRÈS bloom : grain, vignette, letterbox, fondus, format
    if cinematic:
        g = cfg.get("grain", 0.0)
        if g > 0 and has_filter("noise"):
            post.append(f"noise=alls={int(g)}:allf=t")
        v = cfg.get("vignette", 0.0)
        if v > 0 and has_filter("vignette"):
            post.append("vignette=PI/4.2")
    if letterbox:
        lb = (w * 1000 // 2390)
        lb -= lb % 2
        post.append(f"crop={w}:{lb}:0:(ih-{lb})/2,pad={w}:{h}:0:({h}-{lb})/2:black")
    if fin > 0:
        post.append(f"fade=t=in:st=0:d={fin:.3f}")
    if fout > 0:
        post.append(f"fade=t=out:st={max(0.0, out_dur - fout):.3f}:d={fout:.3f}")
    post.append("format=yuv420p")
    post.append(f"fps={fps}")

    # IMPORTANT : on travaille en RGB après l'étalonnage. Sinon les filtres qui
    # mélangent des plans (blend=screen pour le bloom, noise) décalent la
    # chrominance YUV et réintroduisent une dominante colorée sur un N&B.
    bloom_amt = cfg.get("bloom", 0.0) if cinematic else 0.0
    if bloom_amt > 0 and has_filter("gblur") and has_filter("blend"):
        graph = (
            f"[0:v]{','.join(pre)},{grade},format=gbrp[g];"
            f"[g]split[g1][g2];"
            f"[g2]curves=master='0/0 0.62/0 1/1',gblur=sigma=14[bl];"
            f"[g1][bl]blend=all_mode=screen:all_opacity={bloom_amt:.2f}[bd];"
            f"[bd]{','.join(post)}[vout]"
        )
    else:
        chain = pre + [grade, "format=gbrp"] + post
        graph = f"[0:v]{','.join(chain)}[vout]"
    return graph, "vout"
