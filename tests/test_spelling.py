# -*- coding: utf-8 -*-
"""单词拼写：判分、字母差异和渐进提示。"""
from __future__ import annotations

import unittest

from wordmem.core.spelling import is_correct, letter_diff, progressive_hint


class SpellingTestCase(unittest.TestCase):
    def test_correct_ignores_case_and_spaces(self) -> None:
        self.assertTrue(is_correct("abandon", "  Abandon "))
        self.assertFalse(is_correct("abandon", "abandons"))

    def test_letter_diff_marks_missing_letters(self) -> None:
        diff = letter_diff("abandon", "abandn")
        self.assertFalse(diff.exact)
        self.assertEqual(diff.missing, ["o"])
        self.assertIn("#c0392b", diff.target_html)
        self.assertIn("漏写", diff.message)

    def test_letter_diff_marks_extra_letters(self) -> None:
        diff = letter_diff("adapt", "adaapt")
        self.assertFalse(diff.exact)
        self.assertEqual(diff.extra, "a")
        self.assertIn("多写", diff.message)

    def test_letter_diff_exact(self) -> None:
        diff = letter_diff("adapt", "adapt")
        self.assertTrue(diff.exact)
        self.assertEqual(diff.message, "拼写正确。")

    def test_progressive_hint(self) -> None:
        self.assertEqual(progressive_hint("adapt", 0), "5 个字母")
        self.assertEqual(progressive_hint("adapt", 1), "a _ _ _ _")
        self.assertEqual(progressive_hint("adapt", 2), "adapt")
        self.assertEqual(progressive_hint("", 2), "")


if __name__ == "__main__":
    unittest.main()