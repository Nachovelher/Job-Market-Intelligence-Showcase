"""Claves canónicas para reconocer la misma oferta entre portales, ejecuciones e informes."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit

SLUG_MAX_CHARS = 60
LINKEDIN_JOB_ID_RE = re.compile(r"(?:jobs/view/(?:[^/?#]*-)?|currentJobId=)(\d{8,12})")
# Parámetros que solo sirven para seguimiento: no distinguen una oferta de otra
TRACKING_PARAMS = frozenset(
    {"refid", "trackingid", "trk", "trkinfo", "position", "pagenum", "originalsubdomain", "gh_src", "source", "src", "ref"}
)


# Prefijos que no identifican a la empresa: "Banco Santander" y "Banco Sabadell" son empresas distintas
GENERIC_COMPANY_PREFIXES = frozenset(
    {"grupo", "group", "grup", "banco", "bank", "the", "global", "la", "el", "los", "las"}
)
# Formas jurídicas que un portal añade y otro no ("Mática Partners S.L." / "Matica Partners")
LEGAL_FORM_TOKENS = frozenset(
    {"sl", "sa", "slu", "sau", "sas", "srl", "inc", "ltd", "llc", "gmbh", "ag", "bv", "plc", "corp", "co"}
)

# Ruido de modalidad/género/ciudad que un portal añade al título y otro no
_TITLE_NOISE_PARENS_RE = re.compile(
    r"\s*\((?:h/m/x|m/f/d|f/m/d|m/w/d|they/she/he|all\s+genders|h[ií]brido|hybrid|remoto|remote|"
    r"\d+%\s*remoto|100%\s*remoto|barcelona|madrid|spain|espa[ñn]a|bcn|mad)\)",
    re.I,
)
_TITLE_TRAILING_MODALITY_RE = re.compile(
    r"(?:\s*[,/\-–—]\s*(?:h[ií]brido|hybrid|presencial|remoto|remote|\d+%\s*remoto|100%\s*remoto|"
    r"barcelona|madrid|spain|espa[ñn]a))+\s*$",
    re.I,
)
_TITLE_LEADING_TAG_RE = re.compile(r"^(?:h[ií]brido|remote|remoto)(?:\s+(?:bcn|mad|barcelona|madrid))?\s*[-–—:]\s*", re.I)
_BODY_HEADING_RE = re.compile(r"^#[^\n]*\n+")


def clean(value: object) -> str:
    """Texto en una sola línea y sin '|'; '' si no es texto.

    Los campos scrapeados acaban en líneas de pipeline.md separadas por '|': un salto de línea o un '|'
    dentro de un título colaría una línea o una columna falsa en la cola.
    """
    return " ".join(value.split()).replace("|", "/") if isinstance(value, str) else ""


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")[:SLUG_MAX_CHARS]


def normalize_title_for_dedupe(title: str) -> str:
    """Limpia sufijos de modalidad/género/ciudad para deduplicar variantes del mismo puesto entre portales."""
    cleaned = _TITLE_NOISE_PARENS_RE.sub("", title or "")
    cleaned = _TITLE_LEADING_TAG_RE.sub("", cleaned)
    cleaned = _TITLE_TRAILING_MODALITY_RE.sub("", cleaned)
    return " ".join(cleaned.split()) or (title or "")


def canonical_job_key(company: str, title: str, city: str = "") -> str:
    """Clave título|raíz de empresa|ciudad. La raíz es la primera palabra no genérica del nombre."""
    tokens = [t for t in slugify(company or "").split("-") if t]
    comp_root = next((t for t in tokens if t not in GENERIC_COMPANY_PREFIXES), tokens[0] if tokens else "unknown")
    title_slug = slugify(title or "")
    city_slug = slugify(city or "")
    return f"{title_slug}|{comp_root}|{city_slug}" if city_slug else f"{title_slug}|{comp_root}"


def dedupe_job_key(company: str, title: str, city: str = "") -> str:
    """Clave canónica tolerando sufijos de modalidad/género («Power BI Developer, hibrido» == «Power BI Developer»)."""
    return canonical_job_key(company, normalize_title_for_dedupe(title), city)


def body_fingerprint(description: str, min_chars: int = 200) -> str:
    """Huella SHA-1 de los primeros 450 caracteres alfanuméricos del cuerpo de una JD ('' si es corta).

    Detecta ofertas idénticas publicadas bajo dos razones sociales («Beam Inc.» vs «Suntory Global Spirits»)
    o duplicadas entre «Spain» y una ciudad concreta.
    """
    if not description:
        return ""
    body = _BODY_HEADING_RE.sub("", description.strip())
    ascii_text = unicodedata.normalize("NFKD", body).encode("ascii", "ignore").decode().lower()
    norm = re.sub(r"[^a-z0-9]+", " ", ascii_text).strip()
    if len(norm) < min_chars:
        return ""
    return hashlib.sha1(norm[:450].encode("ascii")).hexdigest()[:16]


def company_tokens(company: str) -> frozenset[str]:
    """Palabras significativas del nombre de empresa (sin formas jurídicas ni iniciales sueltas)."""
    tokens = [t for t in slugify(company or "").split("-") if t]
    significant = [t for t in tokens if len(t) > 1 and t not in LEGAL_FORM_TOKENS]
    return frozenset(significant or tokens)


def same_company(left: str, right: str) -> bool:
    """Misma empresa aunque un portal añada país o forma jurídica ("Glovo" / "Glovo Spain").

    Un nombre debe contener al otro y compartir alguna palabra que no sea un prefijo genérico:
    "Banco Santander" y "Banco Sabadell" no son la misma, ni "Banco" a secas lo es de ninguna.
    """
    left_tokens, right_tokens = company_tokens(left), company_tokens(right)
    if not (left_tokens <= right_tokens or right_tokens <= left_tokens):
        return False
    return bool((left_tokens & right_tokens) - GENERIC_COMPANY_PREFIXES)


def _is_tracking_param(name: str) -> bool:
    lowered = name.lower()
    return lowered.startswith("utm_") or lowered in TRACKING_PARAMS


def normalize_url(url: str) -> str:
    """Forma comparable de la URL de una oferta ('' si no es http).

    LinkedIn se reduce al id de la oferta; el resto queda sin esquema, sin `www.`, sin fragmento,
    sin parámetros de seguimiento y sin barra final. Los demás parámetros se conservan porque en
    portales como Indeed (`viewjob?jk=...`) son lo que identifica la oferta.
    """
    raw = (url or "").strip()
    if not raw.lower().startswith(("http://", "https://")):
        return ""
    parts = urlsplit(raw)
    host = parts.netloc.lower().removeprefix("www.")
    if "linkedin.com" in host:
        m_job = LINKEDIN_JOB_ID_RE.search(raw)
        if m_job:
            return f"linkedin:{m_job.group(1)}"
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if not _is_tracking_param(k)))
    return f"{host}{parts.path.rstrip('/')}" + (f"?{query}" if query else "")
