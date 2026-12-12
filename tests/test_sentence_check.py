# -*- coding: utf-8 -*-
"""中译英本地批改：归一化、分词、词级得分与差异。"""
from __future__ import annotations

import unittest

from wordmem.core.sentence_check import (
    describe_structure,
    diff_summary,
    normalize_sentence,
    score_sentence,
    sentence_cache_key,
    tokenize,
)


class SentenceCheckTestCase(unittest.TestCase):
    def test_normalize_ignores_case_quotes_and_end_punctuation(self) -> None:
        self.assertEqual(
            normalize_sentence('  “I don’t know.”  '),
            "i don't know",
        )
        self.assertEqual(tokenize("I don't know."), ["i", "don't", "know"])

    def test_exact_after_case_and_punctuation(self) -> None:
        result = score_sentence(
            "When I was invited to the party, I readily accepted.",
            "when i was invited to the party i readily accepted",
        )
        self.assertTrue(result.exact)
        self.assertEqual(result.score, 100)
        self.assertEqual(result.total_gaps, 0)

    def test_missing_and_extra_words_are_reported(self) -> None:
        result = score_sentence(
            "I readily accepted the invitation.",
            "I accepted the invitation yesterday.",
        )
        self.assertFalse(result.exact)
        self.assertIn("readily", result.missing)
        self.assertIn("yesterday", result.extra)
        self.assertGreater(result.total_gaps, 0)
        self.assertLess(result.score, 100)

    def test_empty_answer_scores_zero_and_marks_target(self) -> None:
        result = score_sentence("I readily accepted.", "   ")
        self.assertEqual(result.score, 0)
        self.assertEqual(result.missing, ["i", "readily", "accepted"])
        self.assertIn("#c0392b", result.diff_html)

    def test_word_order_matters(self) -> None:
        result = score_sentence("The dog bit the man.", "The man bit the dog.")
        self.assertFalse(result.exact)
        self.assertLess(result.score, 100)

    def test_cache_key_normalizes_equivalent_answers(self) -> None:
        a = sentence_cache_key("I am here.", "i am here")
        b = sentence_cache_key("I am here", "I am here.")
        self.assertEqual(a, b)

    def test_diff_summary_contains_categories(self) -> None:
        result = score_sentence("I readily accepted.", "I accepted yesterday.")
        summary = diff_summary(result)
        self.assertIn("漏写", summary)
        self.assertIn("多写", summary)

    def test_structure_splits_be_sentence(self) -> None:
        label, chunks, tip = describe_structure("The report was pretty tame stuff.")
        self.assertIn("be", label)
        self.assertIn("The report", chunks)
        self.assertIn("pretty tame stuff", chunks)
        self.assertIn("be 动词", tip)

    def test_structure_handles_conditional_and_there_be(self) -> None:
        label, _, tip = describe_structure("If it rains, we will stay at home.")
        self.assertIn("从句", label)
        self.assertIn("连接词", tip)
        label, _, tip = describe_structure("There are many reasons for this.")
        self.assertIn("There be", label)
        self.assertIn("名词", tip)

    def test_structure_recognises_it_clause(self) -> None:
        label, chunks, tip = describe_structure(
            "It is not surprising that each whale devours more than one ton of krill daily.")
        self.assertIn("that 从句", label)
        self.assertIn("It is not surprising", chunks)
        self.assertIn("真正的主语", tip)

    def test_structure_falls_back_for_generic_sentence(self) -> None:
        label, note, tip = describe_structure("I readily accepted the invitation.")
        self.assertIn("主语", label)
        self.assertEqual(note, "")
        self.assertIn("时态", tip)


if __name__ == "__main__":
    unittest.main()