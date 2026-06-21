"""Interface CLI : `python -m beatcut auto|analyze|render ...`.

- auto    : tout-en-un. Tu donnes rushes + musique, ça sort le film. ← le mode "ultime"
- analyze : produit plan.json (éditable à la main avant le rendu).
- render  : fabrique le film depuis plan.json.
"""
from __future__ import annotations

import argparse

from .analyze import analyze
from .config import DEFAULT_MODEL
from .grade import LOOKS
from .render import RenderOpts, render


def _add_analyze_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--music", required=True, help="fichier audio (mp3/wav/m4a)")
    p.add_argument("--clips", default="rushes", help="dossier des rushes")
    p.add_argument("--plan", default="plan.json")
    p.add_argument("--scorer", choices=["api", "local"], default="api",
                   help="api = tri par IA de vision (goût) ; local = heuristiques")
    p.add_argument("--model", default=DEFAULT_MODEL, help="modèle de vision")
    p.add_argument("--max-api-shots", type=int, default=400,
                   help="plafond d'appels API (les meilleurs plans passent d'abord)")
    p.add_argument("--cut", choices=["window", "scene"], default="window",
                   help="window = fenêtres régulières (rapide, défaut) ; "
                        "scene = détection de coupes (fin mais lent en 4K)")
    p.add_argument("--window", type=float, default=5.0,
                   help="longueur des fenêtres en mode --cut window (secondes)")
    p.add_argument("--scene-threshold", type=float, default=27.0)
    p.add_argument("--min-shot", type=float, default=0.8)
    p.add_argument("--min-sharpness", type=float, default=80.0)
    p.add_argument("--min-motion", type=float, default=1.0)
    p.add_argument("--dedup-dist", type=int, default=6,
                   help="distance de Hamming sous laquelle 2 plans sont jugés identiques")
    p.add_argument("--no-rush-audio", action="store_true",
                   help="n'analyse pas l'audio des rushes")
    p.add_argument("--no-loop-fill", action="store_true",
                   help="ne réutilise pas les meilleurs plans pour remplir la musique")
    p.add_argument("--min-beats", type=int, default=1, help="coupe la plus rapide (drop)")
    p.add_argument("--max-beats", type=int, default=8, help="plan le plus tenu (intro)")
    p.add_argument("--fps", type=int, default=24)
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--height", type=int, default=1080)
    p.add_argument("--portrait", "--vertical", action="store_true", dest="portrait",
                   help="format 9:16 vertical (reel) : force 1080x1920 sans bandes")
    p.add_argument("--look", choices=list(LOOKS), default="bw-film")


def _add_render_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--no-letterbox", action="store_true",
                   help="enlève les bandes cinéma 2.39:1")
    p.add_argument("--no-cinematic", action="store_true",
                   help="désactive grain/halation/vignette (rendu plus neutre)")
    p.add_argument("--fit", choices=["auto", "cover", "contain"], default="auto",
                   help="cover = recadre pour remplir (défaut en vertical) ; "
                        "contain = garde tout avec des bandes")
    p.add_argument("--stabilize", action="store_true",
                   help="stabilisation (si vidstab dispo ; plus lent)")
    p.add_argument("--title", default=None, help="carton-titre d'ouverture")
    p.add_argument("--subtitle", default=None, help="sous-titre du carton d'ouverture")
    p.add_argument("--credits", default=None, help="carton de fin (générique)")
    p.add_argument("--title-after", type=int, default=0,
                   help="insère le carton-titre APRÈS ce nombre de plans "
                        "(0 = tout au début ; 1 = après le plan d'ouverture)")
    p.add_argument("--title-font", default=None,
                   help="chemin d'une police pour les cartons (titre/générique)")
    p.add_argument("--preset", default="medium", help="preset x264")
    p.add_argument("--crf", type=int, default=18, help="qualité x264 (bas = mieux)")


def _opts_from(args, out: str) -> RenderOpts:
    return RenderOpts(
        out=out, letterbox=not args.no_letterbox, cinematic=not args.no_cinematic,
        stabilize=args.stabilize, title=args.title, subtitle=args.subtitle,
        credits=args.credits, preset=args.preset, crf=args.crf, fit=args.fit,
        title_after=args.title_after, title_font=args.title_font)


def _cmd_render(args) -> None:
    render(args.plan, _opts_from(args, args.out))


def _cmd_auto(args) -> None:
    analyze(args)
    render(args.plan, _opts_from(args, args.out))


def main() -> None:
    p = argparse.ArgumentParser(
        prog="beatcut",
        description="Film de mariage cinéma, monté en rythme, plans triés par IA.")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="musique + rushes -> plan.json")
    _add_analyze_args(a)
    a.set_defaults(func=analyze)

    r = sub.add_parser("render", help="plan.json -> film")
    r.add_argument("--plan", default="plan.json")
    r.add_argument("--out", default="minifilm.mp4")
    _add_render_args(r)
    r.set_defaults(func=_cmd_render)

    au = sub.add_parser("auto", help="tout-en-un : rushes + musique -> film")
    _add_analyze_args(au)
    au.add_argument("--out", default="film.mp4")
    _add_render_args(au)
    au.set_defaults(func=_cmd_auto)

    args = p.parse_args()
    args.func(args)
