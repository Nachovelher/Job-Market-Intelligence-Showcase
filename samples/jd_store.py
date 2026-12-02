"""Almacén local de JDs (`career-ops/jds/*.md`) y utilidades de E/S seguras (UTF-8 sin BOM, escritura atómica).

Centraliza la lectura/escritura del frontmatter para evitar que módulos de ingesta, frescura,
índice de evaluadas y notificaciones dependan de `market_pulse.py`.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path

from job_keys import clean, slugify


def read_text_utf8(path: Path) -> str:
    """Lee un fichero de texto tolerando UTF-8 con BOM (habitual en herramientas de Windows)."""
    return path.read_text(encoding="utf-8-sig", errors="replace")


def atomic_write(path: Path, text: str) -> None:
    """Escribe el fichero entero o no lo toca: primero a un temporal y luego lo sustituye."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp_path.write_text(text, encoding="utf-8")
        os.replace(tmp_path, path)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise


def parse_jd_file(path: Path) -> dict:
    """Parsea el frontmatter YAML plano y el cuerpo Markdown de una JD local."""
    raw = read_text_utf8(path)
    meta: dict[str, str] = {
        "title": path.stem,
        "company": "?",
        "url": "",
        "location": "",
        "source": "local",
        "scraped": "",
    }
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) >= 3:
            fm = parts[1]
            body = parts[2].strip()
            for line in fm.splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip('"').strip("'")
    meta["body"] = body
    meta["file"] = f"jds/{path.name}"
    return meta


def load_all_jds(jds_dir: Path) -> list[dict]:
    """Devuelve todas las JDs en `jds_dir` ordenadas por nombre de fichero."""
    if not jds_dir.is_dir():
        return []
    return [parse_jd_file(p) for p in sorted(jds_dir.glob("*.md"))]


def jd_meta_for_target(target: str, career_ops_dir: Path) -> dict:
    """Frontmatter de la JD local de una entrada del pipeline.

    Devuelve {} si es una URL, si el fichero no existe o si la ruta sale de `jds/`: pipeline.md lo editan
    el evaluador y el usuario, y un `local:../..` no debe leer ficheros ajenos.
    """
    if not target.startswith("local:"):
        return {}
    jds_dir = (career_ops_dir / "jds").resolve()
    path = (career_ops_dir / target.replace("local:", "", 1)).resolve()
    if not path.is_relative_to(jds_dir) or not path.is_file():
        return {}
    return parse_jd_file(path)


def jd_ref_from_fields(company: str, title: str, url: str) -> str:
    digest = hashlib.sha1(clean(url).encode()).hexdigest()[:10]
    return f"jds/{slugify(f'{clean(company)}-{clean(title)}')}-{digest}.md"


def _format_salary_value(val: object) -> str:
    if val is None or isinstance(val, bool):
        return ""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return ""
    if num <= 0 or num != num:  # NaN guard
        return ""
    return str(int(round(num)))


def write_jd_file(
    career_ops_dir: Path,
    ref: str,
    title: str,
    company: str,
    remote_url: str,
    location: str,
    source: str,
    description: str,
    city: str = "",
    salary_min: object = None,
    salary_max: object = None,
    currency: str = "",
) -> Path:
    path = career_ops_dir / ref
    if path.exists():
        return path
    city_line = f"city: {json.dumps(clean(city), ensure_ascii=False)}\n" if clean(city) else ""
    sal_min_str = _format_salary_value(salary_min)
    sal_max_str = _format_salary_value(salary_max)
    salary_lines = ""
    if sal_min_str:
        salary_lines += f'salary_min: "{sal_min_str}"\n'
    if sal_max_str:
        salary_lines += f'salary_max: "{sal_max_str}"\n'
    if (sal_min_str or sal_max_str) and clean(currency):
        salary_lines += f"currency: {json.dumps(clean(currency), ensure_ascii=False)}\n"

    content = (
        "---\n"
        f"title: {json.dumps(clean(title), ensure_ascii=False)}\n"
        f"company: {json.dumps(clean(company), ensure_ascii=False)}\n"
        f"url: {json.dumps(clean(remote_url))}\n"
        f"location: {json.dumps(clean(location), ensure_ascii=False)}\n"
        f"{city_line}"
        f"{salary_lines}"
        f'scraped: "{date.today().isoformat()}"\n'
        f"source: {clean(source)}\n"
        "---\n\n"
        f"# {clean(title)} — {clean(company)}\n\n"
        f"{description.strip()}\n"
    )
    atomic_write(path, content)
    return path
