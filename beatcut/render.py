"""Rendu final : grade ciné par segment, traitements, assemblage et mix musique.

Pipeline :
  1. chaque segment est trimé, (stabilisé), étalonné, traité (push-in/slow-mo, fondus) ;
  2. cartons titre/générique optionnels (même format que les segments) ;
  3. concat (coupes franches calées sur les beats) ;
  4. mix : musique seule, fondus d'entrée/sortie + normalisation de loudness.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .ffmpeg_utils import ffmpeg_bin, has_filter, probe, run, try_run
from .grade import LOOKS, build_segment_filter


@dataclass
class RenderOpts:
    out: str = "minifilm.mp4"
    letterbox: bool = True
    cinematic: bool = True
    stabilize: bool = False
    title: Optional[str] = None
    subtitle: Optional[str] = None
    credits: Optional[str] = None
    preset: str = "medium"
    crf: int = 18
    fit: str = "auto"   # auto | cover (remplir) | contain (bandes)
    title_after: int = 0          # n° de plan APRÈS lequel insérer le carton-titre
    title_font: Optional[str] = None   # police (chemin) pour les cartons


# Polices élégantes type « générique de film » (du plus chic au plus neutre).
_FONTS = [
    "/System/Library/Fonts/Supplemental/Didot.ttc",
    "/System/Library/Fonts/Supplemental/Bodoni 72.ttc",
    "/System/Library/Fonts/Supplemental/Cochin.ttc",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
]


def _find_font(preferred: Optional[str] = None) -> Optional[str]:
    for f in ([preferred] if preferred else []) + _FONTS:
        if f and Path(f).exists():
            return f
    return None


def _esc(text: str) -> str:
    return (text.replace("\\", "\\\\").replace(":", r"\:")
            .replace("'", r"\u2019").replace("%", r"\%"))


def _encode_args(opts: RenderOpts) -> List[str]:
    return ["-c:v", "libx264", "-preset", opts.preset, "-crf", str(opts.crf),
            "-pix_fmt", "yuv420p", "-video_track_timescale", "90000"]


def _stabilize(src: Path, start: float, span: float, work: Path, idx: int) -> Optional[Path]:
    if not (has_filter("vidstabdetect") and has_filter("vidstabtransform")):
        return None
    trf = work / f"stab_{idx}.trf"
    pre = work / f"stab_{idx}.mp4"
    ok = try_run([ffmpeg_bin(), "-y", "-ss", f"{start:.4f}", "-i", str(src),
                  "-t", f"{span:.4f}", "-an",
                  "-vf", f"vidstabdetect=result={trf}:shakiness=6", "-f", "null", "-"])
    if not ok or not trf.exists():
        return None
    ok = try_run([ffmpeg_bin(), "-y", "-ss", f"{start:.4f}", "-i", str(src),
                  "-t", f"{span:.4f}", "-an",
                  "-vf", f"vidstabtransform=input={trf}:zoom=1:smoothing=24,unsharp=5:5:0.6",
                  "-c:v", "libx264", "-crf", "16", str(pre)])
    return pre if (ok and pre.exists()) else None


def _fit_fontsize(text: str, w: int, hi: int, lo: int) -> int:
    """Taille de police qui tient sur ~88 % de la largeur (auto-réduction)."""
    n = max(len(text), 1)
    fit = int(w * 0.88 / (0.56 * n))   # ~0.56 em / caractère (serif capitale)
    return max(min(hi, fit), lo)


def _title_card(text: str, sub: Optional[str], dur: float, w: int, h: int,
                fps: int, opts: RenderOpts, work: Path, name: str) -> Optional[Path]:
    font = _find_font(opts.title_font)
    if not font or not has_filter("drawtext"):
        return None
    out = work / name
    fs = _fit_fontsize(text, w, h // 12, h // 32)
    gap = int(fs * 0.95)
    # titre légèrement au-dessus du centre, sous-titre dessous (style générique)
    draw = (f"drawtext=fontfile='{font}':text='{_esc(text)}':fontcolor=white:"
            f"fontsize={fs}:x=(w-text_w)/2:"
            f"y=(h-text_h)/2-{gap if sub else 0}")
    if sub:
        fss = _fit_fontsize(sub, w, max(fs // 2, h // 30), h // 60)
        draw += (f",drawtext=fontfile='{font}':text='{_esc(sub)}':fontcolor=0xC8C8C8:"
                 f"fontsize={fss}:x=(w-text_w)/2:y=(h)/2+{int(fs*0.5)}")
    vf = (f"{draw},fade=t=in:st=0:d=0.8,"
          f"fade=t=out:st={max(0.0, dur - 0.8):.3f}:d=0.8,format=yuv420p")
    ok = try_run([ffmpeg_bin(), "-y", "-f", "lavfi",
                  "-i", f"color=c=black:s={w}x{h}:r={fps}", "-t", f"{dur:.3f}",
                  "-vf", vf] + _encode_args(opts) + ["-an", str(out)])
    return out if (ok and out.exists()) else None


def render(plan_path, opts: RenderOpts) -> None:
    plan = json.loads(Path(plan_path).read_text())
    beats = plan["_beats"]
    fps = int(plan.get("fps", 24))
    w, h = plan.get("resolution", [1920, 1080])
    music = Path(plan["music"])
    look = plan.get("look", "bw-film")
    if look not in LOOKS:
        look = "bw-film"

    # Le letterbox cinéma (bandes 2.39:1) n'a de sens qu'en paysage : on le
    # désactive automatiquement en vertical/carré pour ne pas écraser l'image.
    letterbox = opts.letterbox and w > h

    work = Path(tempfile.mkdtemp(prefix="bc_render_"))
    body: List[Path] = []     # plans rendus, dans l'ordre
    cur = 0
    total_dur = 0.0
    fmt = f"{w}x{h}" + (" vertical" if h > w else "")
    print(f"Rendu de {len(plan['segments'])} plans — {fmt} — look « {look} »"
          f"{' + ciné' if opts.cinematic else ''}"
          f"{' + stab' if opts.stabilize else ''}…")

    # carton-titre (placé soit en tout début, soit APRÈS le plan d'ouverture)
    title_card = None
    if opts.title:
        title_card = _title_card(opts.title, opts.subtitle, 3.4, w, h, fps,
                                 opts, work, "title.mp4")

    for n, seg in enumerate(plan["segments"]):
        nb = int(seg.get("beats", 2))
        if cur + nb >= len(beats):
            break
        out_dur = beats[cur + nb] - beats[cur]
        cur += nb
        if out_dur <= 0.05:
            continue
        speed = float(seg.get("speed", 1.0) or 1.0)
        src_span = out_dur * speed
        clip, start = Path(seg["clip"]), float(seg.get("in", 0.0))

        cinfo = probe(clip)
        rot = int(cinfo.get("rotation", 0)) % 360
        sw, sh = cinfo.get("width", 0), cinfo.get("height", 0)
        if rot % 180 == 90:
            sw, sh = sh, sw
        src_portrait = sh >= sw if (sw and sh) else (h > w)
        if opts.fit in ("cover", "contain"):
            fit = opts.fit
        elif h > w:                       # sortie verticale -> on remplit
            fit = "cover"
        else:                             # sortie paysage
            fit = "cover" if not src_portrait else "contain"

        avail = cinfo["duration"] - start
        if avail < src_span - 0.05:
            start = max(0.0, start - (src_span - avail))   # recadre si trop court
            if cinfo["duration"] - start < src_span - 0.05:
                print(f"  [!] {clip.name}: rush trop court, plan raccourci.")

        # ffmpeg redresse déjà selon la métadonnée (autorotate). xrot est une
        # correction SUPPLÉMENTAIRE par plan (clips filmés en tournant le tel.).
        seg_in, seg_start = clip, start
        xrot = int(seg.get("xrot", 0)) % 360
        if opts.stabilize:
            st = _stabilize(clip, start, src_span + 0.1, work, n)
            if st:
                seg_in, seg_start = st, 0.0

        graph, label = build_segment_filter(seg, look, w, h, fps, out_dur,
                                             letterbox, opts.cinematic, fit,
                                             rotation=xrot)
        seg_out = work / f"seg_{n:04d}.mp4"
        # -t AVANT -i limite la lecture SOURCE (src_span) ; le -t de sortie
        # (out_dur) cale la durée finale au beat. Indispensable au ralenti :
        # sinon setpts dilate puis un -t de sortie tronquerait le plan de moitié.
        run([ffmpeg_bin(), "-y", "-ss", f"{seg_start:.4f}",
             "-t", f"{src_span + 0.3:.4f}", "-i", str(seg_in), "-an",
             "-filter_complex", graph, "-map", f"[{label}]",
             "-t", f"{out_dur:.4f}"]
            + _encode_args(opts) + [str(seg_out)],
            desc=f"segment {n}")
        body.append(seg_out)
        total_dur += out_dur

    if not body:
        raise SystemExit("Aucun segment rendu — vérifie le plan.")

    # assemblage : insère le carton-titre soit au tout début, soit après le
    # plan d'ouverture (title_after), puis le générique de fin.
    segs: List[Path] = list(body)
    if title_card is not None:
        k = max(0, min(opts.title_after, len(segs)))
        segs.insert(k, title_card)
        total_dur += 3.4

    # carton générique de fin
    if opts.credits:
        cc = _title_card(opts.credits, None, 4.0, w, h, fps, opts, work, "credits.mp4")
        if cc:
            segs.append(cc)
            total_dur += 4.0

    # 1) concat vidéo (coupes franches sur les beats)
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in segs))
    muet = work / "muet.mp4"
    run([ffmpeg_bin(), "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", str(muet)], desc="concat")

    # 2) mix musique : fondus + normalisation, calée sur la durée RÉELLE de la
    # vidéo montée (et non la somme théorique des beats) — sinon la musique peut
    # déborder sur une fin noire si des plans rendus sont un poil plus courts.
    real_dur = probe(muet)["duration"] or total_dur
    music_dur = probe(music)["duration"] or real_dur
    total_dur = min(real_dur, music_dur)
    fade_out_at = max(0.0, total_dur - 2.0)
    af = [f"afade=t=in:st=0:d=1.2", f"afade=t=out:st={fade_out_at:.3f}:d=2.0"]
    if has_filter("loudnorm"):
        af.append("loudnorm=I=-15:TP=-1.5:LRA=11")
    af.append("apad")  # complète avec du silence si la musique est plus courte
    run([ffmpeg_bin(), "-y", "-i", str(muet), "-i", str(music),
         "-filter_complex", f"[1:a]{','.join(af)}[a]",
         "-map", "0:v", "-map", "[a]", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
         "-t", f"{total_dur:.3f}", opts.out],
        desc="mux")

    shutil.rmtree(work, ignore_errors=True)
    mins = int(total_dur // 60)
    secs = total_dur - mins * 60
    print(f"\n\u2713 Film prêt : {opts.out}  (~{mins}m{secs:04.1f}s, "
          f"{len([s for s in segs])} plans)")
