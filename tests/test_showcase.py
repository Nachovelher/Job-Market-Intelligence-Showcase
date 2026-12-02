"""Suite de tests unitarios para los 11 módulos reales del Showcase."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
if str(SAMPLES) not in sys.path:
    sys.path.insert(0, str(SAMPLES))

from agency_queue import (  # noqa: E402
    AgencyEntry,
    apply_agency_queue,
    is_agency_entry,
    parse_agency_file,
    render_agency_file,
)
from cities import (  # noqa: E402
    DEFAULT_CITIES,
    city_of_jd,
    detect_city,
    detect_external_spanish_city,
    load_cities,
    select_cities,
)
from evaluated_index import load_evaluated_index  # noqa: E402
from freshness import effective_hours_old, is_expired, parse_scraped_date  # noqa: E402
from jd_matcher import (  # noqa: E402
    _cosine_similarity,
    _tfidf_cosine_similarity,
    _tokenize,
    build_idf,
    evaluate_jd,
    extract_min_experience_years,
    has_mandatory_other_language,
)
from jd_store import atomic_write, parse_jd_file, read_text_utf8, write_jd_file  # noqa: E402
from job_keys import (  # noqa: E402
    body_fingerprint,
    canonical_job_key,
    dedupe_job_key,
    normalize_title_for_dedupe,
    normalize_url,
    same_company,
    slugify,
)
from market_pulse import (  # noqa: E402
    analyze_city,
    deduplicate_jds,
    detect_modality,
    extract_salary_range,
    filter_jds_by_days,
    make_bar,
    render_report,
    strip_cv_contact_metadata,
)
from pipeline_md import with_city_tag  # noqa: E402
from pipeline_reconcile import reconcile_evaluated_pending  # noqa: E402
from spanish_portals import _html_to_md, _jsonld_location  # noqa: E402

CITIES = list(DEFAULT_CITIES)


class TestShowcaseNLPAndMatcher(unittest.TestCase):
    def test_extract_min_experience_years(self) -> None:
        self.assertEqual(
            extract_min_experience_years("Buscamos perfil con mínimo de 5 años de experiencia en BI."),
            5,
        )
        self.assertEqual(
            extract_min_experience_years("Requirements: at least 6+ years of experience in SQL and Python."),
            6,
        )
        self.assertEqual(
            extract_min_experience_years("Experiencia mínima: 2 años en consultoría ERP o análisis de datos."),
            2,
        )

    def test_evaluate_jd_rejects_excessive_seniority(self) -> None:
        jd_body = (
            "We are looking for a Data Analyst in Barcelona. "
            "You must have a minimum of 6 years of experience building data warehouses with SQL and Python. "
            "Responsibilities include dashboarding in Power BI and ETL maintenance."
        )
        res = evaluate_jd("Data Analyst", "Acme Corp", jd_body, max_experience_years=4)
        self.assertFalse(res.passed)
        self.assertEqual(res.max_years_found, 6)

    def test_evaluate_jd_rejects_mandatory_third_language_in_title_or_body(self) -> None:
        jd_body = (
            "Buscamos Data Analyst para nuestro hub en Barcelona con SQL, Power BI y ERP SAP. "
            "Requisitos: experiencia de 2 años en análisis de datos e imprescindible alemán C1 fluido "
            "para interlocución diaria con la sede en Múnich."
        )
        res = evaluate_jd("Data Analyst", "Industrial BCN", jd_body, max_experience_years=4)
        self.assertFalse(res.passed)
        self.assertEqual(res.reject_reason, "mandatory_third_language")

        res_title = evaluate_jd("Data Analyst (German Speaking)", "Acme", "Short desc")
        self.assertFalse(res_title.passed)
        self.assertEqual(res_title.reject_reason, "mandatory_third_language")
        self.assertTrue(has_mandatory_other_language("BI Analyst - Fluent French", ""))

    def test_evaluate_jd_high_affinity_and_real_tfidf(self) -> None:
        jd_body = (
            "Buscamos un Supply Chain Data Analyst en Barcelona (híbrido). "
            "Trabajarás con datos del ERP (compras, inventario, producción, OTIF), "
            "consultas SQL diarias, gestión de datos maestros y cuadros de mando en Qlik Sense / Power BI. "
            "Valorable conocimientos de Python y automatización de procesos. Experiencia mínima de 2 años."
        )
        res = evaluate_jd("Supply Chain Data Analyst", "Logística BCN", jd_body, max_experience_years=4)
        self.assertTrue(res.passed)
        self.assertGreaterEqual(res.score, 60.0)

        idf = build_idf(["sql python erp supply chain", "sql power bi", "sql excel"])
        self.assertGreater(idf["erp"], idf["sql"])
        t1 = _tokenize("sql python erp supply chain barcelona datos")
        self.assertAlmostEqual(_cosine_similarity(t1, t1), 1.0, places=5)
        self.assertAlmostEqual(_tfidf_cosine_similarity(t1, t1, idf), 1.0, places=5)


class TestShowcaseEntityResolutionAndCities(unittest.TestCase):
    def test_canonical_keys_url_and_company_matching(self) -> None:
        self.assertEqual(
            canonical_job_key("Mática Partners S.L.", "Data Scientist – Time Series", "Barcelona"),
            canonical_job_key("Matica Partners", "Data Scientist - Time Series", "Barcelona"),
        )
        self.assertNotEqual(
            canonical_job_key("Acme", "Data Analyst", "Barcelona"),
            canonical_job_key("Acme", "Data Analyst", "Madrid"),
        )
        self.assertEqual(
            normalize_title_for_dedupe("Data Analyst (Híbrido) - Barcelona"),
            normalize_title_for_dedupe("Data Analyst"),
        )
        self.assertEqual(
            dedupe_job_key("Acme S.L.", "Data Analyst (Madrid)", "Madrid"),
            dedupe_job_key("Acme", "Data Analyst", "Madrid"),
        )
        self.assertEqual(
            normalize_url("https://www.linkedin.com/jobs/view/123456/?trk=abc&utm_source=x"),
            "linkedin.com/jobs/view/123456",
        )
        self.assertFalse(same_company("Banco Santander", "Banco Sabadell"))
        self.assertTrue(same_company("Logista Retail S.L.", "Logista Retail"))
        self.assertEqual(slugify("Analista de Datos / BI (Híbrido)"), "analista-de-datos-bi-hibrido")

    def test_body_fingerprint_matches_reposted_jd(self) -> None:
        body_a = "Buscamos Data Analyst con SQL, Python y Power BI para proyectos de Supply Chain y ERP. " * 4
        body_b = "  Buscamos   Data Analyst con SQL, Python y Power BI para proyectos de Supply Chain y ERP! " * 4
        self.assertTrue(body_fingerprint(body_a))
        self.assertEqual(body_fingerprint(body_a), body_fingerprint(body_b))

    def test_city_detection_aliases_and_other_spanish_provinces(self) -> None:
        self.assertEqual(detect_city("Alcobendas, Community of Madrid, Spain", CITIES, "Barcelona"), "Madrid")
        self.assertEqual(detect_city("Sant Cugat del Vallès, Catalonia, Spain", CITIES, "Madrid"), "Barcelona")
        self.assertEqual(detect_city("Remoto, Spain", CITIES, "Barcelona"), "Barcelona")
        self.assertEqual(detect_external_spanish_city("Zaragoza, España", CITIES), "Zaragoza")
        self.assertIsNone(detect_external_spanish_city("Sant Cugat, Barcelona", CITIES))

        selected = select_cities(CITIES, ["madrid"])
        self.assertEqual([c.name for c in selected], ["Madrid"])

    def test_load_cities_and_city_of_jd(self) -> None:
        cfg = {
            "locations": [
                {
                    "city": "Madrid",
                    "aliases": ["Madrid", "Pozuelo de Alarcón"],
                    "linkedin_location": "Madrid, Spain",
                    "tecnoempleo_province": "263",
                },
            ]
        }
        cities = load_cities(cfg)
        self.assertEqual([c.name for c in cities], ["Madrid"])
        self.assertEqual(cities[0].tecnoempleo_province, "263")
        self.assertEqual([c.name for c in load_cities({"location": "Barcelona"})], ["Barcelona"])
        self.assertEqual([c.name for c in load_cities({})], ["Barcelona", "Madrid"])
        self.assertEqual(city_of_jd({"city": "Madrid", "location": "Remoto, Spain"}, CITIES), "Madrid")
        self.assertEqual(city_of_jd({"location": "Pozuelo de Alarcón, Spain"}, cities), "Madrid")


class TestShowcaseStoreFreshnessAndOps(unittest.TestCase):
    def test_jd_store_atomic_write_and_utf8_bom_tolerance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "jds").mkdir()
            p = write_jd_file(
                root,
                ref="jds/acme-data-analyst.md",
                title="Data Analyst",
                company="Acme S.L.",
                remote_url="https://example.com/job/1",
                location="Barcelona, Spain",
                source="tecnoempleo",
                description="Requisitos: SQL, Python, Power BI. Salario 35.000€ - 42.000€.",
                city="Barcelona",
                salary_min=35000,
                salary_max=42000,
                currency="EUR",
            )
            parsed = parse_jd_file(p)
            self.assertEqual(parsed["title"], "Data Analyst")
            self.assertEqual(parsed["company"], "Acme S.L.")
            self.assertEqual(parsed["city"], "Barcelona")
            self.assertEqual(parsed["salary_min"], "35000")
            self.assertEqual(parsed["salary_max"], "42000")

            bom_file = root / "bom.md"
            bom_file.write_bytes(b"\xef\xbb\xbf---\ntitle: Test BOM\n---\nCuerpo")
            self.assertTrue(read_text_utf8(bom_file).startswith("---"))
            atomic_write(root / "out.txt", "contenido seguro")
            self.assertEqual(read_text_utf8(root / "out.txt"), "contenido seguro")

    def test_freshness_window_and_expiration(self) -> None:
        self.assertEqual(parse_scraped_date("2026-11-14"), date(2026, 11, 14))
        self.assertEqual(effective_hours_old(72, 336, date(2026, 11, 10), today=date(2026, 11, 15)), 144)
        self.assertEqual(effective_hours_old(72, 336, date(2026, 10, 1), today=date(2026, 11, 15)), 336)
        self.assertTrue(is_expired("2026-10-01", max_age_days=30, today=date(2026, 11, 15)))
        self.assertFalse(is_expired("2026-11-01", max_age_days=30, today=date(2026, 11, 15)))

    def test_agency_queue_roundtrip_and_apply(self) -> None:
        self.assertTrue(is_agency_entry("Randstad España", "Data Analyst", ["randstad", "michael page"]))
        self.assertTrue(is_agency_entry("Confidencial", "Data Analyst - Cliente Final", ["randstad"]))
        self.assertFalse(is_agency_entry("Acme Industrial", "Data Analyst", ["randstad"]))

        entries = [
            AgencyEntry(
                state="x",
                target="local:jds/da.md",
                company="Randstad",
                title="Data Analyst",
                location="Barcelona",
                fit="82%",
                via="Randstad",
            ),
            AgencyEntry(
                state="-",
                target="local:jds/bi.md",
                company="Michael Page",
                title="BI Developer",
                location="Madrid",
                fit="70%",
                via="Michael Page",
            ),
        ]
        rendered = render_agency_file(entries)
        parsed = parse_agency_file(rendered)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0].state, "x")
        self.assertEqual(parsed[1].state, "-")

        pipeline_text = "# Pipeline\n\n## Pending\n\n## Processed\n"
        new_pipeline, new_agency = apply_agency_queue(pipeline_text, rendered, ["randstad", "michael page"])
        self.assertIn("local:jds/da.md", new_pipeline)
        self.assertIn("via-confirmada: Randstad", new_pipeline)
        self.assertIn("[-]", new_agency)

    def test_evaluated_index_and_pipeline_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "reports").mkdir()
            (root / "data").mkdir()
            (root / "jds").mkdir()

            (root / "reports" / "010-acme-data-analyst.md").write_text(
                "# Evaluation: Acme — Data Analyst\nURL: https://ex.com/eval-1\nScore: 4.2/5\n",
                encoding="utf-8",
            )
            (root / "data" / "applications.md").write_text(
                "| # | Date | Company | Role | Score | Status | PDF | Report |\n"
                "|---|------|---------|------|-------|--------|-----|--------|\n"
                "| 010 | 2026-11-14 | Acme | Data Analyst | 4.2/5 | Evaluated | ✅ | [010](reports/010-acme-data-analyst.md) |\n",
                encoding="utf-8",
            )
            (root / "data" / "pipeline.md").write_text(
                "# Pipeline\n\n## Pending\n"
                "- [ ] https://ex.com/eval-1 | Acme | Data Analyst | 85% fit · ciudad: Barcelona\n\n"
                "## Processed\n",
                encoding="utf-8",
            )
            idx = load_evaluated_index(root, CITIES)
            self.assertIsNotNone(idx.find(urls=["https://ex.com/eval-1"], company="Acme", title="Data Analyst", city="Barcelona"))
            moved = reconcile_evaluated_pending(root, CITIES, idx)
            self.assertEqual(moved, 1)
            self.assertIn("ciudad: Barcelona", with_city_tag("nota previa", "Barcelona"))

    def test_market_pulse_salary_dedupe_modality_and_html_normalization(self) -> None:
        self.assertEqual(detect_modality("Modalidad híbrido en Barcelona"), "Híbrido")
        self.assertEqual(detect_modality("100% remoto en España"), "100% Remoto")
        self.assertEqual(
            extract_salary_range({"body": "Banda salarial: 38.000€ - 46.000€ brutos anuales"}),
            (38000, 46000),
        )
        self.assertNotIn("github.com", strip_cv_contact_metadata("**GitHub**: https://github.com/demo\nSQL Python"))
        self.assertEqual(len(make_bar(50.0, width=10)), 10)
        self.assertIn("## Requisitos", _html_to_md("<h2>Requisitos</h2>"))
        self.assertEqual(
            _jsonld_location({"jobLocation": [{"address": {"addressLocality": "Alcobendas"}}]}, "Madrid, Spain"),
            "Alcobendas, Spain",
        )

        jds = [
            {
                "title": "Data Analyst",
                "company": "Acme S.L.",
                "body": "SQL, Python y Power BI en modalidad híbrido. Salario 40k - 48k.",
                "source": "linkedin",
                "url": "https://ex.com/a",
                "city": "Barcelona",
                "scraped": "2026-11-14",
                "file": "jds/a.md",
            },
            {
                "title": "Data Analyst (Barcelona)",
                "company": "Acme",
                "body": "Short duplicate.",
                "source": "indeed",
                "url": "https://ex.com/a2",
                "city": "Barcelona",
                "scraped": "2026-11-14",
                "file": "jds/a2.md",
            },
            {
                "title": "Analytics Engineer",
                "company": "Beta",
                "body": "SQL, dbt, Snowflake y AWS.",
                "source": "tecnoempleo",
                "url": "https://ex.com/b",
                "city": "Madrid",
                "scraped": "2026-11-14",
                "file": "jds/b.md",
            },
        ]
        deduped = deduplicate_jds(jds)
        self.assertEqual(len(deduped), 2)
        recent = filter_jds_by_days(deduped, days=30, today=date(2026, 11, 20))
        self.assertEqual(len(recent), 2)

        bcn = analyze_city([deduped[0]], cv_text="")
        mad = analyze_city([deduped[1]], cv_text="")
        self.assertEqual(bcn["total_jds_analyzed"], 1)
        self.assertEqual(mad["total_jds_analyzed"], 1)
        report = render_report({"Barcelona": bcn, "Madrid": mad}, generated="2026-11-14")
        self.assertIn("Barcelona", report)
        self.assertIn("Madrid", report)


if __name__ == "__main__":
    unittest.main()
