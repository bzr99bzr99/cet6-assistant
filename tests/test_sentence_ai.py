# -*- coding: utf-8 -*-
"""句子教练：提问构造、JSON 校验与失败重试。"""
from __future__ import annotations

import json
import unittest

from wordmem.config.settings import AppConfig
from wordmem.core.ai_client import AIError
from wordmem.core.ai_content import (
    AIContentService,
    build_sentence_messages,
    validate_sentence_teaching,
)
from wordmem.core.repository import Repository


GOOD = {
    "verdict": "主干正确，时态需要调整。",
    "structure": "主句 + when 引导的时间状语从句",
    "mapping": [
        {"zh": "我欣然接受", "en": "I readily accepted"},
        {"zh": "聚会的邀请", "en": "the invitation to the party"},
    ],
    "mistakes": [
        {"your": "I accept", "better": "I accepted",
         "why": "整句是过去发生的事，用过去式。"},
    ],
    "variants": [
        {"en": "I was glad to accept the invitation.",
         "note": "更口语，强调乐意。"},
    ],
    "tip": "readily 放在实义动词前，是六级写作里好用的副词。",
}

PROMPT = {
    "zh": "我欣然接受了聚会的邀请。",
    "en": "I readily accepted the invitation to the party.",
    "word": "accept",
    "phonetic": "əkˈsept",
}


class _FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0
        self.messages = None
        self.closed = False

    def chat(self, messages, **kwargs):
        self.calls += 1
        self.messages = messages
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)

    def close(self):
        self.closed = True


class _Config:
    def __init__(self):
        self.config = AppConfig()
        self.config.ai_base_url = "https://example.test/v1"
        self.config.ai_model = "test-model"
        self.config.ai_api_key = "plain:test-key"


class SentenceCoachTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repository(":memory:")
        self.configs = _Config()

    def tearDown(self) -> None:
        self.repo.close()

    def test_messages_include_reference_answer_and_diff(self) -> None:
        messages = build_sentence_messages(
            PROMPT, "I accept the invitation.", "漏写：readily；替换：accept→accepted")
        self.assertEqual(messages[0]["role"], "system")
        user = messages[1]["content"]
        self.assertIn(PROMPT["zh"], user)
        self.assertIn(PROMPT["en"], user)
        self.assertIn("I accept the invitation.", user)
        self.assertIn("漏写", user)
        self.assertIn("accept", user)

    def test_validate_requires_mapping_and_verdict(self) -> None:
        with self.assertRaises(AIError):
            validate_sentence_teaching({"verdict": "", "mapping": []})
        one = dict(GOOD, mapping=GOOD["mapping"][:1])
        with self.assertRaises(AIError):
            validate_sentence_teaching(one)
        out = validate_sentence_teaching(GOOD)
        self.assertEqual(out["verdict"], GOOD["verdict"])
        self.assertEqual(len(out["mapping"]), 2)

    def test_generate_retries_schema_error_then_succeeds(self) -> None:
        broken = dict(GOOD, mapping=[])
        client = _FakeClient([broken, GOOD])
        service = AIContentService(self.repo, self.configs,
                                   client_factory=lambda c: client)
        data = service.generate_sentence_remote(
            PROMPT, "I accept the invitation.", "漏写：readily")
        self.assertEqual(client.calls, 2)
        self.assertEqual(data["tip"], GOOD["tip"])
        self.assertTrue(client.closed)
        self.assertIn("mapping", client.messages[-1]["content"])

    def test_chat_error_does_not_masquerade_as_schema_retry(self) -> None:
        client = _FakeClient([AIError("网络失败", "network", True), GOOD])
        service = AIContentService(self.repo, self.configs,
                                   client_factory=lambda c: client)
        with self.assertRaises(AIError) as ctx:
            service.generate_sentence_remote(PROMPT, "x", "无差异")
        self.assertEqual(ctx.exception.code, "network")
        self.assertEqual(client.calls, 1)
        self.assertTrue(client.closed)

    def test_service_requires_key(self) -> None:
        self.configs.config.ai_api_key = ""
        service = AIContentService(self.repo, self.configs)
        self.assertFalse(service.configured())


if __name__ == "__main__":
    unittest.main()