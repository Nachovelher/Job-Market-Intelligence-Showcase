"""Tests de los patrones de afinidad: no deben dispararse con jerga genérica («en producción»,
«stock options», «make an impact») y la familia del rol ajusta la nota según lo que puntúa el evaluador.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
if str(SAMPLES) not in sys.path:
    sys.path.insert(0, str(SAMPLES))

from jd_matcher import evaluate_jd, title_family  # noqa: E402
from market_pulse import analyze_city  # noqa: E402

AUTOMATION = "Automatización (Power Automate / n8n)"
SUPPLY_CHAIN_MP = "Supply Chain / Logística / Compras"


def matched(title: str, body: str) -> list[str]:
    return evaluate_jd(title, "Acme", body, min_affinity_score=0.0).matched_skills


def market_counts(bodies: list[str]) -> dict[str, int]:
    jds = [
        {"title": "Data Analyst", "company": f"C{i}", "body": body, "source": "x", "url": "", "file": f"jds/{i}.md"}
        for i, body in enumerate(bodies)
    ]
    return {s["skill"]: s["count"] for s in analyze_city(jds, cv_text="")["skills_ranking"]}


class TestDomainPatternsIgnoreGenericJargon(unittest.TestCase):
    def test_supply_chain_not_triggered_by_software_or_startup_jargon(self) -> None:
        body = (
            "Desplegarás modelos en producción y mantendrás pipelines en entornos de producción. "
            "Ofrecemos stock options y colaborarás con business operations y el equipo de operaciones."
        )
        self.assertNotIn("Supply Chain", matched("AI Engineer", body))

    def test_supply_chain_still_detects_real_domain_terms(self) -> None:
        phrases = [
            "Planificación de la producción y gestión de stock en planta.",
            "Soporte a compras y aprovisionamiento de materias primas.",
            "Supply chain analytics for our logistics network.",
            "Control de inventario y almacén con el ERP.",
            "Reporting para el área de manufacturing.",
        ]
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn("Supply Chain", matched("Analista", phrase))

    def test_erp_needs_product_context_for_dynamics(self) -> None:
        self.assertNotIn("ERP", matched("Data Analyst", "You understand market dynamics and team dynamics."))
        for phrase in (
            "Experiencia con Microsoft Dynamics 365 Finance.",
            "Migración de Dynamics NAV a Business Central.",
            "Usuario avanzado de SAP o de otro ERP.",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn("ERP", matched("Data Analyst", phrase))


class TestMarketPulsePatterns(unittest.TestCase):
    def test_english_verb_make_is_not_an_automation_tool(self) -> None:
        counts = market_counts([
            "You will make decisions, make an impact and make things happen.",
            "Flujos con n8n, Make.com y Power Automate.",
        ])
        self.assertEqual(counts[AUTOMATION], 1)

    def test_market_pulse_shares_the_strict_domain_patterns(self) -> None:
        counts = market_counts([
            "Modelos en producción, stock options y market dynamics.",
            "Analítica de supply chain y compras sobre SAP.",
        ])
        self.assertEqual(counts[SUPPLY_CHAIN_MP], 1)
        self.assertEqual(counts["ERP (SAP / Ekon / Navision)"], 1)


class TestTitleFamilyAdjustment(unittest.TestCase):
    BODY = "SQL, Python, Power BI y dashboards para el equipo de negocio. " * 4

    def test_title_family_classification(self) -> None:
        cases = {
            "Machine Learning Engineer": "Data Scientist / ML",
            "Data Scientist – Time Series Forecasting": "Data Scientist / ML",
            "AI Engineer / Full Stack Developer": "AI Engineer",
            "Especialista en IA": "AI Engineer",
            "Desarrollador/a de Inteligencia Artificial": "AI Engineer",
            "Data Engineer (Snowflake)": "Data Engineer",
            "Spark Scala SQL Developer": "Data Engineer",
            "Data Analytics Engineer (They/She/He)": "",
            "Business Data Analyst - Global Distribution": "",
            "Power BI Developer": "",
            "Analista de Supply Chain": "",
        }
        for title, expected in cases.items():
            with self.subTest(title=title):
                self.assertEqual(title_family(title), expected)

    def test_same_jd_ranks_analyst_above_engineer_above_scientist(self) -> None:
        def score(title: str) -> float:
            return evaluate_jd(title, "Acme", self.BODY, min_affinity_score=0.0).score

        analyst, engineer, ai, scientist = (
            score("Data Analyst"), score("Data Engineer"), score("AI Engineer"), score("Data Scientist"),
        )
        self.assertGreater(analyst, engineer)
        # Misma penalización; solo cambia la similitud léxica del propio título
        self.assertAlmostEqual(engineer, ai, delta=3.0)
        self.assertGreater(engineer, scientist)
        self.assertGreaterEqual(analyst - scientist, 25.0)

    def test_score_never_goes_below_zero(self) -> None:
        res = evaluate_jd("Machine Learning Engineer", "Acme", "Deep learning y PyTorch.", min_affinity_score=0.0)
        self.assertGreaterEqual(res.score, 0.0)


if __name__ == "__main__":
    unittest.main()
