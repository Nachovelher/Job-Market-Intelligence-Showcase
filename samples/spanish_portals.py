"""Scrapers adicionales para portales de empleo en España (Barcelona, Madrid):
- Randstad España (randstad.es)
- Robert Walters España (vía LinkedIn Guest Search API filtrada por empresa)
- Manfred (getmanfred.com)
- Tecnoempleo (tecnoempleo.com)
- Rescate de JDs de LinkedIn sin sesión (jobs-guest API)
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
from typing import Any
from urllib.parse import quote

import curl_cffi.requests as requests
import pandas as pd
from bs4 import BeautifulSoup
from markdownify import markdownify as md

LI_JOB_ID_RE = re.compile(r"(?:jobs/view/(?:[^/?#]*-)?|currentJobId=)(\d{8,12})")
MANFRED_SLUG_RE = re.compile(
    r"(?:data|datos|bi|business-intelligence|analytics|analyst|analista|ai|ia|ml|machine-learning|"
    r"python|sql|erp|supply|power-bi|qlik)",
    re.I,
)
DEFAULT_RW_TERMS: tuple[str, ...] = ("data", "analyst", "BI", "ERP", "supply chain", "qlik", "IT")
RETRYABLE_STATUSES = frozenset({429, 500, 502, 503, 504})
MIN_TPR_SECONDS = 86_400       # 24 h
MAX_TPR_SECONDS = 2_592_000    # 30 días


def _html_to_md(raw_html: str) -> str:
    if not raw_html:
        return ""
    unescaped = html.unescape(raw_html)
    text = md(unescaped, heading_style="ATX", bullets="-")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _get_with_retry(
    session: requests.Session,
    url: str,
    timeout: int = 12,
    retries: int = 2,
    backoff: float = 0.8,
) -> requests.Response | None:
    """GET reutilizando sesión TLS con reintentos exponenciales ante 429/5xx o fallos de red."""
    for attempt in range(retries + 1):
        try:
            resp = session.get(url, impersonate="chrome", timeout=timeout)
            if resp.status_code not in RETRYABLE_STATUSES or attempt == retries:
                return resp
        except Exception:
            if attempt == retries:
                raise
        time.sleep(backoff * (2 ** attempt))
    return None


def _extract_locality(job_loc: object) -> str:
    if not isinstance(job_loc, dict):
        return ""
    addr = job_loc.get("address")
    if not isinstance(addr, dict):
        return ""
    return str(addr.get("addressLocality") or addr.get("addressRegion") or "").strip()


def _jsonld_location(job_ld: dict, fallback: str, preferred_city: str = "") -> str:
    """'Localidad, Spain' a partir de jobLocation del JobPosting JSON-LD (dict o lista).

    Cuando la oferta publica varias sedes (p. ej. Almería, Madrid, Sevilla), prioriza la localidad
    que encaja con `preferred_city` en lugar de quedarse a ciegas con la primera.
    """
    job_loc = job_ld.get("jobLocation")
    if isinstance(job_loc, list):
        localities = [loc for item in job_loc if (loc := _extract_locality(item))]
        if not localities:
            return fallback
        if preferred_city:
            pref_lower = preferred_city.lower()
            for loc in localities:
                if pref_lower in loc.lower():
                    return f"{loc}, Spain"
        return f"{localities[0]}, Spain"
    locality = _extract_locality(job_loc)
    return f"{locality}, Spain" if locality else fallback


def _jsonld_salary(job_ld: dict) -> tuple[float | None, float | None, str]:
    """Extrae (min_amount, max_amount, currency) de `baseSalary` en JSON-LD si existe."""
    sal = job_ld.get("baseSalary")
    if not isinstance(sal, dict):
        return None, None, ""
    currency = str(sal.get("currency") or "EUR").strip()
    val = sal.get("value")
    if isinstance(val, dict):
        lo, hi = val.get("minValue"), val.get("maxValue")
        single = val.get("value")
        try:
            min_v = float(lo) if lo is not None else (float(single) if single is not None else None)
            max_v = float(hi) if hi is not None else min_v
            return min_v, max_v, currency
        except (TypeError, ValueError):
            return None, None, ""
    if isinstance(val, (int, float)):
        return float(val), float(val), currency
    return None, None, ""


def _find_jobposting_jsonld(soup: BeautifulSoup) -> dict | None:
    """Localiza el primer bloque JobPosting JSON-LD (soporta dict directo, lista o @graph)."""
    for sc in soup.find_all("script", type="application/ld+json"):
        raw = sc.string or sc.get_text()
        if not raw or "JobPosting" not in raw:
            continue
        try:
            data = json.loads(raw, strict=False)
        except json.JSONDecodeError:
            continue
        candidates = data if isinstance(data, list) else [data]
        for item in candidates:
            if not isinstance(item, dict):
                continue
            if item.get("@type") == "JobPosting":
                return item
            graph = item.get("@graph")
            if isinstance(graph, list):
                for node in graph:
                    if isinstance(node, dict) and node.get("@type") == "JobPosting":
                        return node
    return None


def parse_jsonld_job(
    html_text: str,
    detail_url: str,
    site: str,
    default_company: str,
    fallback_location: str,
    preferred_city: str = "",
) -> dict[str, Any] | None:
    """Extrae una fila estructurada desde el HTML de detalle de Randstad o Tecnoempleo."""
    soup = BeautifulSoup(html_text, "html.parser")
    job_ld = _find_jobposting_jsonld(soup)
    if not job_ld:
        return None

    title = html.unescape(str(job_ld.get("title", "")).strip())
    if not title:
        return None

    org = job_ld.get("hiringOrganization")
    if site == "randstad":
        company = default_company
    elif isinstance(org, dict) and org.get("name"):
        company = html.unescape(str(org["name"]).strip())
    else:
        company = default_company

    desc_html = str(job_ld.get("description", ""))
    if isinstance(job_ld.get("responsibilities"), str):
        desc_html += "<br><br><strong>Responsabilidades:</strong><br>" + job_ld["responsibilities"]
    if isinstance(job_ld.get("experienceRequirements"), str):
        desc_html += "<br><br><strong>Requisitos:</strong><br>" + job_ld["experienceRequirements"]

    sal_min, sal_max, currency = _jsonld_salary(job_ld)
    row: dict[str, Any] = {
        "site": site,
        "title": title,
        "company": company,
        "location": _jsonld_location(job_ld, fallback_location, preferred_city=preferred_city),
        "job_url": detail_url,
        "job_url_direct": detail_url,
        "description": _html_to_md(desc_html),
    }
    if sal_min:
        row["min_amount"] = sal_min
        row["max_amount"] = sal_max or sal_min
        row["currency"] = currency or "EUR"
    return row


def parse_manfred_next_data(html_text: str, url: str, wanted_cities: list[str]) -> dict[str, Any] | None:
    """Extrae una oferta activa de Manfred desde su JSON `__NEXT_DATA__`."""
    so = BeautifulSoup(html_text, "html.parser")
    nd_tag = so.find("script", id="__NEXT_DATA__")
    if not nd_tag or not (nd_tag.string or nd_tag.get_text()):
        return None
    payload = json.loads(nd_tag.string or nd_tag.get_text())
    offer = payload.get("props", {}).get("pageProps", {}).get("offer", {})
    if not isinstance(offer, dict):
        return None
    if offer.get("status") != "ACTIVE" and not offer.get("active"):
        return None

    wanted = [c.lower() for c in wanted_cities]
    loc_raw = offer.get("locationsSummary")
    if isinstance(loc_raw, dict):
        loc_summary = str(loc_raw.get("trimmedCitiesStr") or "")
    else:
        loc_summary = str(loc_raw or "")
    is_remote = bool(offer.get("remote"))
    if not is_remote and not any(c in loc_summary.lower() for c in wanted):
        return None

    title = str(offer.get("title") or "").strip()
    company = str(offer.get("company") or "Manfred Client").strip()
    sal_min = offer.get("salaryMin")
    sal_max = offer.get("salaryMax")
    sal_str = f"\n\n**Salario publicado en Manfred:** {sal_min}€ - {sal_max}€" if sal_min else ""

    desc = ""
    jsonld_raw = offer.get("jsonld")
    if isinstance(jsonld_raw, str) and jsonld_raw.strip():
        try:
            jld = json.loads(jsonld_raw, strict=False)
            desc = _html_to_md(str(jld.get("description", "")))
        except Exception:
            pass
    if not desc:
        main_el = so.find("main")
        desc = _html_to_md(str(main_el)) if main_el else ""

    loc_label = (
        f"{loc_summary} (Remoto)" if is_remote and loc_summary
        else ("Remoto, Spain" if is_remote else f"{loc_summary}, Spain")
    )
    row: dict[str, Any] = {
        "site": "manfred",
        "title": title,
        "company": company,
        "location": loc_label,
        "job_url": url,
        "job_url_direct": url,
        "description": (desc + sal_str).strip(),
    }
    if sal_min:
        row["min_amount"] = float(sal_min)
        row["max_amount"] = float(sal_max or sal_min)
        row["currency"] = "EUR"
    return row


def fetch_linkedin_guest_jd(job_url: str, session: requests.Session | None = None) -> str:
    """Recupera la descripción completa de una oferta de LinkedIn usando el endpoint guest público."""
    m = LI_JOB_ID_RE.search(job_url or "")
    if not m:
        return ""
    job_id = m.group(1)
    api_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
    own_session = session is None
    sess = session or requests.Session()
    try:
        r = _get_with_retry(sess, api_url, timeout=12, retries=1)
        if r is None or r.status_code != 200:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        desc_div = soup.find("div", class_=re.compile(r"show-more-less-html__markup"))
        if not desc_div:
            return ""
        return _html_to_md(str(desc_div))
    except Exception:
        return ""
    finally:
        if own_session:
            sess.close()


def scrape_randstad(
    terms: list[str],
    location: str = "barcelona",
    max_per_term: int = 8,
    max_terms: int | None = None,
) -> pd.DataFrame:
    """Busca ofertas en Randstad España (randstad.es) y extrae el JobPosting JSON-LD."""
    rows: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    detail_errors = 0
    loc_slug = re.sub(r"[^a-z0-9]+", "-", location.lower()).strip("-")
    search_terms = terms[:max_terms] if max_terms is not None else list(terms)

    with requests.Session() as session:
        for term in search_terms:
            q_slug = re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-")
            list_url = f"https://www.randstad.es/candidatos/ofertas-empleo/q-{q_slug}/p-{loc_slug}/"
            try:
                r = _get_with_retry(session, list_url, timeout=15)
                if r is None or r.status_code != 200:
                    continue
                soup = BeautifulSoup(r.text, "html.parser")
                offer_links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    if "/candidatos/ofertas-empleo/oferta/" in href:
                        full_url = href if href.startswith("http") else f"https://www.randstad.es{href}"
                        if full_url not in seen_urls:
                            seen_urls.add(full_url)
                            offer_links.append(full_url)

                for detail_url in offer_links[:max_per_term]:
                    try:
                        rd = _get_with_retry(session, detail_url, timeout=12, retries=1)
                        if rd is None or rd.status_code != 200:
                            detail_errors += 1
                            continue
                        row = parse_jsonld_job(
                            rd.text,
                            detail_url=detail_url,
                            site="randstad",
                            default_company="Randstad España",
                            fallback_location=f"{location.title()}, Spain",
                            preferred_city=location,
                        )
                        if row:
                            rows.append(row)
                        time.sleep(0.5)
                    except Exception:
                        detail_errors += 1
            except Exception as exc:
                print(f"[aviso] Randstad '{term}' falló: {exc}", file=sys.stderr)
    err_note = f" ({detail_errors} detalles fallidos)" if detail_errors else ""
    print(f"'randstad' ({location}): {len(rows)} ofertas{err_note}")
    return pd.DataFrame(rows)


def _rw_queries_from_terms(terms: list[str]) -> list[str]:
    """Construye consultas compactas para Robert Walters a partir de los términos configurados."""
    if not terms:
        return [f'"Robert Walters" {t}' for t in DEFAULT_RW_TERMS]
    seen: set[str] = set()
    queries: list[str] = []
    # Deduplica términos redundantes y asegura cobertura de los configurados (incluido qlik/BI/supply chain)
    for raw in terms:
        norm = " ".join(raw.split()).strip()
        key = norm.lower()
        if not key or key in seen:
            continue
        seen.add(key)
        queries.append(f'"Robert Walters" {norm}')
    return queries


def scrape_robert_walters(
    terms: list[str],
    location: str = "Barcelona, Catalonia, Spain",
    hours_old: int | None = None,
) -> pd.DataFrame:
    """Extrae ofertas activas de Robert Walters en `location` mediante LinkedIn Guest Search + JobPosting API."""
    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    tpr_seconds = MAX_TPR_SECONDS
    if hours_old is not None and hours_old > 0:
        tpr_seconds = max(MIN_TPR_SECONDS, min(int(hours_old) * 3600, MAX_TPR_SECONDS))

    queries = _rw_queries_from_terms(terms)
    with requests.Session() as session:
        for q in queries:
            search_url = (
                "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                f"?keywords={quote(q)}"
                f"&location={quote(location)}"
                f"&f_TPR=r{tpr_seconds}"
            )
            try:
                r = _get_with_retry(session, search_url, timeout=12)
                if r is None or r.status_code != 200:
                    continue
                soup = BeautifulSoup(r.text, "html.parser")
                for card in soup.find_all("div", class_="base-card"):
                    comp_el = card.find("h4", class_="base-search-card__subtitle")
                    comp_name = comp_el.get_text(strip=True) if comp_el else ""
                    if "robert walters" not in comp_name.lower():
                        continue

                    title_el = card.find("h3", class_="base-search-card__title")
                    loc_el = card.find("span", class_="job-search-card__location")
                    link_el = card.find("a", class_="base-card__full-link")
                    if not title_el or not link_el:
                        continue

                    href = link_el.get("href", "").split("?")[0]
                    m = LI_JOB_ID_RE.search(href)
                    job_id = m.group(1) if m else href
                    if job_id in seen_ids:
                        continue
                    seen_ids.add(job_id)

                    desc = fetch_linkedin_guest_jd(href, session=session)
                    rows.append({
                        "site": "robertwalters",
                        "title": title_el.get_text(strip=True),
                        "company": "Robert Walters",
                        "location": loc_el.get_text(strip=True) if loc_el else location,
                        "job_url": href,
                        "job_url_direct": href,
                        "description": desc,
                    })
                    time.sleep(0.6)
                time.sleep(1.0)
            except Exception as exc:
                print(f"[aviso] Robert Walters '{q}' falló: {exc}", file=sys.stderr)
    print(f"'robertwalters' ({location}): {len(rows)} ofertas")
    return pd.DataFrame(rows)


def scrape_manfred(cities: list[str], max_offers: int = 25) -> pd.DataFrame:
    """Extrae ofertas activas de Manfred (getmanfred.com) filtrando su sitemap de ofertas recientes.

    Se queda con las ofertas en alguna de `cities` o remotas en España.
    """
    rows: list[dict[str, Any]] = []
    detail_errors = 0
    with requests.Session() as session:
        try:
            r = _get_with_retry(session, "https://www.getmanfred.com/sitemap-offers.xml", timeout=15)
            if r is None or r.status_code != 200:
                return pd.DataFrame()
            all_urls = re.findall(r"<loc>(https://www\.getmanfred\.com/ofertas-empleo/\d+/[^<]+)</loc>", r.text)

            def _offer_id(u: str) -> int:
                m = re.search(r"/ofertas-empleo/(\d+)/", u)
                return int(m.group(1)) if m else 0

            candidate_urls = sorted(
                (u for u in set(all_urls) if MANFRED_SLUG_RE.search(u.split("/")[-1])),
                key=_offer_id,
                reverse=True,
            )[:max_offers]

            for url in candidate_urls:
                try:
                    ro = _get_with_retry(session, url, timeout=12, retries=1)
                    if ro is None or ro.status_code != 200:
                        detail_errors += 1
                        continue
                    row = parse_manfred_next_data(ro.text, url, cities)
                    if row:
                        rows.append(row)
                    time.sleep(0.4)
                except Exception:
                    detail_errors += 1
        except Exception as exc:
            print(f"[aviso] Manfred falló: {exc}", file=sys.stderr)
    err_note = f" ({detail_errors} detalles fallidos)" if detail_errors else ""
    print(f"'manfred': {len(rows)} ofertas{err_note}")
    return pd.DataFrame(rows)


def scrape_tecnoempleo(
    terms: list[str],
    province_code: str = "240",
    location: str = "Barcelona",
    max_per_term: int = 6,
    max_terms: int | None = None,
) -> pd.DataFrame:
    """Extrae ofertas de Tecnoempleo de una provincia (pr=240 Barcelona, pr=263 Madrid) usando su JSON-LD JobPosting."""
    rows: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    detail_errors = 0
    search_terms = terms[:max_terms] if max_terms is not None else list(terms)

    with requests.Session() as session:
        for term in search_terms:
            list_url = f"https://www.tecnoempleo.com/ofertas-trabajo/?te={quote(term)}&pr={province_code}"
            try:
                r = _get_with_retry(session, list_url, timeout=15)
                if r is None or r.status_code != 200:
                    continue
                soup = BeautifulSoup(r.text, "html.parser")
                links = []
                for a in soup.find_all("a", href=True):
                    href = a["href"].split("?")[0]
                    if "/rf-" in href and href.startswith("https://www.tecnoempleo.com/") and href not in seen_urls:
                        seen_urls.add(href)
                        links.append(href)

                for detail_url in links[:max_per_term]:
                    try:
                        rd = _get_with_retry(session, detail_url, timeout=12, retries=1)
                        if rd is None or rd.status_code != 200:
                            detail_errors += 1
                            continue
                        row = parse_jsonld_job(
                            rd.text,
                            detail_url=detail_url,
                            site="tecnoempleo",
                            default_company="Tecnoempleo",
                            fallback_location=f"{location}, Spain",
                            preferred_city=location,
                        )
                        if row:
                            rows.append(row)
                        time.sleep(0.4)
                    except Exception:
                        detail_errors += 1
            except Exception as exc:
                print(f"[aviso] Tecnoempleo '{term}' falló: {exc}", file=sys.stderr)
    err_note = f" ({detail_errors} detalles fallidos)" if detail_errors else ""
    print(f"'tecnoempleo' ({location}): {len(rows)} ofertas{err_note}")
    return pd.DataFrame(rows)
