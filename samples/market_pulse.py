"""Analítica agregada del mercado laboral Data / BI / IA por ciudad: Barcelona y Madrid (Market Pulse).

Analiza las ofertas deduplicadas almacenadas en career-ops/jds/*.md (con ventana temporal opcional
`--days`), las reparte por ciudad (cities.py) y las cruza con cv.md para generar market_pulse.md y
market_pulse.json junto a este script: comparativa de skills, modalidades, salarios y top encajes.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from cities import city_of_jd, load_cities
from freshness import parse_scraped_date
from jd_matcher import ERP_RE, SUPPLY_CHAIN_RE, evaluate_jd
from jd_store import atomic_write, load_all_jds, parse_jd_file, read_text_utf8  # noqa: F401
from job_keys import body_fingerprint, dedupe_job_key, normalize_url

ROOT_DEV = Path(__file__).resolve().parent
CONFIG_PATH = ROOT_DEV / "config_pipeline.json"
CAREER_OPS = ROOT_DEV / "career-ops"
JDS_DIR = CAREER_OPS / "jds"
CV_PATH = CAREER_OPS / "cv.md"
MD_OUT = ROOT_DEV / "market_pulse.md"
JSON_OUT = ROOT_DEV / "market_pulse.json"
COMPARISON_TOP_N = 15
MIN_RELIABLE_SAMPLE = 10
UPSKILLING_TOP_N = 5
TOP_MATCHES_JSON = 15
TOP_MATCHES_MD = 12
MIN_PLAUSIBLE_SALARY = 18_000
MAX_PLAUSIBLE_SALARY = 150_000

SKILLS_CATALOG: list[tuple[str, str, re.Pattern]] = [
    ("SQL", "Datos & Bases de Datos", re.compile(r"\b(?:sql|t-sql|pl/sql|postgresql|mysql|sql\s+server)\b", re.I)),
    ("Python", "Programación & Data Science", re.compile(r"\b(?:python|pandas|numpy|scikit-learn|scipy)\b", re.I)),
    ("Power BI", "Business Intelligence", re.compile(r"\b(?:power\s*bi|dax|power\s+query)\b", re.I)),
    ("Excel Avanzado", "Business Intelligence", re.compile(r"\b(?:excel|tablas\s+din[aá]micas|pivot\s+tables|vba)\b", re.I)),
    ("Qlik (Sense / View)", "Business Intelligence", re.compile(r"\b(?:qlik|qlik\s*sense|qlikview)\b", re.I)),
    ("Tableau", "Business Intelligence", re.compile(r"\b(?:tableau)\b", re.I)),
    ("Looker / Looker Studio", "Business Intelligence", re.compile(r"\b(?:looker|data\s+studio)\b", re.I)),
    ("ERP (SAP / Ekon / Navision)", "Dominio & ERP", re.compile(rf"{ERP_RE.pattern}|\bcoupa\b", re.I)),
    ("SAP", "Dominio & ERP", re.compile(r"\bsap\b", re.I)),
    ("Supply Chain / Logística / Compras", "Dominio & ERP", SUPPLY_CHAIN_RE),
    ("Master Data / Data Governance", "Datos & Bases de Datos", re.compile(r"\b(?:datos\s+maestros|master\s+data|mdm|data\s+governance|data\s+quality|calidad\s+del?\s+dato)\b", re.I)),
    ("ETL / Data Warehousing", "Data Engineering", re.compile(r"\b(?:etl|elt|data\s+warehouse|dwh|modelado\s+dimensional|star\s+schema)\b", re.I)),
    ("dbt", "Data Engineering", re.compile(r"\b(?:dbt)\b", re.I)),
    ("Azure / Data Factory", "Cloud & Big Data", re.compile(r"\b(?:azure|data\s+factory|adf|synapse)\b", re.I)),
    ("Microsoft Fabric", "Cloud & Big Data", re.compile(r"\b(?:microsoft\s+fabric|ms\s+fabric)\b", re.I)),
    ("AWS", "Cloud & Big Data", re.compile(r"\b(?:aws|amazon\s+web\s+services|redshift|s3|athena|glue)\b", re.I)),
    ("GCP / BigQuery", "Cloud & Big Data", re.compile(r"\b(?:gcp|google\s+cloud|bigquery)\b", re.I)),
    ("Databricks / Spark", "Cloud & Big Data", re.compile(r"\b(?:databricks|spark|pyspark)\b", re.I)),
    ("Snowflake", "Cloud & Big Data", re.compile(r"\b(?:snowflake)\b", re.I)),
    ("Git / CI/CD", "Ingeniería de Software", re.compile(r"\b(?:git|github|gitlab|ci/cd|docker)\b", re.I)),
    ("LLMs / GenAI / Agentes", "IA & Automatización", re.compile(r"\b(?:llm|llms|genai|ia\s+generativa|generative\s+ai|openai|claude|langchain|rag|prompt\s+engineering)\b", re.I)),
    ("Automatización (Power Automate / n8n)", "IA & Automatización", re.compile(r"\b(?:power\s+automate|n8n|make\.com|integromat|zapier|rpa|uipath)\b", re.I)),
    ("Java", "Programación & Data Science", re.compile(r"\b(?:java)\b", re.I)),
    ("R", "Programación & Data Science", re.compile(r"\b(?:lenguaje\s+r|r\s+studio|rstudio)\b", re.I)),
]

LANG_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("Inglés", re.compile(r"\b(?:ingl[eé]s|english)\b", re.I)),
    ("Español", re.compile(r"\b(?:espa[ñn]ol|castellano|spanish)\b", re.I)),
    ("Catalán", re.compile(r"\b(?:catal[aá]n|catalan|catal[aà])\b", re.I)),
    ("Francés", re.compile(r"\b(?:franc[eé]s|french)\b", re.I)),
    ("Alemán", re.compile(r"\b(?:alem[aá]n|german)\b", re.I)),
]

# Limpieza de URLs y líneas de contacto antes de comprobar `in_cv` (evita falsos positivos como github.com -> Git)
_CV_URL_RE = re.compile(r"https?://\S+|\b(?:www\.)?(?:github|gitlab|linkedin)\.com/\S+", re.I)
_CV_CONTACT_LINE_RE = re.compile(r"^\*\*(?:GitHub|LinkedIn|Email|Tel[eé]fono|Portfolio|Web)\b.*$", re.I | re.M)

# Patrones de modalidad
_HYBRID_RE = re.compile(
    r"\b(?:h[ií]brido|hybrid|teletrabajo\s+parcial|semi-?presencial|modelo\s+mixto|trabajo\s+mixto|"
    r"\d\s*d[ií]as?\s+(?:en\s+oficina|presencial|de\s+teletrabajo|de\s+remoto|remotos?|in\s+office|remote|wfh|home\s+office))\b"
    r"|(?<!\d)[1-9]\d?%\s*(?:remoto|remote|teletrabajo)\b",
    re.I,
)
_FULL_REMOTE_RE = re.compile(
    r"\b(?:100%\s*(?:remoto|remote|teletrabajo)|full(?:y)?\s*remote|totalmente\s+remoto|"
    r"remoto\s+(?:en\s+)?espa[ñn]a|spain\s+remote|remote\s*\(?\s*spain\s*\)?)\b|\((?:remoto|remote)\)",
    re.I,
)
_NEGATED_REMOTE_RE = re.compile(r"\b(?:no\s+(?:es\s+)?remoto|sin\s+teletrabajo|not\s+remote|no\s+remote)\b", re.I)
_ANY_REMOTE_RE = re.compile(r"\b(?:remoto|remote|teletrabajo)\b", re.I)
_ONSITE_RE = re.compile(r"\b(?:presencial|on-?site|en\s+oficina|100%\s+presencial)\b", re.I)

# Extracción de bandas salariales anuales en EUR (p. ej. "35.000€ - 45.000€", "€48K - €54K", "up to 30k")
_SALARY_RANGE_K_RE = re.compile(r"(?:€\s*)?(\d{2,3})\s*[kK]\s*[-–aA]\s*(?:€\s*)?(\d{2,3})\s*[kK]")
_SALARY_RANGE_EUR_RE = re.compile(
    r"(?:€\s*)?(\d{2,3}[.,]\d{3})\s*(?:€|eur)?\s*[-–aA]\s*(?:€\s*)?(\d{2,3}[.,]\d{3})\s*(?:€|eur)",
    re.I,
)
_SALARY_SINGLE_K_RE = re.compile(r"(?:hasta|up\s+to|salario|sueldo|b[aá]nd[a]?|€)\s*:?\s*(?:€\s*)?(\d{2,3})\s*[kK]\b", re.I)


def strip_cv_contact_metadata(cv_text: str) -> str:
    """Quita URLs y cabecera de contacto de cv.md para no confundir enlaces (github.com) con skills."""
    without_lines = _CV_CONTACT_LINE_RE.sub("", cv_text or "")
    return _CV_URL_RE.sub("", without_lines)


def detect_modality(text: str, location: str = "") -> str:
    combined = f"{location}\n{text}" if location else text
    if _HYBRID_RE.search(combined):
        return "Híbrido"
    if _FULL_REMOTE_RE.search(combined) and not _NEGATED_REMOTE_RE.search(combined):
        return "100% Remoto"
    has_onsite = bool(_ONSITE_RE.search(combined))
    has_remote = bool(_ANY_REMOTE_RE.search(combined)) and not _NEGATED_REMOTE_RE.search(combined)
    if has_onsite and has_remote:
        return "Híbrido"
    if has_remote:
        return "100% Remoto"
    if has_onsite:
        return "Presencial"
    return "No especificado"


def _parse_int_salary(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        num = int(round(float(str(value).replace(".", "").replace(",", ""))))
    except ValueError:
        return None
    return num if MIN_PLAUSIBLE_SALARY <= num <= MAX_PLAUSIBLE_SALARY else None


def extract_salary_range(jd: dict) -> tuple[int, int] | None:
    """Devuelve (min_eur, max_eur) anual si consta en el frontmatter o en el texto de la JD."""
    fm_min = _parse_int_salary(jd.get("salary_min"))
    fm_max = _parse_int_salary(jd.get("salary_max"))
    if fm_min or fm_max:
        lo = fm_min or fm_max
        hi = fm_max or fm_min
        assert lo is not None and hi is not None
        return (min(lo, hi), max(lo, hi))

    text = f"{jd.get('title', '')}\n{jd.get('body', '')}"
    m_eur = _SALARY_RANGE_EUR_RE.search(text)
    if m_eur:
        lo = _parse_int_salary(m_eur.group(1))
        hi = _parse_int_salary(m_eur.group(2))
        if lo and hi:
            return (min(lo, hi), max(lo, hi))
    m_k = _SALARY_RANGE_K_RE.search(text)
    if m_k:
        lo = _parse_int_salary(int(m_k.group(1)) * 1000)
        hi = _parse_int_salary(int(m_k.group(2)) * 1000)
        if lo and hi:
            return (min(lo, hi), max(lo, hi))
    m_single = _SALARY_SINGLE_K_RE.search(text)
    if m_single:
        val = _parse_int_salary(int(m_single.group(1)) * 1000)
        if val:
            return (val, val)
    return None


def deduplicate_jds(jds: list[dict]) -> list[dict]:
    """Elimina JDs duplicadas por URL normalizada, huella de cuerpo o clave canónica (empresa+título)."""
    ordered = sorted(jds, key=lambda j: (len(j.get("body", "")), j.get("scraped", "")), reverse=True)
    seen_urls: set[str] = set()
    seen_fps: set[str] = set()
    seen_keys: set[str] = set()
    unique: list[dict] = []
    for jd in ordered:
        url_key = normalize_url(jd.get("url", ""))
        fp = body_fingerprint(jd.get("body", ""))
        ckey = dedupe_job_key(jd.get("company", ""), jd.get("title", ""), jd.get("city", ""))
        if (url_key and url_key in seen_urls) or (fp and fp in seen_fps) or (ckey and ckey in seen_keys):
            continue
        if url_key:
            seen_urls.add(url_key)
        if fp:
            seen_fps.add(fp)
        if ckey:
            seen_keys.add(ckey)
        unique.append(jd)
    return unique


def filter_jds_by_days(jds: list[dict], days: int, today: date | None = None) -> list[dict]:
    """Conserva solo JDs capturadas en los últimos `days` días (con `days <= 0` devuelve todas)."""
    if days <= 0:
        return jds
    ref_day = today or date.today()
    cutoff = ref_day - timedelta(days=days)
    kept: list[dict] = []
    for jd in jds:
        scraped = parse_scraped_date(jd.get("scraped", ""))
        if scraped is None or scraped >= cutoff:
            kept.append(jd)
    return kept


def make_bar(pct: float, width: int = 12) -> str:
    filled = round((pct / 100.0) * width)
    return "█" * filled + "░" * (width - filled)


def _pct(count: int, total: int) -> float:
    return round((count / total) * 100, 1) if total else 0.0


def _count_table(counter: Counter, total: int) -> dict[str, dict]:
    return {k: {"count": v, "pct": _pct(v, total)} for k, v in counter.most_common()}


def _profile_match(jd: dict) -> dict | None:
    res = evaluate_jd(jd["title"], jd["company"], jd["body"], max_experience_years=10, min_affinity_score=0.0)
    domain_hit = any(s in res.matched_skills for s in ("ERP", "Supply Chain", "Qlik", "Master Data"))
    if not domain_hit and res.score < 45.0:
        return None
    return {
        "title": jd["title"],
        "company": jd["company"],
        "source": jd.get("source", ""),
        "url": jd.get("url", ""),
        "file": jd.get("file", ""),
        "affinity_score": res.score,
        "matched_skills": res.matched_skills,
    }


def _summarize_salaries(ranges: list[tuple[int, int]]) -> dict:
    if not ranges:
        return {"sample_count": 0}
    mids = [(lo + hi) / 2.0 for lo, hi in ranges]
    return {
        "sample_count": len(ranges),
        "min_eur": min(lo for lo, _ in ranges),
        "median_mid_eur": int(round(statistics.median(mids))),
        "max_eur": max(hi for _, hi in ranges),
    }


def analyze_city(jds: list[dict], cv_text: str) -> dict:
    """Ranking de skills vs CV, modalidades, idiomas, salarios, portales y mejores encajes de una ciudad."""
    total = len(jds)
    clean_cv = strip_cv_contact_metadata(cv_text)
    skill_counts: Counter = Counter()
    lang_counts: Counter = Counter()
    source_counts: Counter = Counter()
    modality_counts: Counter = Counter()
    salary_ranges: list[tuple[int, int]] = []
    for jd in jds:
        full_text = f"{jd['title']}\n{jd['body']}"
        source_counts[jd.get("source") or "desconocido"] += 1
        modality_counts[detect_modality(full_text, location=jd.get("location", ""))] += 1
        skill_counts.update(name for name, _, pat in SKILLS_CATALOG if pat.search(full_text))
        lang_counts.update(name for name, pat in LANG_PATTERNS if pat.search(full_text))
        sal = extract_salary_range(jd)
        if sal:
            salary_ranges.append(sal)

    skills = [
        {
            "skill": name,
            "category": category,
            "count": skill_counts[name],
            "pct": _pct(skill_counts[name], total),
            "in_cv": bool(pat.search(clean_cv)),
        }
        for name, category, pat in SKILLS_CATALOG
        if skill_counts[name]
    ]
    matches = [m for m in (_profile_match(jd) for jd in jds) if m is not None]
    return {
        "total_jds_analyzed": total,
        "skills_ranking": sorted(skills, key=lambda s: s["count"], reverse=True),
        "sources": _count_table(source_counts, total),
        "modalities": _count_table(modality_counts, total),
        "languages": _count_table(lang_counts, total),
        "salaries": _summarize_salaries(salary_ranges),
        "top_profile_matches": sorted(matches, key=lambda m: m["affinity_score"], reverse=True)[:TOP_MATCHES_JSON],
    }


def _cv_status(in_cv: bool) -> str:
    return "✅ En tu CV" if in_cv else "🎯 Gap a cubrir"


def _count_rows(table: dict[str, dict], as_code: bool = False) -> list[str]:
    return [f"| {f'`{k}`' if as_code else k} | {v['count']} | {v['pct']}% |" for k, v in table.items()]


def _table(header: list[str], rows: list[str]) -> list[str]:
    return [*header, *rows] if rows else ["_Sin datos en estas ofertas._"]


def render_comparison(stats_by_city: dict[str, dict]) -> list[str]:
    """Tabla de las skills más pedidas con su % de ofertas en cada ciudad (en negrita la ciudad que más la pide)."""
    names = list(stats_by_city)
    pct_by_skill: dict[str, dict[str, float]] = {}
    in_cv: dict[str, bool] = {}
    for city, stats in stats_by_city.items():
        for s in stats["skills_ranking"]:
            pct_by_skill.setdefault(s["skill"], {})[city] = s["pct"]
            in_cv[s["skill"]] = s["in_cv"]
    ranked = sorted(pct_by_skill, key=lambda k: sum(pct_by_skill[k].values()), reverse=True)[:COMPARISON_TOP_N]

    def cell(skill: str, city: str) -> str:
        pct = pct_by_skill[skill].get(city, 0.0)
        return f"**{pct}%**" if pct and pct == max(pct_by_skill[skill].values()) else f"{pct}%"

    small = [f"{n} ({s['total_jds_analyzed']})" for n, s in stats_by_city.items() if s["total_jds_analyzed"] < MIN_RELIABLE_SAMPLE]
    warning = (
        [f"> ⚠️ Muestra pequeña en {', '.join(small)}: sus porcentajes aún son poco representativos.", ""]
        if small
        else []
    )
    return [
        f"## ⚖️ Comparativa de Skills: {' vs '.join(names)}",
        "",
        "| Skill / Herramienta | " + " | ".join(f"{n} (% ofertas)" for n in names) + " | Estado en tu CV |",
        "|---------------------|" + "|".join("---" for _ in names) + "|-----------------|",
        *(
            f"| **{skill}** | " + " | ".join(cell(skill, n) for n in names) + f" | {_cv_status(in_cv[skill])} |"
            for skill in ranked
        ),
        "",
        *warning,
    ]


def _skills_block(city: str, stats: dict) -> list[str]:
    total = stats["total_jds_analyzed"]
    rows = [
        f"| **{s['skill']}** | {s['category']} | {s['count']}/{total} | **{s['pct']}%** | "
        f"`{make_bar(s['pct'])}` | {_cv_status(s['in_cv'])} |"
        for s in stats["skills_ranking"]
    ]
    lines = [
        f"### 1. Ranking de Skills Técnicas en {city} vs Tu CV (`cv.md`)",
        "",
        *_table(
            [
                "| Skill / Herramienta | Categoría | Ofertas | % Mercado | Barra | Estado en tu CV |",
                "|---------------------|-----------|---------|-----------|-------|-----------------|",
            ],
            rows,
        ),
    ]
    gaps = [s for s in stats["skills_ranking"] if not s["in_cv"]][:UPSKILLING_TOP_N]
    if gaps:
        top_gaps = ", ".join(f"**{g['skill']}** ({g['pct']}%)" for g in gaps)
        lines.extend([
            "",
            f"> 💡 **Mayor retorno de aprendizaje (Upskilling ROI):** Las {len(gaps)} herramientas más pedidas "
            f"en {city} que aún no figuran en tu `cv.md` son: {top_gaps}.",
        ])
    return [*lines, ""]


def _modality_sources_block(stats: dict) -> list[str]:
    lines = [
        "### 2. Modalidad de Trabajo, Idiomas y Salarios",
        "",
        "| Modalidad | Ofertas | % |",
        "|-----------|---------|---|",
        *_count_rows(stats["modalities"]),
        "",
        *_table(["| Idioma mencionado | Ofertas | % |", "|-------------------|---------|---|"], _count_rows(stats["languages"])),
        "",
    ]
    sal = stats.get("salaries") or {}
    if sal.get("sample_count"):
        lines.extend([
            f"**Salarios publicados ({sal['sample_count']} ofertas):** "
            f"mín. `{sal['min_eur']:,} €` · mediana `{sal['median_mid_eur']:,} €` · máx. `{sal['max_eur']:,} €`".replace(",", "."),
            "",
        ])
    lines.extend([
        "### 3. Distribución por Portal de Origen",
        "",
        "| Fuente | JDs capturadas | % |",
        "|--------|----------------|---|",
        *_count_rows(stats["sources"], as_code=True),
        "",
    ])
    return lines


def _top_matches_block(stats: dict) -> list[str]:
    rows = []
    for dm in stats["top_profile_matches"][:TOP_MATCHES_MD]:
        link_str = f"[{dm['title']}]({dm['url']})" if dm["url"].startswith("http") else dm["title"]
        rows.append(
            f"| **{dm['affinity_score']:.0f}%** | {dm['company']} | {link_str} | "
            f"{', '.join(dm['matched_skills'])} | `{dm['source']}` |"
        )
    return [
        "### 4. Top Ofertas por Afinidad con tu Perfil (SQL + ERP + Supply Chain + BI)",
        "",
        *_table(
            [
                "| Afinidad | Empresa | Puesto | Skills detectadas | Fuente |",
                "|----------|---------|--------|-------------------|--------|",
            ],
            rows,
        ),
        "",
    ]


def render_city_section(city: str, stats: dict) -> list[str]:
    total = stats["total_jds_analyzed"]
    header = [f"## 🏙️ {city}", "", f"**Ofertas con JD analizadas:** `{total}`", ""]
    if not total:
        return [*header, f"_Sin ofertas con JD para {city} todavía: aparecerán tras la próxima ingesta._", ""]
    return [*header, *_skills_block(city, stats), *_modality_sources_block(stats), *_top_matches_block(stats)]


def render_report(stats_by_city: dict[str, dict], generated: str, window_days: int = 0) -> str:
    names = list(stats_by_city)
    grand_total = sum(s["total_jds_analyzed"] for s in stats_by_city.values())
    per_city = " · ".join(f"{n} `{s['total_jds_analyzed']}`" for n, s in stats_by_city.items())
    window_note = f" | **Ventana:** últimos {window_days} días" if window_days > 0 else ""
    lines = [
        f"# 📊 Market Pulse {' · '.join(names)} — Data, BI, ERP & IA",
        "",
        f"**Fecha del análisis:** {generated}{window_note} | **Total ofertas únicas con JD:** `{grand_total}` ({per_city})",
        "",
    ]
    if len(names) > 1 and grand_total:
        lines.extend(render_comparison(stats_by_city))
    for city, stats in stats_by_city.items():
        lines.extend(["---", "", *render_city_section(city, stats)])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Analítica agregada del mercado laboral por ciudad (Market Pulse)")
    parser.add_argument("--days", type=int, default=0, help="Analizar solo JDs capturadas en los últimos N días (0 = todas)")
    args = parser.parse_args()

    cfg = json.loads(read_text_utf8(CONFIG_PATH)) if CONFIG_PATH.exists() else {}
    cities = load_cities(cfg)
    raw_jds = load_all_jds(JDS_DIR)
    if not raw_jds:
        print("[market_pulse] No se encontraron JDs en career-ops/jds/")
        return

    jds = deduplicate_jds(filter_jds_by_days(raw_jds, args.days))
    dups_dropped = len(raw_jds) - len(jds)
    cv_text = read_text_utf8(CV_PATH) if CV_PATH.exists() else ""
    jd_cities = [city_of_jd(jd, cities) for jd in jds]
    stats_by_city = {
        c.name: analyze_city([jd for jd, jc in zip(jds, jd_cities, strict=True) if jc == c.name], cv_text)
        for c in cities
    }
    generated = date.today().isoformat()
    payload = {
        "generated_at": generated,
        "window_days": args.days,
        "total_jds_analyzed": len(jds),
        "raw_jds_count": len(raw_jds),
        "cities": stats_by_city,
    }
    atomic_write(JSON_OUT, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    atomic_write(MD_OUT, render_report(stats_by_city, generated, window_days=args.days))
    per_city = ", ".join(f"{c}={s['total_jds_analyzed']}" for c, s in stats_by_city.items())
    extra = f" ({dups_dropped} duplicadas/fuera de ventana omitidas)" if dups_dropped else ""
    print(f"[market_pulse] Analizadas {len(jds)} JDs únicas ({per_city}){extra} -> {MD_OUT}")


if __name__ == "__main__":
    main()
