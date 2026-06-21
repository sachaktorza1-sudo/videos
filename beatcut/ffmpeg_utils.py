"""Utilitaires bas niveau : résolution de ffmpeg/ffprobe, sondes, extraction d'images.

ffmpeg/ffprobe sont résolus dans cet ordre :
  1. binaires présents dans le PATH (ex : installés via brew) ;
  2. binaires statiques fournis par le paquet `static-ffmpeg` (téléchargés au besoin).
Ainsi l'outil marche même sans installation système de ffmpeg.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Optional

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mts", ".m2ts"}


@lru_cache(maxsize=1)
def _resolve() -> tuple[str, str]:
    ff = shutil.which("ffmpeg")
    fp = shutil.which("ffprobe")
    if ff and fp:
        return ff, fp
    try:  # repli : binaires statiques via pip install static-ffmpeg
        from static_ffmpeg import run as _sf
        ff2, fp2 = _sf.get_or_fetch_platform_executables_else_raise()
        return ff2, fp2
    except Exception as ex:  # noqa: BLE001
        raise SystemExit(
            "ffmpeg/ffprobe introuvables. Installe ffmpeg (brew install ffmpeg) "
            f"ou le paquet 'static-ffmpeg'. Détail : {ex}"
        )


def ffmpeg_bin() -> str:
    return _resolve()[0]


def ffprobe_bin() -> str:
    return _resolve()[1]


@lru_cache(maxsize=1)
def filters_available() -> frozenset:
    """Ensemble des filtres ffmpeg disponibles dans le build courant."""
    try:
        out = subprocess.run([ffmpeg_bin(), "-hide_banner", "-filters"],
                             capture_output=True, text=True)
        names = set()
        for line in out.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and not line.startswith(" Filters"):
                # format: "TS. name in->out desc" ; le nom est le 2e token
                names.add(parts[1])
        return frozenset(names)
    except Exception:  # noqa: BLE001
        return frozenset()


def has_filter(name: str) -> bool:
    av = filters_available()
    return (name in av) if av else True  # si on ne sait pas, on tente


def run(cmd: list, desc: str = "") -> None:
    """Lance ffmpeg ; s'arrête proprement avec le stderr en cas d'échec."""
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        tag = f" ({desc})" if desc else ""
        sys.stderr.write(f"\n[ERREUR ffmpeg{tag}]\n{' '.join(map(str, cmd))}\n"
                         f"{p.stderr[-2500:]}\n")
        sys.exit(1)


def try_run(cmd: list) -> bool:
    """Comme run mais renvoie True/False au lieu de quitter (pour les essais)."""
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode == 0


def probe(path: Path) -> dict:
    """Retourne {duration, width, height, fps, has_audio, rotation}."""
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True)
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0,
            "has_audio": False, "rotation": 0}
    try:
        data = json.loads(out.stdout)
    except json.JSONDecodeError:
        return info
    try:
        info["duration"] = float(data.get("format", {}).get("duration", 0.0))
    except (TypeError, ValueError):
        pass
    for st in data.get("streams", []):
        if st.get("codec_type") == "video" and info["width"] == 0:
            info["width"] = int(st.get("width", 0) or 0)
            info["height"] = int(st.get("height", 0) or 0)
            fr = st.get("avg_frame_rate") or st.get("r_frame_rate") or "0/1"
            try:
                n, d = fr.split("/")
                info["fps"] = float(n) / float(d) if float(d) else 0.0
            except (ValueError, ZeroDivisionError):
                pass
            # rotation éventuelle (téléphones)
            tags = st.get("tags", {}) or {}
            rot = tags.get("rotate")
            try:
                info["rotation"] = int(rot) if rot is not None else 0
            except ValueError:
                info["rotation"] = 0
            for sd in st.get("side_data_list", []) or []:
                if "rotation" in sd:
                    try:
                        info["rotation"] = int(float(sd["rotation"]))
                    except (TypeError, ValueError):
                        pass
        if st.get("codec_type") == "audio":
            info["has_audio"] = True
    return info


def probe_duration(path: Path) -> float:
    return probe(path)["duration"]


def extract_jpeg(clip: Path, t: float, out: Path, longedge: int = 1024) -> bool:
    """Extrait une image JPEG downscalée à l'instant t (pour l'IA de vision)."""
    r = subprocess.run(
        [ffmpeg_bin(), "-y", "-ss", f"{max(0.0, t):.3f}", "-i", str(clip),
         "-frames:v", "1", "-vf", f"scale='min({longedge},iw)':-2",
         "-q:v", "3", str(out)],
        capture_output=True, text=True)
    return r.returncode == 0 and out.exists()
