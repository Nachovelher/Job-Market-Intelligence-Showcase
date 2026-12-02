"""Reconciliación y manipulación de `data/pipeline.md` frente a informes, tracker y subagentes."""
from __future__ import annotations

import re
from pathlib import Path

from cities import DEFAULT_CITIES, City, city_of_jd, detect_city
from evaluated_index import EvaluatedIndex, Evaluation, load_evaluated_index
from jd_store import atomic_write, jd_meta_for_target, read_text_utf8
from job_keys import clean
from pipeline_md import FIT_SCORE_RE, PENDING_RE, PROCESSED_RE, target_of


def reconcile_orphan_evaluations(career_ops_dir: Path) -> int:
    """Sincroniza data/pipeline.md con evaluaciones terminadas por subagentes en batch/tracker-additions/*.tsv
    cuando una tanda en paralelo se interrumpe (p. ej. límite de cuota) antes del cierre del coordinador.
    """
    add_dir = career_ops_dir / "batch" / "tracker-additions"
    pipeline_path = career_ops_dir / "data" / "pipeline.md"
    if not add_dir.is_dir() or not pipeline_path.is_file():
        return 0

    tsv_files = sorted(add_dir.glob("*.tsv"))
    if not tsv_files:
        return 0

    resolved: list[tuple[str, str, str, str, str, str]] = []  # (num3, jd_ref, company, role, score, pdf)
    for tsv_path in tsv_files:
        lines = [ln for ln in read_text_utf8(tsv_path).splitlines() if ln.strip()]
        if not lines:
            continue
        first_cols = [c.strip() for c in lines[0].split("\t")]
        if len(lines) >= 2 and first_cols[0].lower() in {"num", "#"}:
            headers = [h.lower() for h in first_cols]
            vals = [c.strip() for c in lines[1].split("\t")]
            row = dict(zip(headers, vals, strict=False))
            num = row.get("num") or row.get("#") or ""
            comp = row.get("company", "")
            role = row.get("role", "")
            score = row.get("score", "")
            pdf = row.get("pdf", "❌")
            report_col = row.get("report", "")
        elif len(first_cols) >= 8:
            num, _, comp, role, _, score, pdf, report_col = first_cols[:8]
        else:
            continue

        if not num.isdigit():
            continue
        m_link = re.search(r"\]\(([^)]+)\)", report_col)
        report_rel = (m_link.group(1) if m_link else report_col).strip()
        report_rel = re.sub(r"^(?:\.\./)+", "", report_rel)
        report_path = career_ops_dir / report_rel
        if not report_path.is_file():
            continue

        m_jd = re.search(r"\b(jds/[^\s`|)]+\.md)", read_text_utf8(report_path))
        if not m_jd:
            continue
        resolved.append((num.zfill(3), m_jd.group(1), clean(comp), clean(role), clean(score), clean(pdf) or "❌"))

    if not resolved:
        return 0

    text = read_text_utf8(pipeline_path)
    m_pend = PENDING_RE.search(text)
    m_proc = PROCESSED_RE.search(text)
    if not m_pend or not m_proc or m_proc.start() < m_pend.end():
        return 0

    pend_start, pend_end = m_pend.end(), m_proc.start()
    proc_body_start = m_proc.end()
    pending_lines = text[pend_start:pend_end].splitlines()
    processed_text = text[proc_body_start:]

    by_ref = {jd_ref: (num3, jd_ref, comp, role, score, pdf) for num3, jd_ref, comp, role, score, pdf in resolved}
    kept_pending: list[str] = []
    new_processed: list[str] = []
    moved = 0

    for ln in pending_lines:
        stripped = ln.strip()
        matched_ref = next((ref for ref in by_ref if f"local:{ref}" in stripped), None)
        if stripped.startswith("- [") and matched_ref:
            num3, jd_ref, comp, role, score, pdf = by_ref[matched_ref]
            if f"#{num3} |" not in processed_text:
                new_processed.append(f"- [x] #{num3} | local:{jd_ref} | {comp} | {role} | {score} | PDF {pdf}")
            moved += 1
        else:
            kept_pending.append(ln)

    # Añadir en Processed también si ya no estaba en Pending pero tampoco en Processed
    kept_pending_text = "\n".join(kept_pending)
    for num3, jd_ref, comp, role, score, pdf in resolved:
        proc_line = f"- [x] #{num3} | local:{jd_ref} | {comp} | {role} | {score} | PDF {pdf}"
        if f"#{num3} |" not in processed_text and proc_line not in new_processed and f"local:{jd_ref}" not in kept_pending_text:
            new_processed.append(proc_line)
            moved += 1

    if moved:
        proc_prefix = "\n\n" + "\n".join(new_processed) if new_processed else ""
        updated = (
            text[:pend_start] + "\n".join(kept_pending) + "\n"
            + text[pend_end:proc_body_start] + proc_prefix + processed_text
        )
        atomic_write(pipeline_path, updated)
        print(f"[reconciliación] {moved} ofertas evaluadas movidas de Pending a Processed en pipeline.md")
    return moved


def evaluation_of_pending_line(
    line: str, evaluated: EvaluatedIndex, cities: list[City], career_ops_dir: Path
) -> tuple[Evaluation, str] | None:
    """(evaluación, target) si la línea de Pending corresponde a una oferta ya evaluada."""
    parts = [p.strip() for p in line.split("|")]
    if not line.strip().startswith("- [") or len(parts) < 4:
        return None
    target = target_of(parts[0])
    meta = jd_meta_for_target(target, career_ops_dir)
    city = city_of_jd(meta, cities) if meta else detect_city(parts[3], cities, cities[0].name)
    found = evaluated.find(
        jd_ref=target.replace("local:", "", 1) if target.startswith("local:") else "",
        urls=[target, meta.get("url", "")],
        company=parts[1],
        title=parts[2],
        city=city,
    )
    return (found, target) if found else None


def reconcile_evaluated_pending(
    career_ops_dir: Path,
    cities: list[City] | None = None,
    evaluated: EvaluatedIndex | None = None,
) -> int:
    """Mueve de Pending a Processed las entradas que ya tienen informe o fila en el tracker.

    La sección Processed la mantiene el agente evaluador y puede quedar incompleta; sin este paso
    la oferta seguía en la cola y se evaluaba dos veces.
    """
    pipeline_path = career_ops_dir / "data" / "pipeline.md"
    if not pipeline_path.is_file():
        return 0
    cities = cities or list(DEFAULT_CITIES)
    if evaluated is None:
        evaluated = load_evaluated_index(career_ops_dir, cities)

    text = read_text_utf8(pipeline_path)
    m_pend = PENDING_RE.search(text)
    m_proc = PROCESSED_RE.search(text)
    # Se asume Pending antes que Processed (así lo deja el esqueleto); con otro orden no se toca nada
    if not m_pend or not m_proc or m_proc.start() < m_pend.end():
        return 0

    processed_text = text[m_proc.end():]
    kept_pending: list[str] = []
    new_processed: list[str] = []
    moved_nums: list[str] = []
    for line in text[m_pend.end():m_proc.start()].splitlines():
        hit = evaluation_of_pending_line(line, evaluated, cities, career_ops_dir)
        if hit is None:
            kept_pending.append(line)
            continue
        ev, target = hit
        moved_nums.append(ev.num)
        marker = f"#{ev.num} |"
        if marker not in processed_text and not any(marker in ln for ln in new_processed):
            pdf_mark = "✅" if ev.has_pdf else "❌"
            new_processed.append(
                f"- [x] #{ev.num} | {target} | {clean(ev.company)} | {clean(ev.role)} | {ev.score or '?/5'} | PDF {pdf_mark}"
            )

    if not moved_nums:
        return 0
    appended = "\n" + "\n".join(new_processed) if new_processed else ""
    updated = (
        text[:m_pend.end()] + "\n".join(kept_pending) + "\n"
        + text[m_proc.start():m_proc.end()] + processed_text.rstrip("\n") + appended + "\n"
    )
    atomic_write(pipeline_path, updated)
    print(
        f"[reconciliación] {len(moved_nums)} pendientes ya evaluadas movidas a Processed en pipeline.md "
        f"(informes {', '.join(f'#{n}' for n in moved_nums)})"
    )
    return len(moved_nums)


def find_untracked_reports(career_ops_dir: Path) -> list[str]:
    """Números de informes en `reports/` que no tienen fila en `data/applications.md`."""
    reports_dir = career_ops_dir / "reports"
    tracker_path = career_ops_dir / "data" / "applications.md"
    if not reports_dir.is_dir():
        return []
    report_nums = {
        m.group(1).zfill(3)
        for p in reports_dir.glob("*.md")
        if (m := re.match(r"^(\d+)-.+\.md$", p.name))
    }
    tracked_nums: set[str] = set()
    if tracker_path.is_file():
        for line in read_text_utf8(tracker_path).splitlines():
            if not line.strip().startswith("|"):
                continue
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cols) >= 9 and cols[0].isdigit():
                tracked_nums.add(cols[0].zfill(3))
    return sorted(report_nums - tracked_nums)


def insert_and_sort_pending(
    text: str, new_entries: list[tuple[float, str]], pipeline_label: str = "pipeline.md"
) -> str:
    m_pend = PENDING_RE.search(text)
    m_proc = PROCESSED_RE.search(text)
    if m_pend is None:
        raise SystemExit(f"{pipeline_label} no tiene sección '## Pending'")

    pend_start = m_pend.end()
    pend_end = m_proc.start() if m_proc else len(text)
    existing_lines = [
        ln.strip() for ln in text[pend_start:pend_end].splitlines() if ln.strip().startswith("- [")
    ]

    combined: list[tuple[float, str]] = list(new_entries)
    for ln in existing_lines:
        m_fit = FIT_SCORE_RE.search(ln)
        sc = float(m_fit.group(1)) if m_fit else 20.0
        if "local:jds/" in ln:
            sc += 5.0
        combined.append((sc, ln))

    combined.sort(key=lambda x: x[0], reverse=True)
    body = "\n" + "\n".join(line for _, line in combined) + "\n\n"
    return text[:pend_start] + body + (text[pend_end:] if m_proc else "")
