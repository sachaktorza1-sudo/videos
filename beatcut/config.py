"""Configuration : charge .env.local / .env et expose les valeurs par défaut."""
import os
from pathlib import Path

# Charge les variables d'environnement depuis .env.local puis .env (racine du projet).
try:
    from dotenv import load_dotenv
    root = Path(__file__).resolve().parent.parent
    load_dotenv(root / ".env.local")
    load_dotenv(root / ".env")
except Exception:  # noqa: BLE001 — dotenv est optionnel si les vars sont déjà dans l'env
    pass

# Modèle de vision par défaut (surchargé par BEATCUT_MODEL dans .env.local).
DEFAULT_MODEL = os.environ.get("BEATCUT_MODEL", "claude-opus-4-8")


def get_anthropic_client():
    """Retourne un client Anthropic. Erreur claire si la clé manque."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit(
            "ANTHROPIC_API_KEY manquante. Renseigne-la dans .env.local "
            "(ou utilise --scorer local pour un tri sans IA)."
        )
    import anthropic
    return anthropic.Anthropic()
