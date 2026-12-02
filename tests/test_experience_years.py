"""Tests de la extracción de años de experiencia exigidos, con frases reales de JDs
que el pre-filtro dejó pasar (informes #010, #027, #030, #032, #039 y #040).
"""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
if str(SAMPLES) not in sys.path:
    sys.path.insert(0, str(SAMPLES))

from jd_matcher import evaluate_jd, extract_min_experience_years  # noqa: E402


class TestExperienceYearsRealPhrases(unittest.TestCase):
    def test_detects_requirements_missed_in_production(self) -> None:
        cases = [
            ("* Unos 5 años de experiencia en datos (ingeniería de datos, BI o analítica).", 5),
            ("5+ years of professional experience in Data Science or a closely related field.", 5),
            ("* Experience: 5+ years of hands-on experience in Data Science or Machine Learning.", 5),
            ("Requisitos clave - Mínimo de 5 - 6 años de experiencia desarrollando dashboards en Power BI.", 5),
            ("* +3 years of professional experience in Data Analytics, ideally with Tableau.", 3),
            ("* **Professional experience**: Min 3 years of experience as a Data Engineer.", 3),
        ]
        for phrase, expected in cases:
            with self.subTest(phrase=phrase):
                self.assertEqual(extract_min_experience_years(phrase), expected)

    def test_range_uses_lower_bound(self) -> None:
        self.assertEqual(extract_min_experience_years("Entre 3 - 4 años de experiencia en PL/SQL."), 3)
        self.assertEqual(extract_min_experience_years("De 2 a 4 años de experiencia en análisis de datos."), 2)
        self.assertEqual(extract_min_experience_years("2-3 years of relevant experience with SQL."), 2)
        self.assertEqual(
            extract_min_experience_years("Profiles with between 2 and 4 years of experience in analytics."), 2
        )

    def test_takes_highest_requirement_when_several(self) -> None:
        text = (
            "Requisitos clave - Mínimo de 5 - 6 años de experiencia desarrollando dashboards en Power BI. "
            "- Entre 3 - 4 años de experiencia en PL/SQL."
        )
        self.assertEqual(extract_min_experience_years(text), 5)

    def test_ignores_company_age_and_unrelated_durations(self) -> None:
        self.assertEqual(
            extract_min_experience_years("Somos una empresa con más de 12 años de experiencia en el sector logístico."),
            0,
        )
        self.assertEqual(
            extract_min_experience_years("We are a company with over 10 years of experience building data products."),
            0,
        )
        self.assertEqual(extract_min_experience_years("Contrato de 2 años prorrogable; proyecto estable."), 0)

    def test_company_blurb_does_not_hide_requirement_in_next_sentence(self) -> None:
        text = "Join a fast-growing company. We need someone with 5+ years of experience in analytics."
        self.assertEqual(extract_min_experience_years(text), 5)

    def test_company_noun_nearby_does_not_hide_a_candidate_requirement(self) -> None:
        cases = [
            ("Nuestra empresa busca un perfil con mínimo 5 años de experiencia en BI.", 5),
            ("Group Finance team requires 6+ years of experience in reporting.", 6),
            ("Buscamos para empresa cliente un perfil con 5 años de experiencia en análisis.", 5),
            ("A leading consultancy is looking for a candidate with at least 5 years of experience.", 5),
        ]
        for phrase, expected in cases:
            with self.subTest(phrase=phrase):
                self.assertEqual(extract_min_experience_years(phrase), expected)

    def test_company_age_with_adjectives_is_ignored(self) -> None:
        text = "Empresa líder del sector con más de 10 años de experiencia en logística."
        self.assertEqual(extract_min_experience_years(text), 0)

    def test_long_whitespace_runs_do_not_blow_up(self) -> None:
        text = "5 " + " " * 20000 + "x.\n" + "\n" * 5000 + "Mínimo 3 años de experiencia."
        started = time.perf_counter()
        result = extract_min_experience_years(text)
        self.assertEqual(result, 3)
        self.assertLess(time.perf_counter() - started, 1.0)

    def test_evaluate_jd_rejects_real_five_plus_years_phrase(self) -> None:
        body = (
            "We are hiring a Machine Learning Engineer for our Barcelona hub. Experience: 5+ years of hands-on "
            "experience in Data Science or Machine Learning Engineering, with Python and SQL in production."
        )
        res = evaluate_jd("Machine Learning Engineer", "Acme", body, max_experience_years=4, min_affinity_score=10.0)
        self.assertFalse(res.passed)
        self.assertEqual(res.max_years_found, 5)


if __name__ == "__main__":
    unittest.main()
