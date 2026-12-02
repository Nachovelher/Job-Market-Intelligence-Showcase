"""Pre-filtrado semántico y por reglas sobre el cuerpo de la JD (estilo Resume-Matcher / JobFunnel).

Evalúa cada oferta contra:
1. Blacklist de empresas / portales de spam.
2. Requisitos duros de seniority en el cuerpo de la oferta (> max_experience_years).
3. Idiomas obligatorios no presentes en cv.md (en título o cuerpo: alemán, francés, mandarín, etc.).
4. Afinidad local (0-100%) cruzando keywords ponderadas de perfil, similitud TF-IDF real con cv.md,
   ajuste por familia de rol y penalizaciones suaves por hard gaps frecuentes.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from jd_store import parse_jd_file, read_text_utf8

CV_PATH = Path(__file__).resolve().parent / "career-ops" / "cv.md"
JDS_DIR = Path(__file__).resolve().parent / "career-ops" / "jds"

# Patrones que detectan exigencia explícita de N años de experiencia.
# En un rango ("5 - 6 años", "de 2 a 4 años") el grupo 1 es el mínimo.
_YEARS_NUM = r"(?<!\d)(\d{1,2})"
_YEARS_RANGE = r"(?:\s*(?:[-–]|a|to|y|o|and)\s*\d{1,2})?"
_YEARS_UNIT = r"(?:a[ñn]os|years?|yrs?|ans)"
_EXPERIENCE = r"(?:experiencia|experience)"
EXP_YEARS_PATTERNS = [
    # "mínimo de 5 - 6 años", "at least 6+ years", "min 3 years", "over 4 years"
    re.compile(
        r"\b(?:m[ií]n(?:imo|imum)?\.?(?:\s+(?:de|of))?|al\s+menos|at\s+least|over|more\s+than)\s*"
        rf"{_YEARS_NUM}{_YEARS_RANGE}\s*\+?\s*{_YEARS_UNIT}\b",
        re.I,
    ),
    # "5+ years of professional experience", "unos 5 años de experiencia", "3 - 4 años de experiencia en PL/SQL"
    re.compile(
        rf"{_YEARS_NUM}{_YEARS_RANGE}\s*\+?\s*{_YEARS_UNIT}\s+(?:(?:de|of|en|in)\s+)?(?:[\w-]+\s+){{0,2}}?{_EXPERIENCE}",
        re.I,
    ),
    # "experiencia mínima: 2 años", "experience of 3 years"
    re.compile(
        rf"{_EXPERIENCE}\s+(?:m[ií]nima|previa|demostrable|required)?\s*(?:de\s+|of\s+|:\s*)?"
        rf"{_YEARS_NUM}\s*(?:\+|a\s+\d{{1,2}}|-\s*\d{{1,2}}|o\s+m[aá]s)?\s*{_YEARS_UNIT}\b",
        re.I,
    ),
]
MIN_PLAUSIBLE_YEARS = 1
MAX_PLAUSIBLE_YEARS = 15

# "una empresa (líder del sector) con más de 12 años de experiencia": los años hablan de la empresa, no del
# candidato. Solo cuenta si el sustantivo de empresa rige el «con/with» que precede al número:
# "nuestra empresa busca un perfil con mínimo 5 años" sigue siendo un requisito.
_CANDIDATE_NOUN = r"(?:perfil|candidat|persona|profesional|profile|someone|person|analista|analyst|ingenier|engineer)"
COMPANY_AGE_RE = re.compile(
    r"\b(?:empresa|compañ[ií]a|company|consultora|consultancy|firma?|agencia|agency|grupo|group|startup)"
    rf"(?:\s+(?!{_CANDIDATE_NOUN})[\w-]+){{0,4}}?"
    r"\s+(?:con|with)\s+(?:(?:m[aá]s\s+de|over|more\s+than|casi|nearly|almost)\s+)?$",
    re.I,
)
SENTENCE_BREAK_RE = re.compile(r"[.\n;:•]")
COMPANY_CONTEXT_CHARS = 80
# Las JDs scrapeadas traen rachas largas de espacios y saltos: sin compactarlas, los `\s*` encadenados
# de los patrones de años hacen backtracking cúbico (segundos por JD)
HORIZONTAL_SPACE_RUN_RE = re.compile(r"[^\S\n]+")
LINE_BREAK_RUN_RE = re.compile(r"\s*\n\s*")

# Idiomas adicionales obligatorios (Nacho tiene Español, Catalán, Inglés B2)
_OTHER_LANGS = (
    r"(?:german|alem[aá]n|french|franc[eé]s|dutch|holand[eé]s|neerland[eé]s|italian|italiano|"
    r"portuguese|portugu[eé]s|chinese|chino|mandar[ií]n|japanese|japon[eé]s|arabic|[aá]rabe|"
    r"polish|polaco|russian|ruso|nordic|n[oó]rdic[oa]s?|swedish|sueco|danish|dan[eé]s|"
    r"norwegian|noruego|finnish|fin[eé]s|asian\s+languages?)"
)
_LANG_LEVEL_PREFIX = (
    r"(?:fluent|native|c1|c2|biling[uü]e|bilingual|proficient|proficiency|advanced|high\s+level|"
    r"imprescindible|indispensable|mandatory|required)"
)
_LANG_LEVEL_SUFFIX = (
    r"(?:c1|c2|nativ[oa]|native(?:\s+speaker)?|fluent|biling[uü]e|bilingual|proficient|"
    r"imprescindible|indispensable|mandatory|required|speaker)"
)
MANDATORY_OTHER_LANG_RE = re.compile(
    rf"\b{_LANG_LEVEL_PREFIX}\s+(?:level\s+(?:of|in)\s+|in\s+|en\s+|nivel\s+(?:alto\s+)?de\s+)?{_OTHER_LANGS}\b"
    rf"|\b{_OTHER_LANGS}\s+(?:language\s+)?{_LANG_LEVEL_SUFFIX}\b",
    re.I,
)
# En el título una mención a un tercer idioma (o "Multilingual") casi siempre significa requisito duro
TITLE_OTHER_LANG_RE = re.compile(rf"\b(?:{_OTHER_LANGS}|multilingual|multiling[uü]e)\b", re.I)

# Inglés C1/C2 o nativo exigido explícitamente: penalización suave (no descarte duro) frente a B2
ENGLISH_HIGH_RE = re.compile(
    r"\b(?:english|ingl[eé]s)\s+(?:c1|c2|native|nativo|biling[uü]e|bilingual)\b"
    r"|\b(?:c1|c2|native|biling[uü]e|bilingual)\s+(?:level\s+(?:of|in)\s+|nivel\s+de\s+)?(?:english|ingl[eé]s)\b",
    re.I,
)

# Términos de dominio compartidos con market_pulse. Son estrictos a propósito: «producción», «stock» y
# «operations» sueltos casi siempre son jerga de software o de startup («en producción», «stock options»),
# y «dynamics» solo cuenta como ERP junto al producto de Microsoft.
ERP_RE = re.compile(
    r"\b(?:erp|ekon|cegid|sap|navision|business\s+central|odoo|netsuite|d365|"
    r"microsoft\s+dynamics|dynamics\s*(?:365|nav|ax|bc|crm))\b",
    re.I,
)
SUPPLY_CHAIN_RE = re.compile(
    r"\b(?:supply\s+chain|cadena\s+de\s+suministro|log[ií]stica|logistics|compras|procurement|aprovisionamiento|"
    r"inventarios?|otif|almac[eé]n|manufacturing|demand\s+planning|production\s+planning|"
    r"(?:planificaci[oó]n|control|gesti[oó]n)\s+de\s+(?:la\s+|el\s+)?(?:producci[oó]n|stocks?)|"
    r"stock\s+(?:management|control|levels))\b",
    re.I,
)

# Pesos de afinidad alineados con el CV y transición de Nacho (ERP Supply Chain -> Data / BI / IA)
SKILL_WEIGHTS: list[tuple[str, re.Pattern, float]] = [
    ("SQL", re.compile(r"\b(?:sql|t-sql|pl/sql|postgresql|mysql|sql\s+server)\b", re.I), 14.0),
    ("ERP", ERP_RE, 14.0),
    ("Supply Chain", SUPPLY_CHAIN_RE, 14.0),
    ("Qlik", re.compile(r"\b(?:qlik|qlik\s*sense|qlikview)\b", re.I), 13.0),
    ("Master Data", re.compile(r"\b(?:datos\s+maestros|master\s+data|mdm|data\s+governance|calidad\s+del?\s+dato|data\s+quality|coupa|ebuy|servicenow)\b", re.I), 11.0),
    ("BI / Dashboards", re.compile(r"\b(?:power\s*bi|tableau|looker|metabase|superset|business\s+intelligence|cuadros?\s+de\s+mando|dashboards?|reporting|kpis?)\b", re.I), 11.0),
    ("Python", re.compile(r"\b(?:python|pandas|numpy|jupyter|scikit-learn)\b", re.I), 7.0),
    # Solo conceptos ETL/DWH transferibles (herramientas cloud/Fabric/Snowflake/dbt ausentes en cv.md no suman)
    ("Data / ETL", re.compile(r"\b(?:etl|elt|data\s+warehouse|dwh|modelado\s+de\s+datos|data\s+modeling|ssis)\b", re.I), 6.0),
    ("IA / Automatización", re.compile(r"\b(?:inteligencia\s+artificial|artificial\s+intelligence|llm|claude|openai|genai|automatizaci[oó]n|automation|n8n|power\s+automate)\b", re.I), 8.0),
    ("Excel", re.compile(r"\b(?:excel|tablas\s+din[aá]micas|pivot\s+tables|vba|power\s+query)\b", re.I), 5.0),
]

PRIMARY_TITLE_RE = re.compile(
    r"\b(?:data\s+analyst|analista\s+de\s+datos|bi\s+analyst|analista\s+bi|business\s+intelligence|"
    r"analytics\s+engineer|supply\s+chain\s+analyst|analista\s+de?\s+supply\s+chain|operaciones|"
    r"operations\s+analyst|reporting\s+analyst|master\s+data|datos\s+maestros|erp|"
    r"process\s+automation|automatizaci[oó]n\s+de\s+procesos)\b",
    re.I,
)
JUNIOR_TITLE_RE = re.compile(r"\b(?:junior|jr\.?)\b", re.I)

# Ajuste por familia de rol según el título, calibrado con las notas del evaluador (31 evaluaciones a
# 2026-11): Analyst/BI 3.05 de media, Data Engineer 2.38, AI Engineer 2.32, Data Scientist/ML 1.84.
# Un punto del evaluador equivale a unos 22 puntos de afinidad. Gana la primera familia que encaja.
TITLE_FAMILY_ADJUSTMENTS: list[tuple[str, re.Pattern, float]] = [
    (
        "Data Scientist / ML",
        re.compile(r"scientist|cient[ií]fic[oa]\s+de\s+datos|machine\s+learning|deep\s+learning|\bml\b", re.I),
        -25.0,
    ),
    (
        "AI Engineer",
        re.compile(r"\b(?:ai|ia)\b|inteligencia\s+artificial|artificial\s+intelligence|\bllms?\b|\bgenai\b|prompt", re.I),
        -15.0,
    ),
    (
        "Data Engineer",
        re.compile(
            r"data\s+engineer|ingenier[oa]\s+de\s+datos|big\s+data|\b(?:spark|scala)\b|full[\s-]?stack|backend|"
            r"software\s+engineer",
            re.I,
        ),
        -15.0,
    ),
]

# Stacks que en las evaluaciones reales producen notas < 2.5 cuando son el núcleo de la oferta (ausentes en cv.md)
HARD_GAP_PENALTIES: list[tuple[str, re.Pattern, float]] = [
    ("Big Data / Spark / Snowflake", re.compile(r"\b(?:pyspark|spark|scala|snowflake|databricks)\b", re.I), -8.0),
    ("Microsoft Fabric", re.compile(r"\b(?:microsoft\s+fabric|ms\s+fabric|onelake|lakehouse)\b", re.I), -8.0),
    ("Cloud DWH / dbt", re.compile(r"\b(?:dbt|bigquery|redshift|azure\s+synapse|azure\s+data\s+factory)\b", re.I), -6.0),
    ("ML / Deep Learning", re.compile(r"\b(?:pytorch|tensorflow|keras|bayesian|meridian|xgboost)\b", re.I), -8.0),
    ("English C1/C2", ENGLISH_HIGH_RE, -5.0),
]
MAX_HARD_GAP_PENALTY = -18.0

STOPWORDS = {
    "de", "la", "el", "en", "y", "a", "los", "del", "se", "las", "por", "un", "para", "con", "no", "una",
    "su", "al", "lo", "como", "mas", "más", "pero", "sus", "le", "ya", "o", "este", "si", "porque", "esta",
    "sobre", "entre", "desde", "hasta", "también", "tambien", "todo", "todos", "nuestro", "nuestra",
    "empresa", "equipo", "buscamos", "puesto", "trabajo", "experiencia", "conocimientos", "nivel", "sector",
    "the", "and", "to", "of", "in", "for", "with", "on", "is", "as", "are", "that", "be", "at", "by",
    "from", "or", "an", "you", "will", "we", "our", "your", "this", "have", "has", "work", "working",
    "about", "role", "team", "company", "looking", "experience", "skills", "years", "join", "including",
    "ability", "strong", "across", "within", "using", "support", "new", "their", "they", "who",
}


@dataclass
class MatchResult:
    passed: bool
    score: float
    matched_skills: list[str]
    reject_reason: str | None = None
    max_years_found: int = 0


def _tokenize(text: str) -> Counter:
    words = re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9]{3,}", text.lower())
    return Counter(w for w in words if w not in STOPWORDS)


def _cosine_similarity(c1: Mapping[str, float], c2: Mapping[str, float]) -> float:
    if not c1 or not c2:
        return 0.0
    common = set(c1.keys()) & set(c2.keys())
    num = sum(c1[k] * c2[k] for k in common)
    den1 = math.sqrt(sum(v * v for v in c1.values()))
    den2 = math.sqrt(sum(v * v for v in c2.values()))
    if den1 == 0 or den2 == 0:
        return 0.0
    return num / (den1 * den2)


def build_idf(documents: Iterable[str]) -> dict[str, float]:
    """Calcula pesos IDF suavizados (`log((1+N)/(1+df)) + 1`) sobre un corpus de textos."""
    df: Counter[str] = Counter()
    total_docs = 0
    for doc in documents:
        tokens = _tokenize(doc)
        if not tokens:
            continue
        total_docs += 1
        df.update(tokens.keys())
    if total_docs == 0:
        return {}
    return {term: math.log((1.0 + total_docs) / (1.0 + freq)) + 1.0 for term, freq in df.items()}


def _tfidf_cosine_similarity(c1: Counter, c2: Counter, idf: Mapping[str, float] | None = None) -> float:
    """Similitud coseno ponderada por TF-IDF (cae a TF plano si no hay corpus IDF)."""
    if not c1 or not c2:
        return 0.0
    if not idf:
        return _cosine_similarity(c1, c2)
    default_idf = max(idf.values(), default=1.0)
    w1 = {k: (1.0 + math.log(v)) * idf.get(k, default_idf) for k, v in c1.items()}
    w2 = {k: (1.0 + math.log(v)) * idf.get(k, default_idf) for k, v in c2.items()}
    return _cosine_similarity(w1, w2)


_CV_TOKENS: Counter | None = None
_CORPUS_IDF: dict[str, float] | None = None


def reset_caches() -> None:
    """Limpia cachés en memoria de CV e IDF (útil para tests o tras cambiar cv.md)."""
    global _CV_TOKENS, _CORPUS_IDF
    _CV_TOKENS = None
    _CORPUS_IDF = None


def get_cv_tokens() -> Counter:
    global _CV_TOKENS
    if _CV_TOKENS is None:
        if CV_PATH.exists():
            _CV_TOKENS = _tokenize(read_text_utf8(CV_PATH))
        else:
            _CV_TOKENS = Counter()
    return _CV_TOKENS


def get_corpus_idf(jds_dir: Path | None = None) -> dict[str, float]:
    global _CORPUS_IDF
    if jds_dir is not None:
        if not jds_dir.is_dir():
            return {}
        docs = [f"{m['title']}\n{m['body']}" for m in (parse_jd_file(p) for p in sorted(jds_dir.glob("*.md")))]
        return build_idf(docs)
    if _CORPUS_IDF is None:
        if JDS_DIR.is_dir():
            docs = [f"{m['title']}\n{m['body']}" for m in (parse_jd_file(p) for p in sorted(JDS_DIR.glob("*.md")))]
            _CORPUS_IDF = build_idf(docs)
        else:
            _CORPUS_IDF = {}
    return _CORPUS_IDF


def _title_family_adjustment(title: str) -> tuple[str, float]:
    for name, pattern, points in TITLE_FAMILY_ADJUSTMENTS:
        if pattern.search(title or ""):
            return name, points
    return "", 0.0


def title_family(title: str) -> str:
    """Familia de rol penalizada a la que pertenece el título ('' si es de las que mejor puntúan)."""
    return _title_family_adjustment(title)[0]


def _hard_gap_penalty(full_text: str) -> float:
    total = sum(pts for _, pat, pts in HARD_GAP_PENALTIES if pat.search(full_text))
    return max(MAX_HARD_GAP_PENALTY, total)


def _describes_company(text: str, number_start: int) -> bool:
    """True si la frase atribuye los años a la empresa ("una empresa con más de 12 años de experiencia")."""
    window = text[max(0, number_start - COMPANY_CONTEXT_CHARS):number_start]
    same_sentence = SENTENCE_BREAK_RE.split(window)[-1]
    return bool(COMPANY_AGE_RE.search(same_sentence))


def _squeeze_whitespace(text: str) -> str:
    """Deja un solo espacio o un solo salto de línea entre palabras."""
    return LINE_BREAK_RUN_RE.sub("\n", HORIZONTAL_SPACE_RUN_RE.sub(" ", text))


def extract_min_experience_years(description: str) -> int:
    """Devuelve el máximo número de años mínimos exigidos explícitamente en la JD (0 si no detecta)."""
    if not description:
        return 0
    text = _squeeze_whitespace(description)
    found = [
        int(m.group(1))
        for pat in EXP_YEARS_PATTERNS
        for m in pat.finditer(text)
        if not _describes_company(text, m.start(1))
    ]
    return max((yrs for yrs in found if MIN_PLAUSIBLE_YEARS <= yrs <= MAX_PLAUSIBLE_YEARS), default=0)


def has_mandatory_other_language(title: str, description: str) -> bool:
    """True si el título o la descripción exigen un tercer idioma no presente en el CV."""
    if TITLE_OTHER_LANG_RE.search(title or ""):
        return True
    return bool(MANDATORY_OTHER_LANG_RE.search(f"{title or ''}\n{description or ''}"))


def evaluate_jd(
    title: str,
    company: str,
    description: str,
    company_blacklist: list[str] | None = None,
    max_experience_years: int = 4,
    min_affinity_score: float = 15.0,
    min_jd_chars: int = 150,
    idf: Mapping[str, float] | None = None,
) -> MatchResult:
    """Evalúa si una oferta pasa el filtro de contenido y calcula su afinidad local (0-100)."""
    comp_lower = (company or "").lower().strip()
    for blocked in (company_blacklist or []):
        if blocked.lower() in comp_lower:
            return MatchResult(False, 0.0, [], reject_reason=f"blacklisted_company:{blocked}")

    # Idioma obligatorio en el título se descarta incluso si la descripción es corta
    if TITLE_OTHER_LANG_RE.search(title or ""):
        return MatchResult(False, 0.0, [], reject_reason="mandatory_third_language")

    full_text = f"{title or ''}\n{description or ''}"
    has_full_desc = bool(description and len(description.strip()) >= min_jd_chars)

    # Si tenemos descripción completa, verificamos bloqueos duros en el cuerpo
    if has_full_desc:
        yrs = extract_min_experience_years(description)
        if yrs > max_experience_years:
            return MatchResult(
                False,
                0.0,
                [],
                reject_reason=f"requires_{yrs}_years_gt_{max_experience_years}",
                max_years_found=yrs,
            )

        if has_mandatory_other_language(title, description):
            return MatchResult(False, 0.0, [], reject_reason="mandatory_third_language")
    else:
        yrs = 0

    # Calcular score por bloques de skills
    matched_skills: list[str] = []
    raw_skill_points = 0.0
    for label, pattern, weight in SKILL_WEIGHTS:
        if pattern.search(full_text):
            matched_skills.append(label)
            raw_skill_points += weight

    # Bonus si el título encaja directamente con los roles primarios o indica perfil junior
    title_bonus = 15.0 if PRIMARY_TITLE_RE.search(title or "") else 0.0
    junior_bonus = 8.0 if JUNIOR_TITLE_RE.search(title or "") else 0.0

    # Similitud léxica TF-IDF contra cv.md (aporta hasta 25 puntos)
    cv_tokens = get_cv_tokens()
    jd_tokens = _tokenize(full_text)
    corpus_idf = idf if idf is not None else get_corpus_idf()
    cos_sim = _tfidf_cosine_similarity(cv_tokens, jd_tokens, corpus_idf)
    lexical_points = min(25.0, cos_sim * 95.0)

    # Familias de rol que el evaluador puntúa peor + penalización acotada por hard gaps del stack
    family_points = _title_family_adjustment(title)[1]
    gap_points = _hard_gap_penalty(full_text) if has_full_desc else 0.0

    raw_total = raw_skill_points + title_bonus + junior_bonus + lexical_points + family_points + gap_points
    total_score = min(100.0, max(0.0, round(raw_total, 1)))

    if has_full_desc and total_score < min_affinity_score:
        return MatchResult(
            False,
            total_score,
            matched_skills,
            reject_reason=f"low_affinity:{total_score}<{min_affinity_score}",
            max_years_found=yrs,
        )

    return MatchResult(True, total_score, matched_skills, reject_reason=None, max_years_found=yrs)
