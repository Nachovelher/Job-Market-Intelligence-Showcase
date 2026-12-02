"""Frescura de las ofertas: ventana de búsqueda según la última ingesta y caducidad de la cola.

El pipeline no siempre corre a diario. Con una ventana fija de 72 h, lo publicado entre dos ejecuciones
separadas por más de tres días no se veía nunca; y una oferta podía esperar en la cola semanas después
de haberse cerrado.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from jd_store import parse_jd_file

DEFAULT_MAX_PENDING_AGE_DAYS = 30
DEFAULT_MAX_HOURS_OLD = 336  # 14 días
# Margen sobre el hueco desde la última ingesta: `scraped` solo guarda el día, no la hora
SCRAPE_OVERLAP_HOURS = 24
HOURS_PER_DAY = 24


def parse_scraped_date(value: object) -> date | None:
    """Fecha `scraped:` del frontmatter de una JD (None si falta o no es una fecha ISO)."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip().strip("\"'"))
    except ValueError:
        return None


def last_scrape_date(jds_dir: Path) -> date | None:
    """Fecha de la JD capturada más reciente: marca la última ingesta que trajo algo."""
    if not jds_dir.is_dir():
        return None
    dates = (parse_scraped_date(parse_jd_file(path).get("scraped", "")) for path in jds_dir.glob("*.md"))
    return max((d for d in dates if d is not None), default=None)


def effective_hours_old(base_hours: int, max_hours: int, last_scrape: date | None, today: date) -> int:
    """Ventana de búsqueda en horas.

    La configurada o, si hace más tiempo que no se ingiere nada, la que llega hasta la última ingesta
    (más un día de solape), con tope en `max_hours`. El tope nunca reduce la ventana configurada.
    """
    if last_scrape is None:
        return base_hours
    gap_hours = (today - last_scrape).days * HOURS_PER_DAY + SCRAPE_OVERLAP_HOURS
    return max(base_hours, min(gap_hours, max_hours))


def is_expired(scraped: object, max_age_days: int, today: date) -> bool:
    """True si la oferta se capturó hace más de `max_age_days` días.

    Sin fecha conocida no caduca (puede ser una URL pegada a mano), y un TTL de 0 o negativo lo desactiva.
    """
    scraped_date = parse_scraped_date(scraped)
    if scraped_date is None or max_age_days <= 0:
        return False
    return (today - scraped_date).days > max_age_days
