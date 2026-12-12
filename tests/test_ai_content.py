# -*- coding: utf-8 -*-
"""AI 精讲：JSON 校验、目标词校验、缓存与纠错重试。"""
from __future__ import annotations

import json
import unittest

from wordmem.config.settings import AppConfig
from wordmem.core.ai_client import AIError, extract_json
from wordmem.core.ai_content import AIContentService, contains_word, validate
from wordmem.core.repository import Repository


GOOD = {
    "usage": [
        {"pos": "v.", "pattern": "abandon oneself to sth",
         "meaning_cn": "沉溺于某事", "example": "He abandoned himself to grief."},
        {"pos": "n.", "pattern": "with abandon",
         "meaning_cn": "放纵地", "example": "She danced with abandon."},
    ],
    "sentence": {
        "en": "The villagers had to abandon their homes when the river rose.",
        "zh": "河水上涨时，村民们不得不放弃自己的家园。",
    },
    "parse": {
        "structure": "主句 + 时间状语从句",
        "chunks": [
            {"text": "The villagers", "role": "主语", "note": "动作发出者"},
            {"text": "had to abandon their homes", "role": "谓语+宾语",
             "note": "had to 表示客观必要"},
            {"text": "when the river rose", "role": "时间状语从句",
             "note": "when 引导从句"},
        ],
        "grammar": [
            {"point": "had to", "explain": "表示过去必须做某事。"},
            {"point": "when 从句", "explain": "引导时间状语从句。"},
        ],
        "word_use": "abandon 作及物动词，后接宾语，表示“放弃、抛弃”。",
    },
}


class _FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0
        self.closed = False

    def chat(self, messages, **kwargs):
        self.calls += 1
        reply = self.replies.pop(0)
        return reply if isinstance(reply, str) else json.dumps(reply)

    def close(self):
        self.closed = True


class _Config:
    def __init__(self):
        self.config = AppConfig()
        self.config.ai_base_url = "https://example.test/v1"
        self.config.ai_model = "test-model"
        self.config.ai_api_key = "plain:test-key"


class AIContentTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repository(":memory:")
        self.configs = _Config()
        self.word = {
            "text": "abandon",
            "phonetic": "[əˈbændən]",
            "meanings": [{"pos": "v.", "meaning": "放弃；抛弃"}],
        }

    def tearDown(self) -> None:
        self.repo.close()

    def test_extract_json_with_fence(self) -> None:
        self.assertEqual(extract_json('```json\n{"a":1}\n```'), {"a": 1})
        self.assertEqual(extract_json('前言 {"a":2} 后语'), {"a": 2})

    def test_contains_word_inflections(self) -> None:
        self.assertTrue(contains_word("He abandoned the plan.", "abandon"))
        self.assertTrue(contains_word("She is abandoning ship.", "abandon"))
        self.assertFalse(contains_word("They left the plan.", "abandon"))

    def test_validate_rejects_missing_chunks(self) -> None:
        broken = json.loads(json.dumps(GOOD))
        broken["parse"]["chunks"] = []
        with self.assertRaises(AIError):
            validate(broken, "abandon")

    def test_generate_caches_and_second_call_skips_http(self) -> None:
        client = _FakeClient([GOOD])
        service = AIContentService(self.repo, self.configs,
                                   client_factory=lambda c: client)
        data = service.generate(self.word)
        self.assertTrue(data["word_match"])
        self.assertEqual(client.calls, 1)
        self.assertTrue(client.closed)
        again = service.generate(self.word)
        self.assertEqual(client.calls, 1)      # 命中缓存
        self.assertEqual(again["sentence"]["en"], GOOD["sentence"]["en"])

    def test_generate_remote_does_not_write_cache(self) -> None:
        client = _FakeClient([GOOD])
        service = AIContentService(self.repo, self.configs,
                                   client_factory=lambda c: client)
        data = service.generate_remote(self.word)
        self.assertTrue(data["word_match"])
        self.assertIsNone(self.repo.get_ai_cache("abandon", "test-model", 1))

    def test_generate_retries_when_sentence_lacks_word(self) -> None:
        first = json.loads(json.dumps(GOOD))
        first["sentence"]["en"] = "The villagers had to leave their homes."
        client = _FakeClient([first, GOOD])
        service = AIContentService(self.repo, self.configs,
                                   client_factory=lambda c: client)
        data = service.generate(self.word)
        self.assertEqual(client.calls, 2)
        self.assertTrue(data["word_match"])

    def test_generate_does_not_cache_invalid(self) -> None:
        broken = json.loads(json.dumps(GOOD))
        broken["usage"] = []
        client = _FakeClient([broken])
        service = AIContentService(self.repo, self.configs,
                                   client_factory=lambda c: client)
        with self.assertRaises(AIError):
            service.generate(self.word)
        self.assertIsNone(self.repo.get_ai_cache("abandon", "test-model", 1))

    def test_not_configured(self) -> None:
        self.configs.config.ai_api_key = ""
        service = AIContentService(self.repo, self.configs)
        self.assertFalse(service.configured())
        with self.assertRaises(AIError) as ctx:
            service.generate(self.word)
        self.assertEqual(ctx.exception.code, "not_configured")


if __name__ == "__main__":
    unittest.main()