from __future__ import annotations

import unittest

from engine import TitleRecord, VerificationEngine, normalize_text, phonetic_key


def record(index: int, title: str, **kwargs) -> TitleRecord:
    return TitleRecord(id=index, title=title, **kwargs)


class NormalizationTests(unittest.TestCase):
    def test_spacing_punctuation_and_case_normalize_consistently(self) -> None:
        self.assertEqual(normalize_text("  D a i n i k!!! "), "d a i n i k")

    def test_indic_roman_phonetic_variants_share_a_close_key(self) -> None:
        left = phonetic_key("Namaskar")
        right = phonetic_key("Namascar")
        self.assertGreater(len(left), 0)
        self.assertGreaterEqual(
            __import__("difflib").SequenceMatcher(None, left, right).ratio(), 0.8
        )


class VerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = VerificationEngine(
            [
                record(0, "The Hindu", language="English", state="Delhi"),
                record(1, "Indian Express", language="English", state="Delhi"),
                record(2, "Namaskar Bharat", language="Hindi", state="Delhi"),
                record(3, "Pratidin Sandhya", language="Hindi", state="Delhi"),
                record(4, "Blue River Journal", language="English", state="Kerala"),
            ]
        )

    def test_spelling_variant_is_rejected(self) -> None:
        result = self.engine.verify("Namascar Bharat")
        self.assertEqual(result["decision"], "REJECT")
        self.assertGreaterEqual(result["maximum_similarity"], 88)

    def test_periodicity_modification_is_rejected(self) -> None:
        result = self.engine.verify("Dainik The Hindu Weekly")
        self.assertEqual(result["decision"], "REJECT")
        self.assertTrue(
            any(hit["code"] == "PERIODICITY_MODIFICATION" for hit in result["rule_hits"])
        )
        self.assertTrue(
            any(
                "periodicity" in evidence.lower()
                for match in result["matches"]
                for evidence in match["evidence"]
            )
        )

    def test_combination_of_existing_titles_is_rejected(self) -> None:
        result = self.engine.verify("Hindu Indian Express")
        self.assertEqual(result["decision"], "REJECT")
        self.assertTrue(
            any(
                hit["code"] == "COMBINED_EXISTING_TITLES"
                for hit in result["rule_hits"]
            )
        )

    def test_restricted_term_is_rejected(self) -> None:
        result = self.engine.verify("Police Crime Bulletin")
        self.assertEqual(result["approval_probability"], 0)
        self.assertTrue(
            any(hit["code"] == "DISALLOWED_TERM" for hit in result["rule_hits"])
        )

    def test_multilingual_concept_equivalence_is_rejected(self) -> None:
        result = self.engine.verify("Daily Evening")
        self.assertEqual(result["decision"], "REJECT")
        self.assertTrue(
            any(hit["code"] == "MULTILINGUAL_EQUIVALENCE" for hit in result["rule_hits"])
        )
        self.assertTrue(
            any(
                "multilingual concepts" in evidence.lower()
                for match in result["matches"]
                for evidence in match["evidence"]
            )
        )

    def test_distinctive_title_can_pass(self) -> None:
        result = self.engine.verify("Orchard Meridian Review")
        self.assertEqual(result["decision"], "LIKELY_ACCEPTABLE")

    def test_active_application_is_considered(self) -> None:
        result = self.engine.verify(
            "Copper Field Gazette",
            active_applications=[
                {
                    "application_id": "APP-0001",
                    "title": "Copper Field Gazette",
                    "status": "PENDING",
                    "language": "English",
                }
            ],
        )
        self.assertEqual(result["decision"], "REJECT")
        self.assertEqual(result["matches"][0]["source"], "application")

    def test_similar_active_application_has_priority(self) -> None:
        result = self.engine.verify(
            "Copper Fields Gazette",
            active_applications=[
                {
                    "application_id": "APP-0002",
                    "title": "Copper Field Gazette",
                    "status": "PENDING",
                    "language": "English",
                }
            ],
        )
        self.assertEqual(result["decision"], "REJECT")
        self.assertTrue(
            any(hit["code"] == "ACTIVE_APPLICATION_CONFLICT" for hit in result["rule_hits"])
        )

    def test_weak_prefix_and_suffix_do_not_create_uniqueness(self) -> None:
        result = self.engine.verify("India Blue River Journal News")
        self.assertEqual(result["decision"], "REJECT")
        self.assertTrue(
            any(hit["code"] == "WEAK_PREFIX_SUFFIX" for hit in result["rule_hits"])
        )

    def test_probability_never_exceeds_inverse_similarity(self) -> None:
        result = self.engine.verify("Namascar Bharat")
        cap = int(100 - result["maximum_similarity"])
        self.assertLessEqual(result["approval_probability"], max(0, cap + 1))


if __name__ == "__main__":
    unittest.main()
