"""Ciudades objetivo del pipeline (Barcelona, Madrid) y asignación de cada oferta a una de ellas.

La ciudad sale del texto de ubicación de la oferta; si nombra explícitamente otra provincia/ciudad
española fuera de las configuradas (p. ej. Almería, Toledo, Zaragoza) se reconoce para descartarla;
si solo indica «Spain» o una localidad del área metropolitana sin alias, se infiere del cuerpo o de
la ciudad de la búsqueda que la trajo.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class City:
    name: str
    aliases: tuple[str, ...]
    linkedin_location: str
    tecnoempleo_province: str


DEFAULT_CITIES: tuple[City, ...] = (
    City("Barcelona", ("barcelona", "catalonia", "cataluña", "catalunya"), "Barcelona, Catalonia, Spain", "240"),
    City("Madrid", ("madrid",), "Madrid, Community of Madrid, Spain", "263"),
)

# Provincias y capitales españolas fuera de Barcelona/Madrid (forma normalizada sin tildes -> etiqueta).
# Permite descartar ofertas que LinkedIn/Tecnoempleo cuelan de otras provincias en lugar de asignarlas por fallback.
OTHER_SPANISH_LOCATIONS: tuple[tuple[str, str], ...] = (
    ("almeria", "Almería"),
    ("toledo", "Toledo"),
    ("zaragoza", "Zaragoza"),
    ("valencia", "Valencia"),
    ("sevilla", "Sevilla"),
    ("seville", "Sevilla"),
    ("malaga", "Málaga"),
    ("bilbao", "Bilbao"),
    ("bizkaia", "Bizkaia"),
    ("vizcaya", "Vizcaya"),
    ("san sebastian", "San Sebastián"),
    ("donostia", "San Sebastián"),
    ("gipuzkoa", "Gipuzkoa"),
    ("guipuzcoa", "Guipúzcoa"),
    ("vitoria", "Vitoria"),
    ("alava", "Álava"),
    ("araba", "Álava"),
    ("alicante", "Alicante"),
    ("alacant", "Alicante"),
    ("murcia", "Murcia"),
    ("granada", "Granada"),
    ("cordoba", "Córdoba"),
    ("cadiz", "Cádiz"),
    ("valladolid", "Valladolid"),
    ("a coruna", "A Coruña"),
    ("la coruna", "A Coruña"),
    ("vigo", "Vigo"),
    ("pontevedra", "Pontevedra"),
    ("santiago de compostela", "Santiago de Compostela"),
    ("asturias", "Asturias"),
    ("oviedo", "Oviedo"),
    ("gijon", "Gijón"),
    ("cantabria", "Cantabria"),
    ("santander", "Santander"),
    ("navarra", "Navarra"),
    ("pamplona", "Pamplona"),
    ("la rioja", "La Rioja"),
    ("logrono", "Logroño"),
    ("burgos", "Burgos"),
    ("salamanca", "Salamanca"),
    ("leon", "León"),
    ("palma", "Palma"),
    ("mallorca", "Mallorca"),
    ("baleares", "Baleares"),
    ("balearic", "Baleares"),
    ("las palmas", "Las Palmas"),
    ("tenerife", "Tenerife"),
    ("canarias", "Canarias"),
    ("canary islands", "Canarias"),
    ("extremadura", "Extremadura"),
    ("badajoz", "Badajoz"),
    ("caceres", "Cáceres"),
    ("albacete", "Albacete"),
    ("ciudad real", "Ciudad Real"),
    ("cuenca", "Cuenca"),
    ("guadalajara", "Guadalajara"),
    ("jaen", "Jaén"),
    ("huelva", "Huelva"),
    ("castellon", "Castellón"),
    ("castello", "Castellón"),
    ("castile-la mancha", "Castilla-La Mancha"),
    ("castilla-la mancha", "Castilla-La Mancha"),
    ("castilla y leon", "Castilla y León"),
    ("aragon", "Aragón"),
    ("galicia", "Galicia"),
    ("andalucia", "Andalucía"),
    ("andalusia", "Andalucía"),
    ("pais vasco", "País Vasco"),
    ("basque country", "País Vasco"),
    ("euskadi", "Euskadi"),
)

_REMOTE_LOC_RE = re.compile(r"\b(?:remoto|remote|teletrabajo|anywhere)\b", re.I)
_COUNTRY_ONLY_RE = re.compile(r"^(?:spain|espa[ñn]a|es)?$", re.I)
_OFFICE_BEFORE_RE = re.compile(
    r"\b(?:oficina|sede|office|hub|headquarters|hq|h[ií]brido|hybrid|presencial|on-?site|"
    r"based\s+in|located\s+in|ubicad[oa]\s+en|ubicaci[oó]n)\b[^.\n]{0,40}?\b({aliases})\b",
    re.I,
)
_OFFICE_AFTER_RE = re.compile(
    r"\b({aliases})\s+(?:office|hub|hq|headquarters|oficina|sede)\b",
    re.I,
)


def _strip_accents_lower(text: str) -> str:
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


def load_cities(cfg: dict) -> list[City]:
    """Lee `locations` de config_pipeline.json; con el formato antiguo (`location`) usa esa única ciudad."""
    raw = cfg.get("locations")
    if raw:
        return [
            City(
                name=loc["city"],
                aliases=tuple(a.lower() for a in loc.get("aliases") or [loc["city"]]),
                linkedin_location=loc.get("linkedin_location", f"{loc['city']}, Spain"),
                tecnoempleo_province=str(loc.get("tecnoempleo_province", "")),
            )
            for loc in raw
        ]
    legacy = cfg.get("location")
    if not legacy:
        return list(DEFAULT_CITIES)
    known = {c.name.lower(): c for c in DEFAULT_CITIES}
    return [known.get(legacy.lower(), City(legacy, (legacy.lower(),), f"{legacy}, Spain", ""))]


def select_cities(cities: list[City], names: Iterable[str] | None) -> list[City]:
    """Ciudades configuradas que se han pedido por nombre, en el orden de la configuración.

    Sin nombres devuelve todas. Acepta mayúsculas/minúsculas y listas separadas por comas
    ("Barcelona,Madrid"). Un nombre que no está configurado es un error, no se ignora.
    """
    # minúsculas -> tal como se escribió, para citarlo igual en el mensaje de error
    wanted = {part.strip().lower(): part.strip() for name in (names or []) for part in name.split(",") if part.strip()}
    if not wanted:
        return list(cities)
    configured = {c.name.lower() for c in cities}
    unknown = [written for key, written in sorted(wanted.items()) if key not in configured]
    if unknown:
        available = ", ".join(c.name for c in cities)
        raise ValueError(f"Ciudad no configurada: {', '.join(unknown)}. Disponibles: {available}")
    return [c for c in cities if c.name.lower() in wanted]


def detect_city(location_text: str, cities: list[City], default: str) -> str:
    text = (location_text or "").lower()
    for city in cities:
        if any(alias in text for alias in city.aliases):
            return city.name
    return default


def is_remote_location(location_text: str) -> bool:
    return bool(_REMOTE_LOC_RE.search(location_text or ""))


def is_ambiguous_country_only(location_text: str) -> bool:
    cleaned = re.sub(r"[\s,·/-]+", " ", (location_text or "").strip())
    return bool(_COUNTRY_ONLY_RE.match(cleaned))


def detect_external_spanish_city(location_text: str, cities: list[City]) -> str | None:
    """Devuelve el nombre de otra provincia/ciudad española si `location_text` está fuera de `cities`.

    Si la ubicación menciona alguna ciudad configurada o es explícitamente remota, devuelve None.
    """
    if not location_text or is_remote_location(location_text):
        return None
    lower = location_text.lower()
    for city in cities:
        if any(alias in lower for alias in city.aliases):
            return None
    configured_aliases = {_strip_accents_lower(a) for c in cities for a in c.aliases}
    norm = _strip_accents_lower(location_text)
    for token, label in OTHER_SPANISH_LOCATIONS:
        if token in configured_aliases:
            continue
        if re.search(rf"\b{re.escape(token)}\b", norm):
            return label
    return None


def infer_city_from_body(body: str, cities: list[City]) -> str | None:
    """Detecta la ciudad de oficina/sede en el cuerpo de la JD cuando `location` solo pone «Spain»."""
    if not body or not cities:
        return None
    alias_to_city: dict[str, str] = {}
    for city in cities:
        for alias in city.aliases:
            alias_to_city[_strip_accents_lower(alias)] = city.name
    escaped = "|".join(sorted((re.escape(a) for a in alias_to_city), key=len, reverse=True))
    norm_body = _strip_accents_lower(body)
    for template in (_OFFICE_AFTER_RE.pattern, _OFFICE_BEFORE_RE.pattern):
        m = re.search(template.replace("{aliases}", escaped), norm_body, re.I)
        if m:
            return alias_to_city.get(m.group(1).lower())
    return None


def resolve_scrape_city(location_text: str, cities: list[City], default: str, body: str = "") -> str:
    """Resuelve la ciudad de una oferta scrapeada.

    1. Alias de ciudad objetivo en `location_text`.
    2. Otra provincia/ciudad española explícita -> se devuelve ese nombre (para poder filtrarla fuera).
    3. Si `location_text` solo pone «Spain» / vacío, intenta inferir sede desde `body`.
    4. Fallback a `default` (ciudad de la búsqueda).
    """
    lower = (location_text or "").lower()
    for city in cities:
        if any(alias in lower for alias in city.aliases):
            return city.name
    external = detect_external_spanish_city(location_text, cities)
    if external:
        return external
    if body and (is_ambiguous_country_only(location_text) or is_remote_location(location_text)):
        inferred = infer_city_from_body(body, cities)
        if inferred:
            return inferred
    return default


def city_of_jd(meta: dict, cities: list[City]) -> str:
    """Ciudad de una JD guardada: `city:` del frontmatter o, en JDs antiguas, deducida de `location:`.

    Las JDs anteriores al soporte multi-ciudad se scrapearon todas para la primera ciudad (Barcelona).
    """
    if meta.get("city") in {c.name for c in cities}:
        return meta["city"]
    return detect_city(meta.get("location", ""), cities, default=cities[0].name)
