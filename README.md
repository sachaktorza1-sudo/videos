# 🎬 beatcut

Transforme **tous tes rushes de mariage** en un **mini-film cinéma**, monté **en rythme**
sur la musique, avec :

- un **tri automatique des plans** par une IA de vision (garde les beaux moments, jette les ratés) ;
- un **ordre narratif** (ambiance → préparatifs → cérémonie → le « oui » → la fête) calé sur la **structure de la musique** (intro douce, montée, drop) ;
- un **étalonnage cinéma** (N&B film, teal-orange…), grain, halation, vignette, **bandes 2.39:1** ;
- du **ralenti** sur les instants forts, un **push-in** doux sur les plans tenus, des **fondus / dip-to-black** aux changements de section ;
- des **cartons titre & générique**, des **fondus audio** et une **normalisation du son**.

Ce sont **tes vidéos** : rien n'est généré, tout est monté à partir de tes propres fichiers.

---

## 1. Installation

Il te faut **Python 3.9+**.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -r requirements.txt
```

**ffmpeg** : si tu l'as déjà (`brew install ffmpeg`), beatcut l'utilise. Sinon, il est
téléchargé automatiquement au premier lancement (via le paquet `static-ffmpeg`), tu n'as
**rien à faire**.

---

## 2. Clé API (pour le tri par IA)

Renomme `.env.example` en **`.env.local`** et colle ta clé Anthropic :

```
ANTHROPIC_API_KEY=sk-ant-...
```

Récupère-la sur https://console.anthropic.com → *API Keys*. C'est la **seule** clé nécessaire.

> Pas de clé / envie de tester gratuitement ? Ajoute `--scorer local` : le tri se fait
> alors sur des heuristiques (netteté, expo, visages, mouvement), sans IA et sans frais.

---

## 3. Utilisation — le mode « ultime » (une seule commande)

1. Dépose **toutes tes vidéos** dans `rushes/` et ta musique à la racine.
2. Lance :

```bash
python -m beatcut auto \
  --music musique.mp3 --clips rushes \
  --out film.mp4 \
  --title "Camille & Alex" --subtitle "12 juillet 2025" \
  --credits "Avec tout notre amour"
```

…et c'est tout : analyse + montage + rendu, **d'un coup**. Tu obtiens `film.mp4`.

> 💡 Teste d'abord sur 5–6 rushes + 20 s de musique pour valider le rendu vite.

### Variante en 2 temps (pour mettre ta patte)

Tu veux retoucher le montage avant le rendu ? Sépare les étapes :

```bash
# 1) génère le plan de montage éditable
python -m beatcut analyze --music musique.mp3 --clips rushes

# 2) ouvre plan.json, ajuste-le (voir §5), puis :
python -m beatcut render --plan plan.json --out film.mp4 \
  --title "Camille & Alex" --credits "Avec tout notre amour"
```

---

## 4. Looks disponibles

`--look` :

| Look | Rendu |
|---|---|
| `bw-film` *(défaut)* | N&B cinéma : courbe filmique, grain, halation, vignette |
| `noir` | N&B très contrasté, vignette appuyée |
| `bw-clean` | N&B sobre, sans grain |
| `teal-orange` | couleur cinéma (ombres froides / peaux chaudes) |
| `warm-film` | couleur chaude, pellicule |
| `color` | couleur neutre, léger boost |

---

## 5. Éditer `plan.json` (la partie « auteur »)

Chaque segment a des leviers :

- **`clip`** : le rush à montrer ;
- **`in`** : à quelle seconde du rush on entre ;
- **`beats`** : combien de temps il tient — **grand (8) = lent/émotion**, **1 = coupe rapide (drop)** ;
- **`speed`** : `0.5` = ralenti, `1.0` = normal ;
- **`zoom`** : intensité du push-in (`0` = fixe, `0.06` = léger zoom) ;
- **`fade_in` / `fade_out`** : durée des fondus (secondes).

Les champs préfixés `_` (`_moment`, `_section`, `_quality`, `_why`) sont des indications
de l'analyse : utiles pour réordonner, mais sans effet direct sur le rendu.
Pour un beau film : tiens les plans longtemps à l'intro, accélère sur les montées,
ralentis le baiser.

---

## 6. Options utiles

| Option | Effet |
|---|---|
| `--model claude-opus-4-8` | meilleur « goût » sur l'émotion (plus cher) |
| `--model claude-haiku-4-5-20251001` | le moins cher |
| `--max-api-shots 200` | plafonne le coût (les meilleurs plans passent d'abord) |
| `--scorer local` | tri sans IA (gratuit) |
| `--look teal-orange` | autre étalonnage |
| `--portrait` | format **9:16 vertical** (reel) : 1080×1920, sans bandes |
| `--no-letterbox` | enlève les bandes cinéma 2.39:1 (paysage) |
| `--no-cinematic` | enlève grain / halation / vignette |
| `--stabilize` | stabilisation (si dispo dans ton ffmpeg ; plus lent) |
| `--min-beats` / `--max-beats` | borne le rythme des coupes |
| `--no-rush-audio` | n'analyse pas l'audio des rushes (plus rapide) |
| `--fps` / `--width` / `--height` | format de sortie (défaut 1920×1080 @ 24) |

> Pour traiter beaucoup de plans à moindre coût, regarde la **Batch API** d'Anthropic
> (≈ -50 %) : https://docs.claude.com

---

## 7. Comment ça marche

```
musique ──► beats + énergie + sections (intro/montée/drop)
rushes ───► découpe en plans ─► tri local (net/expo/visages) ─► dédup ─► IA de vision (goût + moment)
                                                                              │
            arc narratif + pacing calé sur la musique  ◄──────────────────────┘
                                  │
                                  ▼
            rendu : grade ciné + ralenti/push-in + fondus + titres + mix musique  ─► film.mp4
```

---

## 8. Structure du projet

```
beatcut/
├── beatcut/
│   ├── cli.py           # commandes auto / analyze / render
│   ├── music.py         # beats, downbeats, énergie, sections
│   ├── scenes.py        # découpe + métriques locales (visages, expo, compo…)
│   ├── audio_rushes.py  # pics d'émotion dans l'audio des rushes
│   ├── scoring.py       # notation par l'IA de vision (multi-frames)
│   ├── dedup.py         # déduplication perceptuelle des plans
│   ├── narrative.py     # ordre narratif + pacing (le "réalisateur")
│   ├── grade.py         # looks cinéma + filtergraph par segment
│   ├── analyze.py       # orchestration -> plan.json
│   ├── render.py        # rendu + assemblage + mix audio
│   ├── ffmpeg_utils.py  # ffmpeg/ffprobe (résolution auto) + sondes
│   └── config.py        # chargement .env.local
├── rushes/              # ⬅️ dépose tes vidéos ici
├── scripts/make_test_media.py  # génère des médias de test (optionnel)
├── examples/plan.example.json
├── requirements.txt
├── .env.local           # ⬅️ ta clé API
└── README.md
```

Bon montage. 🤍
