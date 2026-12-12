# -*- coding: utf-8 -*-
"""从词库例句中挑选适合中译英练习的整句。"""
from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass

from wordmem.core.sentence_check import tokenize


@dataclass(frozen=True)
class SentencePrompt:
    key: str
    word_id: int
    word: str
    phonetic: str
    en: str
    zh: str


_HAS_CJK = re.compile(r"[\u4e00-\u9fff]")
_URL = re.compile(r"(https?://|www\.)", re.IGNORECASE)
_CJK_END = "。！？!?."


def _valid(en: str, zh: str) -> bool:
    en = (en or "").strip()
    zh = (zh or "").strip()
    if not en or not zh:
        return False
    if "..." in en or "…" in en or _URL.search(en):
        return False
    if re.search(r"\d", en):
        return False
    if _HAS_CJK.search(en):
        return False
    if not re.search(r"[.!?]$", en):
        return False
    if re.search(r'[;()"“”]', en):
        return False
    length = len(tokenize(en))
    if not (6 <= length <= 20):
        return False
    # 去掉带专有名词的新闻句，零基础练习更容易迁移。
    words = re.findall(r"[A-Za-z]+", en)
    if any(w[0].isupper() and w != "I" for w in words[1:]):
        return False
    if len(_HAS_CJK.findall(zh)) < 2:
        return False
    return zh[-1] in _CJK_END


class SentenceBank:
    """按活动词书抽取整句；优先每个单词只取一句，保证多样性。"""

    def __init__(self, repo, rng: random.Random | None = None) -> None:
        self.repo = repo
        self.rng = rng or random.Random()

    def pick(
        self,
        limit: int = 8,
        recent: set[str] | frozenset[str] = frozenset(),
    ) -> list[SentencePrompt]:
        limit = max(1, int(limit))
        words = self.repo.get_all_words()
        candidates: list[SentencePrompt] = []
        seen_sentences: set[str] = set()

        for word in words:
            options: list[tuple[str, str]] = []
            for example in getattr(word, "examples", []) or []:
                en = getattr(example, "text", "") or ""
                zh = getattr(example, "translation", "") or ""
                if not _valid(en, zh):
                    continue
                key = _sentence_key(en)
                if key in seen_sentences:
                    continue
                options.append((en, zh))
            if not options:
                continue
            # 优先没练过的句子；都练过就允许重复。
            fresh = [o for o in options if _prompt_key(word.id, o[0]) not in recent]
            en, zh = self.rng.choice(fresh or options)
            seen_sentences.add(_sentence_key(en))
            candidates.append(
                SentencePrompt(
                    key=_prompt_key(word.id, en),
                    word_id=int(word.id),
                    word=word.text,
                    phonetic=word.phonetic,
                    en=en.strip(),
                    zh=zh.strip(),
                )
            )

        if len(candidates) < limit:
            # 词书里可用的整句不够时，允许同一单词的另一条例句补足。
            extra: list[SentencePrompt] = []
            seen_keys = {c.key for c in candidates}
            for word in words:
                for example in getattr(word, "examples", []) or []:
                    en = getattr(example, "text", "") or ""
                    zh = getattr(example, "translation", "") or ""
                    if not _valid(en, zh):
                        continue
                    key = _prompt_key(word.id, en)
                    if key in seen_keys or _sentence_key(en) in seen_sentences:
                        continue
                    if key in recent:
                        continue
                    seen_keys.add(key)
                    seen_sentences.add(_sentence_key(en))
                    extra.append(
                        SentencePrompt(
                            key=key,
                            word_id=int(word.id),
                            word=word.text,
                            phonetic=word.phonetic,
                            en=en.strip(),
                            zh=zh.strip(),
                        )
                    )
            self.rng.shuffle(extra)
            candidates.extend(extra[: max(0, limit - len(candidates))])

        self.rng.shuffle(candidates)
        return candidates[:limit]


def _sentence_key(en: str) -> str:
    return re.sub(r"\s+", " ", (en or "").strip().casefold())


def _prompt_key(word_id: int, en: str) -> str:
    raw = f"{word_id}|{_sentence_key(en)}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:18]