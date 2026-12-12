# -*- coding: utf-8 -*-
"""单词拼写的字母级反馈与渐进提示。"""
from __future__ import annotations

import difflib
import html
from dataclasses import dataclass, field


@dataclass
class LetterDiff:
    """一次拼写尝试的字母差异。"""

    target_html: str
    extra: str = ""
    missing: list[str] = field(default_factory=list)
    extra_count: int = 0
    message: str = ""

    @property
    def exact(self) -> bool:
        return not self.missing and not self.extra


def _mark(text: str) -> str:
    return (
        '<span style="color:#c0392b;font-weight:700;'
        'text-decoration:underline;">' + html.escape(text) + "</span>"
    )


def letter_diff(target: str, attempt: str) -> LetterDiff:
    """比较目标单词与用户输入，返回可直接放进 QLabel 的富文本。"""
    target = (target or "").strip()
    attempt = (attempt or "").strip()
    if not attempt:
        return LetterDiff(
            target_html=html.escape(target),
            missing=list(target),
            message=f"还没有输入。这个单词共 {len(target)} 个字母。",
        )

    matcher = difflib.SequenceMatcher(None, target, attempt, autojunk=False)
    pieces: list[str] = []
    missing: list[str] = []
    extra_parts: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            pieces.append(html.escape(target[i1:i2]))
        elif tag in ("replace", "delete"):
            chunk = target[i1:i2]
            missing.extend(chunk)
            pieces.append(_mark(chunk))
            if tag == "replace" and j2 > j1:
                extra_parts.append(attempt[j1:j2])
        elif tag == "insert":
            extra_parts.append(attempt[j1:j2])

    extra = "".join(extra_parts)
    if not missing and not extra:
        message = "拼写正确。"
    else:
        parts = []
        if missing:
            parts.append(f"有 {len(missing)} 个字母写错或漏写（红色部分）")
        if extra:
            parts.append(f"多写了 {len(extra)} 个字母：{extra}")
        message = "；".join(parts) + "。对照红色字母再拼一遍。"
    return LetterDiff(
        target_html="".join(pieces),
        extra=extra,
        missing=missing,
        extra_count=len(extra),
        message=message,
    )


def progressive_hint(word: str, level: int) -> str:
    """渐进提示：0 只给长度，1 给首字母和字母格，2 给完整单词。"""
    word = (word or "").strip()
    if not word:
        return ""
    if level <= 0:
        return f"{len(word)} 个字母"
    if level == 1:
        chars = [c if (not c.isalpha() or i == 0) else "_" for i, c in enumerate(word)]
        return " ".join(chars)
    return word


def is_correct(target: str, attempt: str) -> bool:
    """单词判分：忽略首尾空白和大小写。"""
    return (attempt or "").strip().casefold() == (target or "").strip().casefold()
