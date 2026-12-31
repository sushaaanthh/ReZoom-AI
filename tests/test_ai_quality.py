"""Regression tests for AI resume quality and date-based experience estimates."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from services.matcher import _estimate_experience_years, _experience_score  # noqa: E402
from services.optimizer import ai_writing_assist, generate_optimization_suggestions  # noqa: E402
from services.ai_client import AIServiceError  # noqa: E402


class ExperienceEstimateTests(unittest.TestCase):
    def test_uses_explicit_resume_dates_instead_of_role_count(self):
        experience = [
            {"start": "Jan 2021", "end": "Dec 2021"},
            {"start": "Jan 2022", "end": "Dec 2022"},
        ]
        self.assertEqual(_estimate_experience_years(experience), 2.0)

    def test_merges_overlapping_roles_to_avoid_double_counting(self):
        experience = [
            {"start": "Jan 2022", "end": "Dec 2023"},
            {"start": "Jun 2023", "end": "Jun 2024"},
        ]
        self.assertEqual(_estimate_experience_years(experience), 2.5)

    def test_missing_or_unrecognized_dates_are_unknown(self):
        experience = [{"role": "Software Engineer"}, {"start": "unknown", "end": "present"}]
        self.assertIsNone(_estimate_experience_years(experience))
        points, warning = _experience_score(None, 3)
        self.assertEqual(points, 10.0)
        self.assertIn("could not be estimated", warning.lower())

    def test_open_ended_current_role_is_supported(self):
        years = _estimate_experience_years([{"start": "Jan 2020", "end": "Present"}])
        self.assertIsNotNone(years)
        self.assertGreaterEqual(years, 6.0)


class OptimizerGroundingTests(unittest.TestCase):
    def test_only_exact_source_bullets_are_returned_as_actionable(self):
        resume = {
            "summary": "Built web applications.",
            "experience": [
                {
                    "company": "Example Studio",
                    "role": "Developer",
                    "description": "Built a responsive dashboard for internal users.",
                }
            ],
            "projects": [],
            "tech_skills": [],
        }
        model_result = {
            "summary_suggestion": {
                "original": "invented original text",
                "suggested": "Developed responsive web applications.",
                "reason": "Clearer wording.",
            },
            "bullet_suggestions": [
                {
                    "experience_index": 0,
                    "company": "Wrong Company",
                    "original": "Managed a team of 12 engineers.",
                    "suggested": "Led a 12-person engineering team.",
                },
                {
                    "experience_index": 0,
                    "company": "Wrong Company",
                    "original": "Built a responsive dashboard",
                    "suggested": "Developed a responsive dashboard",
                    "reason": "Stronger verb.",
                },
                {
                    "experience_index": 8,
                    "original": "Built a responsive dashboard",
                    "suggested": "Created a dashboard",
                },
            ],
        }
        with patch("services.optimizer.chat_json", return_value=model_result):
            result = generate_optimization_suggestions(resume, "")

        self.assertEqual(result["summary_suggestion"]["original"], resume["summary"])
        self.assertEqual(len(result["bullet_suggestions"]), 1)
        suggestion = result["bullet_suggestions"][0]
        self.assertEqual(suggestion["company"], "Example Studio")
        self.assertEqual(suggestion["original"], "Built a responsive dashboard")


class ShortenAssistTests(unittest.TestCase):
    def test_shorten_uses_a_concise_nonempty_suggestion(self):
        model_result = {
            "suggested_text": "Builds accessible web products using Python and React.",
            "alternatives": [],
            "notes": "Removed repeated wording.",
        }
        with patch("services.optimizer.chat_json", return_value=model_result) as mocked:
            result = ai_writing_assist(
                "shorten",
                "Experienced developer who builds accessible web products using Python and React.",
                section_type="summary",
            )

        self.assertEqual(result["suggested_text"], model_result["suggested_text"])
        self.assertEqual(mocked.call_args.kwargs["max_tokens"], 2000)
        self.assertEqual(mocked.call_args.kwargs["temperature"], 0.0)

    def test_shorten_retries_when_model_returns_invalid_json(self):
        model_result = {
            "suggested_text": "Builds accessible web products using Python and React.",
            "alternatives": [],
            "notes": "Removed repetition.",
        }
        parse_error = AIServiceError("Could not parse", code="AI_PARSE_ERROR", status=502)
        with patch("services.optimizer.chat_json", side_effect=[parse_error, model_result]) as mocked:
            result = ai_writing_assist(
                "shorten",
                "Experienced developer who builds accessible web products using Python and React.",
            )

        self.assertEqual(result["suggested_text"], model_result["suggested_text"])
        self.assertEqual(mocked.call_count, 2)

    def test_other_actions_do_not_retry_provider_errors(self):
        provider_error = AIServiceError("Provider unavailable", code="AI_PROVIDER_ERROR", status=502)
        with patch("services.optimizer.chat_json", side_effect=provider_error) as mocked:
            with self.assertRaises(AIServiceError):
                ai_writing_assist("rewrite", "Builds web applications.")
        self.assertEqual(mocked.call_count, 1)


if __name__ == "__main__":
    unittest.main()
