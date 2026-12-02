"""Estructura de `data/pipeline.md`, la cola que comparten el wrapper y el evaluador de career-ops."""
from __future__ import annotations

import re

PIPELINE_SKELETON = """# Pipeline — Pending URLs

Paste job URLs below as `- [ ] {url}` then run `/career-ops pipeline`.

## Pending

## Processed
"""
PENDING_RE = re.compile(r"^##[ \t]+(?:Pending|Pendientes)[ \t]*$", re.M)
PROCESSED_RE = re.compile(r"^##[ \t]+(?:Processed|Procesadas)[ \t]*$", re.M)
FIT_SCORE_RE = re.compile(r"fit:\s*(\d+(?:\.\d+)?)%")
# Entrada de la cola: "- [ ] target | Empresa | Título | Ubicación | note: fuente · ciudad: X (fit: NN%)"
MIN_ENTRY_COLUMNS = 4
CITY_TAG_RE = re.compile(r"\s*·\s*ciudad:[^·(|]*")


def with_city_tag(note: str, city: str) -> str:
    """Nota de una entrada con la marca ` · ciudad: X` (sustituye la que hubiera; sin ciudad, la quita).

    La marca permite limitar la evaluación a una ciudad sin abrir cada JD: la ciudad real de una oferta
    en «Sant Cugat» o «Alcobendas» solo está en el frontmatter de su JD, no en la columna de ubicación.
    """
    base = CITY_TAG_RE.sub("", note).rstrip()
    return f"{base} · ciudad: {city}" if city else base


def target_of(first_col: str) -> str:
    """'- [ ] local:jds/x.md — JD unavailable...' -> 'local:jds/x.md' (sin casilla ni sufijo de error)."""
    target = re.sub(r"^-\s*\[[^\]]\]\s*", "", first_col)
    return re.split(r"\s+[—-]{1,2}\s+JD unavailable", target)[0].strip()
