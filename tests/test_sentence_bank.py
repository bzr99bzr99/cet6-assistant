# -*- coding: utf-8 -*-
"""整句题库：从词库例句中挑选可练习的中译英句子。"""
from __future__ import annotations

import random
import unittest

from wordmem.core.repository import Repository
from wordmem.core.sentence_bank import SentenceBank


WORDS = [
    {
        "word": "accept",
        "phonetic": "[əkˈsept]",
        "meanings": [{"pos": "v.", "meaning": "接受"}],
        "examples": [
            {"text": "I readily accepted the invitation to the party.",
             "trans": "我欣然接受了聚会的邀请。"},
            {"text": "She accepted the job offer without hesitation.",
             "trans": "她毫不犹豫地接受了这份工作。"},
        ],
    },
    {
        "word": "abandon",
        "phonetic": "[əˈbændən]",
        "meanings": [{"pos": "v.", "meaning": "放弃"}],
        "examples": [
            {"text": "The villagers had to abandon their homes when the river rose.",
             "trans": "河水上涨时，村民们不得不放弃自己的家园。"},
        ],
    },
    {
        "word": "benefit",
        "phonetic": "[ˈbenɪfɪt]",
        "meanings": [{"pos": "n.", "meaning": "好处"}],
        "examples": [
            {"text": "Regular exercise can benefit both body and mind.",
             "trans": "经常锻炼对身心都有好处。"},
        ],
    },
]


class SentenceBankTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repository(":memory:")
        book_id = self.repo.add_book("测试词书", "")
        self.repo.add_words(book_id, WORDS)
        self.bank = SentenceBank(self.repo, rng=random.Random(7))

    def tearDown(self) -> None:
        self.repo.close()

    def test_pick_returns_valid_clean_prompts(self) -> None:
        prompts = self.bank.pick(limit=3)
        self.assertEqual(len(prompts), 3)
        self.assertEqual(len({p.key for p in prompts}), 3)
        for prompt in prompts:
            self.assertTrue(prompt.en)
            self.assertTrue(prompt.zh)
            self.assertTrue(prompt.zh[-1] in "。！？!?.")
            self.assertTrue(prompt.phonetic)
            self.assertIn(prompt.word.lower(), prompt.en.lower())

    def test_short_or_dirty_examples_are_skipped(self) -> None:
        book_id = self.repo.add_book("噪声词书", "")
        self.repo.add_words(book_id, [
            {
                "word": "noise",
                "meanings": [{"pos": "n.", "meaning": "噪声"}],
                "examples": [
                    {"text": "Too short.", "trans": "太短。"},
                    {"text": "Visit https://example.com for details.",
                     "trans": "访问网站查看详情。"},
                    {"text": "The number is 12345 and it is used here.",
                     "trans": "这个数字在这里使用。"},
                ],
            },
        ])
        prompts = self.bank.pick(limit=8)
        self.assertTrue(all("noise" not in p.en.lower() for p in prompts))

    def test_limit_and_empty_book(self) -> None:
        prompts = self.bank.pick(limit=99)
        self.assertGreaterEqual(len(prompts), 3)
        self.assertEqual(len({p.key for p in prompts}), len(prompts))
        empty = Repository(":memory:")
        try:
            self.assertEqual(SentenceBank(empty).pick(limit=5), [])
        finally:
            empty.close()


if __name__ == "__main__":
    unittest.main()