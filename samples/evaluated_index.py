"""Índice de ofertas ya evaluadas por career-ops.

La fuente de verdad son `reports/NNN-*.md` (todo informe escrito) y `data/applications.md` (tracker),
no la sección Processed de `data/pipeline.md`: el agente evaluador puede dejarla incompleta, y entonces
la misma oferta seguía en la cola o volvía a encolarse y se evaluaba dos veces.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from cities import City, city_of_jd, detect_city
from jd_store import parse_jd_file, read_text_utf8
from job_keys import canonical_job_key, clean, normalize_url, same_company

REPORT_NAME_RE = re.compile(r"^(\d+)-.+\.md$")
# "# Evaluación: Adevinta (Seventh Wave) — Growth Data Engineer" (acepta —, – o -)
REPORT_HEADER_RE = re.compile(r"^#(?!#)\s*[^:\n]+:\s*(.+?)\s+[—–-]\s+(.+?)\s*$", re.M)
REPORT_SCORE_RE = re.compile(r"^\*\*Score:\*\*\s*(\d+(?:\.\d+)?/5)", re.M)
REPORT_URL_RE = re.compile(r"^\*\*URL:\*\*\s*(\S+)", re.M)
REPORT_PDF_RE = re.compile(r"^\*\*PDF:\*\*\s*\S+\.pdf", re.M)
REPORT_JD_RE = re.compile(r"\b(jds/[^\s`|)]+\.md)")
TRAILING_ALIAS_RE = re.compile(r"\s*\([^)]*\)\s*$")
# La cabecera (título, Score, URL, PDF) está al principio del informe: no hace falta recorrerlo entero
REPORT_HEAD_CHARS = 4000
TRACKER_COLUMNS = 9
REPORT_NUM_WIDTH = 3


@dataclass(frozen=True)
class Evaluation:
    num: str
    company: str = ""
    role: str = ""
    score: str = ""
    has_pdf: bool = False
    url: str = ""
    jd_ref: str = ""
    notes: str = ""


@dataclass(frozen=True)
class EvaluatedIndex:
    by_ref: dict[str, Evaluation] = field(default_factory=dict)
    by_url: dict[str, Evaluation] = field(default_factory=dict)
    # Varias evaluaciones pueden compartir clave canónica (raíz de empresa + título + ciudad)
    by_key: dict[str, tuple[Evaluation, ...]] = field(default_factory=dict)

    def find(
        self, jd_ref: str = "", urls: Iterable[str] = (), company: str = "", title: str = "", city: str = ""
    ) -> Evaluation | None:
        """Evaluación de una oferta por su JD local, por alguna de sus URLs o por empresa + título + ciudad."""
        if jd_ref and jd_ref in self.by_ref:
            return self.by_ref[jd_ref]
        for url in urls:
            url_key = normalize_url(url)
            if url_key and url_key in self.by_url:
                return self.by_url[url_key]
        if not (company and title):
            return None
        # La clave solo lleva la raíz de la empresa: se exige además que el nombre completo sea compatible,
        # porque dar por evaluada una oferta de otra empresa la saca de la cola para siempre
        candidates = self.by_key.get(canonical_job_key(company, title, city), ())
        return next((ev for ev in reversed(candidates) if same_company(ev.company, company)), None)


def _read_reports(reports_dir: Path) -> dict[str, Evaluation]:
    found: dict[str, Evaluation] = {}
    for path in sorted(reports_dir.glob("*.md")) if reports_dir.is_dir() else []:
        m_name = REPORT_NAME_RE.match(path.name)
        if not m_name:
            continue
        text = read_text_utf8(path)
        head = text[:REPORT_HEAD_CHARS]
        m_head = REPORT_HEADER_RE.search(head)
        m_score = REPORT_SCORE_RE.search(head)
        m_url = REPORT_URL_RE.search(head)
        m_jd = REPORT_JD_RE.search(text)
        num = m_name.group(1).zfill(REPORT_NUM_WIDTH)
        found[num] = Evaluation(
            num=num,
            company=TRAILING_ALIAS_RE.sub("", m_head.group(1)) if m_head else "",
            role=m_head.group(2) if m_head else "",
            score=m_score.group(1) if m_score else "",
            has_pdf=bool(REPORT_PDF_RE.search(head)),
            url=m_url.group(1) if m_url else "",
            jd_ref=m_jd.group(1) if m_jd else "",
        )
    return found


def _merge_tracker_rows(tracker_path: Path, reports: dict[str, Evaluation]) -> dict[str, Evaluation]:
    """Añade o completa cada evaluación con su fila del tracker (empresa, rol, nota, PDF y notas mandan)."""
    merged = dict(reports)
    if not tracker_path.is_file():
        return merged
    for line in read_text_utf8(tracker_path).splitlines():
        if not line.strip().startswith("|"):
            continue
        cols = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cols) < TRACKER_COLUMNS or not cols[0].isdigit():
            continue
        num = cols[0].zfill(REPORT_NUM_WIDTH)
        base = merged.get(num, Evaluation(num=num))
        merged[num] = replace(
            base,
            company=cols[2] or base.company,
            role=cols[3] or base.role,
            score=cols[4] or base.score,
            has_pdf="✅" in cols[6],
            notes=cols[8],
        )
    return merged


def load_evaluations(career_ops_dir: Path) -> list[Evaluation]:
    """Todas las evaluaciones conocidas (informes y filas del tracker), por número de informe."""
    reports = _read_reports(career_ops_dir / "reports")
    merged = _merge_tracker_rows(career_ops_dir / "data" / "applications.md", reports)
    return [merged[num] for num in sorted(merged)]


def _read_jds(jds_dir: Path) -> dict[str, dict]:
    if not jds_dir.is_dir():
        return {}
    return {meta["file"]: meta for meta in (parse_jd_file(p) for p in sorted(jds_dir.glob("*.md")))}


def _evaluation_city(ev: Evaluation, jds: dict[str, dict], city_by_url: dict[str, str], cities: list[City]) -> str:
    """Ciudad de una evaluación: por la JD que cita el informe, por su URL y, si no, por las notas del tracker."""
    jd = jds.get(ev.jd_ref)
    if jd:
        return city_of_jd(jd, cities)
    return city_by_url.get(normalize_url(ev.url)) or detect_city(ev.notes, cities, default=cities[0].name)


def load_evaluated_index(career_ops_dir: Path, cities: list[City]) -> EvaluatedIndex:
    evaluations = load_evaluations(career_ops_dir)
    if not evaluations:
        return EvaluatedIndex()

    jds = _read_jds(career_ops_dir / "jds")
    city_by_url = {
        url_key: city_of_jd(meta, cities)
        for meta in jds.values()
        if (url_key := normalize_url(meta.get("url", "")))
    }
    by_ref: dict[str, Evaluation] = {}
    by_url: dict[str, Evaluation] = {}
    by_key: dict[str, tuple[Evaluation, ...]] = {}
    # En orden ascendente: si una oferta se evaluó dos veces, gana el informe más reciente
    for ev in evaluations:
        cited_jd = jds.get(ev.jd_ref)
        if ev.jd_ref:
            by_ref[ev.jd_ref] = ev
        for url in (ev.url, cited_jd.get("url", "") if cited_jd else ""):
            url_key = normalize_url(url)
            if url_key:
                by_url[url_key] = ev
        if ev.company and ev.role:
            city = _evaluation_city(ev, jds, city_by_url, cities)
            key = canonical_job_key(clean(ev.company), clean(ev.role), city)
            by_key[key] = (*by_key.get(key, ()), ev)
    return EvaluatedIndex(by_ref=by_ref, by_url=by_url, by_key=by_key)
