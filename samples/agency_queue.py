"""Cola de ofertas de agencia pendientes de confirmar (`agencias_pendientes.md`).

El evaluador de career-ops no evalúa una oferta de agencia (Randstad, Michael Page...) hasta que el usuario
confirma, oferta por oferta, por qué agencia le llegó: una autorización en bloque no le vale. En una ejecución
desatendida esas ofertas se quedaban para siempre en lo alto de Pending. Este módulo las aparta a un fichero
propio en el que el usuario marca cada una:

- `[x]` confirma la agencia indicada en `vía:` -> la oferta vuelve a Pending con esa respuesta en su nota.
- `[-]` la descarta -> no vuelve a la cola.

Una oferta apartada ya no está en Pending, así que nada de lo que hay en el fichero se borra sin que el
usuario lo pida: las líneas que no se pueden interpretar se conservan tal cual.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from cities import City, city_of_jd, detect_city
from jd_store import jd_meta_for_target
from job_keys import canonical_job_key, clean, dedupe_job_key, normalize_url
from pipeline_md import FIT_SCORE_RE, MIN_ENTRY_COLUMNS, PENDING_RE, PROCESSED_RE, target_of

WAITING, CONFIRMED, DISCARDED = " ", "x", "-"
# Marca que deja el wrapper en la columna de nota de pipeline.md cuando el usuario confirmó la agencia
VIA_CONFIRMED_MARK = "via-confirmada:"
NOTE_COLUMN = 4
AGENCY_COLUMNS = 6
DEFAULT_AGENCIES: tuple[str, ...] = (
    "randstad", "michael page", "page personnel", "pagegroup", "robert walters", "walters people", "hays",
    "adecco", "spring professional", "lhh", "manpower", "manpowergroup", "experis", "joppy", "kelly services",
    "gi group", "synergie", "eurofirms", "morgan philips",
    "tenth revolution", "babel profiles", "claire joster", "sd supply chain talent",
    "gamblingcareers", "game companies",
)
# Señales en el título que delatan una oferta de agencia/recruiter con empleador confidencial
AGENCY_TITLE_SIGNALS_RE = re.compile(
    r"\b(?:cliente\s+final|final\s+client|empresa\s+confidencial|confidential\s+client|"
    r"importante\s+empresa\s+del\s+sector)\b",
    re.I,
)
AGENCY_LINE_RE = re.compile(r"^-\s*\[(.)\]\s*(.+)$")
FIT_FIELD_RE = re.compile(r"^fit:\s*(\d+%)?\s*$", re.I)
VIA_FIELD_RE = re.compile(r"^v[ií]a\b\s*:?\s*(.*)$", re.I)
NOTHING_WAITING = "_No hay ofertas de agencia en espera._"
UNREADABLE_NOTE = (
    "_Líneas que no se han podido leer (les falta alguna columna). "
    "Corrígelas con el formato de las de arriba o bórralas._"
)
AGENCY_FILE_HEADER = """# Ofertas de agencia pendientes de confirmar

El evaluador no evalúa una oferta de agencia hasta que confirmas por qué agencia te llegó.

- Marca `[x]` para confirmar la agencia de `vía:` (corrígela si no es esa; escribe `vía: directa` si la publica el propio empleador).
- Marca `[-]` para descartar la oferta: no volverá a la cola.

En la siguiente ejecución las confirmadas vuelven a `data/pipeline.md` con tu respuesta; las demás siguen aquí.
Este fichero se regenera en cada ejecución: solo se conservan las líneas de oferta, no las notas que añadas.
"""


@dataclass(frozen=True)
class AgencyEntry:
    state: str
    target: str
    company: str
    title: str
    location: str
    fit: str
    via: str


def _words(text: str) -> str:
    """Minúsculas, sin acentos y con la puntuación convertida en espacios (sin recortar la longitud)."""
    ascii_text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()


def is_agency_company(company: str, agencies: Iterable[str]) -> bool:
    """True si el nombre de la empresa contiene, como palabras completas, el de alguna agencia."""
    name = _words(company)
    return any(
        re.search(rf"\b{re.escape(agency_words)}\b", name)
        for agency in agencies
        if (agency_words := _words(agency))
    )


def is_agency_entry(company: str, title: str, agencies: Iterable[str]) -> bool:
    """True si la empresa es una agencia o el título declara un cliente final confidencial."""
    return is_agency_company(company, agencies) or bool(AGENCY_TITLE_SIGNALS_RE.search(title or ""))


def _parse_entry(mark: str, rest: str) -> AgencyEntry | None:
    cols = [c.strip() for c in rest.split("|")]
    if len(cols) < AGENCY_COLUMNS or not cols[0]:
        return None
    # Un '|' dentro de la agencia parte la última columna: se vuelve a unir
    m_via = VIA_FIELD_RE.match(" | ".join(cols[AGENCY_COLUMNS - 1:]))
    if not m_via:
        return None
    m_fit = FIT_FIELD_RE.match(cols[4])
    state = mark.lower()
    return AgencyEntry(
        state=state if state in (CONFIRMED, DISCARDED) else WAITING,
        target=cols[0],
        company=cols[1],
        title=cols[2],
        location=cols[3],
        fit=(m_fit.group(1) or "") if m_fit else "",
        via=clean(m_via.group(1)),
    )


def split_agency_file(text: str) -> tuple[list[AgencyEntry], list[str]]:
    """Entradas legibles (una por target) y, aparte, las líneas con casilla que no se pueden interpretar."""
    entries: list[AgencyEntry] = []
    unreadable: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        m_line = AGENCY_LINE_RE.match(line)
        if not m_line:
            continue
        entry = _parse_entry(m_line.group(1), m_line.group(2))
        if entry is None:
            unreadable.append(line)
        elif entry.target not in seen:
            seen.add(entry.target)
            entries.append(entry)
    return entries, unreadable


def parse_agency_file(text: str) -> list[AgencyEntry]:
    return split_agency_file(text)[0]


def agency_known_keys(
    agency_text: str, cities: list[City], career_ops_dir: Path | None = None
) -> tuple[set[str], set[str]]:
    """Claves canónicas y URLs normalizadas de todas las ofertas apartadas o descartadas en agencias_pendientes.md.

    Evita que una oferta de agencia ya en espera o descartada `[-]` vuelva a encolarse al reaparecer
    en otro portal o con parámetros de seguimiento distintos en la URL.
    """
    keys: set[str] = set()
    urls: set[str] = set()
    default_city = cities[0].name if cities else ""
    for entry in parse_agency_file(agency_text):
        meta = jd_meta_for_target(entry.target, career_ops_dir) if career_ops_dir else {}
        entry_city = city_of_jd(meta, cities) if meta else detect_city(entry.location, cities, default_city)
        keys.add(canonical_job_key(entry.company, entry.title, entry_city))
        keys.add(dedupe_job_key(entry.company, entry.title, entry_city))
        for raw_url in (entry.target, meta.get("url", "")):
            u = normalize_url(raw_url)
            if u:
                urls.add(u)
    return keys, urls


def _fit_value(entry: AgencyEntry) -> float:
    return float(entry.fit.rstrip("%")) if entry.fit else -1.0


def _entry_line(entry: AgencyEntry) -> str:
    return (
        f"- [{entry.state}] {entry.target} | {entry.company} | {entry.title} | {entry.location} | "
        f"fit: {entry.fit} | vía: {entry.via}"
    )


def render_agency_file(entries: list[AgencyEntry], unreadable: Iterable[str] = ()) -> str:
    """Fichero completo: en espera (de mayor a menor afinidad), descartadas y líneas no reconocidas."""
    active = sorted((e for e in entries if e.state != DISCARDED), key=_fit_value, reverse=True)
    discarded = [e for e in entries if e.state == DISCARDED]
    kept_as_is = list(unreadable)
    lines = [AGENCY_FILE_HEADER.rstrip("\n"), "", "## En espera", ""]
    lines.extend([_entry_line(e) for e in active] or [NOTHING_WAITING])
    if discarded:
        lines.extend(["", "## Descartadas", "", *(_entry_line(e) for e in discarded)])
    if kept_as_is:
        lines.extend(["", "## No reconocidas", "", UNREADABLE_NOTE, "", *kept_as_is])
    return "\n".join(lines) + "\n"


def _entry_from_pending(line: str) -> AgencyEntry | None:
    """Entrada equivalente a una línea de Pending (None si la línea no es una entrada completa)."""
    cols = [c.strip() for c in line.split("|")]
    if not line.strip().startswith("- [") or len(cols) < MIN_ENTRY_COLUMNS:
        return None
    m_fit = FIT_SCORE_RE.search(line)
    return AgencyEntry(
        state=WAITING,
        target=target_of(cols[0]),
        company=cols[1],
        title=cols[2],
        location=cols[3],
        fit=f"{float(m_fit.group(1)):.0f}%" if m_fit else "",
        via=cols[1],
    )


def is_confirmed_line(line: str) -> bool:
    """True si la línea de Pending lleva la confirmación del usuario.

    La marca solo cuenta en la columna de nota: título y empresa son texto scrapeado, no del usuario.
    """
    return any(VIA_CONFIRMED_MARK in col for col in line.split("|")[NOTE_COLUMN:])


def _pending_line(entry: AgencyEntry) -> str:
    fit = f" (fit: {entry.fit})" if entry.fit else ""
    return (
        f"- [ ] {entry.target} | {entry.company} | {entry.title} | {entry.location} | "
        f"note: agencia {VIA_CONFIRMED_MARK} {entry.via}{fit}"
    )


def _answered(entry: AgencyEntry) -> bool:
    """El usuario marcó la casilla y dejó escrita la agencia (o `directa`)."""
    return entry.state == CONFIRMED and bool(entry.via)


def _pipeline_targets(pipeline_text: str) -> set[str]:
    """Targets exactos que ya están en el pipeline: 1.ª columna en Pending, 2.ª (tras el nº) en Processed."""
    targets: set[str] = set()
    for line in pipeline_text.splitlines():
        if not line.lstrip().startswith("- ["):
            continue
        cols = [c.strip() for c in line.split("|")]
        targets.add(target_of(cols[0]))
        if len(cols) > 1:
            targets.add(cols[1])
    return targets


def apply_agency_queue(
    pipeline_text: str, agency_text: str, agencies: Iterable[str], park_new: bool = True
) -> tuple[str, str]:
    """Aplica las respuestas del usuario y aparta de Pending las ofertas de agencia sin confirmar.

    Devuelve los textos actualizados de pipeline.md y de agencias_pendientes.md. Es idempotente.
    Con `park_new=False` solo se aplican las respuestas del usuario: se usa antes de puntuar la cola, para
    que lo nuevo se aparte después, ya filtrado y con la afinidad recalculada.
    """
    m_pend = PENDING_RE.search(pipeline_text)
    if not m_pend:
        return pipeline_text, agency_text
    m_proc = PROCESSED_RE.search(pipeline_text)
    pend_end = m_proc.start() if m_proc and m_proc.start() >= m_pend.end() else len(pipeline_text)
    agency_names = tuple(agencies)
    entries, unreadable = split_agency_file(agency_text)

    # 1. Confirmadas: vuelven a Pending con la respuesta del usuario (salvo que la oferta ya esté en el pipeline)
    known_targets = _pipeline_targets(pipeline_text)
    returning = [_pending_line(e) for e in entries if _answered(e) and e.target not in known_targets]
    # Una casilla marcada sin agencia escrita no es una respuesta: sigue en espera
    remaining = [replace(e, state=WAITING) if e.state == CONFIRMED else e for e in entries if not _answered(e)]
    parked = {e.target for e in remaining}

    # 2. Pendientes de agencia sin confirmar (o ya apartadas/descartadas): salen de Pending
    pending_lines = pipeline_text[m_pend.end():pend_end].splitlines()
    kept: list[str] = []
    for line in pending_lines:
        entry = _entry_from_pending(line)
        if entry is None or is_confirmed_line(line):
            kept.append(line)
        elif entry.target in parked:
            continue
        elif park_new and is_agency_entry(entry.company, entry.title, agency_names):
            remaining.append(entry)
            parked.add(entry.target)
        else:
            kept.append(line)

    new_pipeline = pipeline_text
    if returning or len(kept) != len(pending_lines):
        body = list(kept)
        while body and not body[-1].strip():
            body.pop()
        if not body or body[0].strip():
            body.insert(0, "")
        new_pipeline = pipeline_text[:m_pend.end()] + "\n".join([*body, *returning]) + "\n\n" + pipeline_text[pend_end:]

    if not remaining and not unreadable and not agency_text.strip():
        return new_pipeline, agency_text
    return new_pipeline, render_agency_file(remaining, unreadable)


def prune_waiting(agency_text: str, should_drop: Callable[[AgencyEntry], bool]) -> tuple[str, int]:
    """Quita las entradas en espera que cumplan `should_drop` (p. ej. las caducadas).

    Devuelve el texto resultante y cuántas se han quitado. Descartadas y no reconocidas no se tocan.
    """
    entries, unreadable = split_agency_file(agency_text)
    kept = [e for e in entries if not (e.state == WAITING and should_drop(e))]
    dropped = len(entries) - len(kept)
    if not dropped:
        return agency_text, 0
    return render_agency_file(kept, unreadable), dropped
