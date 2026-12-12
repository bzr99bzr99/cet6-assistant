# -*- coding: utf-8 -*-
"""中译英句子的本地批改：归一化、分词、词级差异和得分。

不依赖网络；AI 讲解只是锦上添花。
"""
from __future__ import annotations

import difflib
import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass, field

_TOKEN_RE = re.compile(r"[a-z]+(?:'[a-z]+)?")
_TRAILING = re.compile(r"[.!?。！？]+$")


def normalize_sentence(text: str) -> str:
    """统一大小写、引号、空白和句末标点。"""
    text = unicodedata.normalize("NFKC", text or "")
    text = (
        text.replace("’", "'")
        .replace("‘", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("–", "-")
        .replace("—", "-")
    )
    text = re.sub(r"\s+", " ", text).strip()
    # 学生可能把整句放进引号里；先去掉首尾引号，再去句末标点。
    text = text.strip("\"'“”‘’").strip()
    text = _TRAILING.sub("", text).strip()
    text = text.strip("\"'“”‘’").strip()
    return text.casefold()


def tokenize(text: str) -> list[str]:
    """只取英文词，词内撇号保留。标点/逗号不参与评分。"""
    return _TOKEN_RE.findall(normalize_sentence(text))


def _red(word: str) -> str:
    return (
        '<span style="color:#c0392b;font-weight:600;'
        'text-decoration:underline;">' + html.escape(word) + "</span>"
    )


@dataclass
class SentenceResult:
    score: int = 0
    exact: bool = False
    matched: int = 0
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    wrong: list[tuple[str, str]] = field(default_factory=list)
    target_tokens: list[str] = field(default_factory=list)
    answer_tokens: list[str] = field(default_factory=list)
    diff_html: str = ""
    normalized_answer: str = ""
    note: str = ""

    @property
    def total_gaps(self) -> int:
        return len(self.missing) + len(self.extra) + len(self.wrong)


def score_sentence(target: str, answer: str) -> SentenceResult:
    """按词级 F1 评分，100 表示词序和用词完全一致。"""
    target_tokens = tokenize(target)
    answer_tokens = tokenize(answer)
    result = SentenceResult(
        target_tokens=target_tokens,
        answer_tokens=answer_tokens,
        normalized_answer=normalize_sentence(answer),
    )
    if not target_tokens:
        result.note = "这道题没有可对照的英文句子。"
        return result
    if not answer_tokens:
        result.diff_html = " ".join(_red(t) for t in target_tokens)
        result.missing = list(target_tokens)
        result.note = "还没有写出英文句子。"
        return result

    matcher = difflib.SequenceMatcher(None, target_tokens, answer_tokens, autojunk=False)
    pieces: list[str] = []
    matched = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            matched += i2 - i1
            pieces.extend(html.escape(t) for t in target_tokens[i1:i2])
        elif tag == "delete":
            result.missing.extend(target_tokens[i1:i2])
            pieces.extend(_red(t) for t in target_tokens[i1:i2])
        elif tag == "replace":
            left = target_tokens[i1:i2]
            right = answer_tokens[j1:j2]
            pieces.extend(_red(t) for t in left)
            result.missing.extend(left[len(right):])
            result.extra.extend(right[len(left):])
            for a, b in zip(left, right):
                result.wrong.append((a, b))
        elif tag == "insert":
            result.extra.extend(answer_tokens[j1:j2])

    result.matched = matched
    result.missing = [t for t in result.missing if t]
    result.extra = [t for t in result.extra if t]
    result.diff_html = " ".join(pieces) + "."
    total = len(target_tokens) + len(answer_tokens)
    result.score = round(200 * matched / total) if total else 0
    result.exact = matched == len(target_tokens) == len(answer_tokens)
    if result.exact:
        result.score = 100
        result.note = "词序和用词完全一致。"
    elif result.score >= 80:
        result.note = "意思基本到位，改掉红色词就好了。"
    elif result.score >= 50:
        result.note = "主干有了，注意漏写和搭配。"
    else:
        result.note = "先抓主干：谁 + 做什么 + 补充信息。"
    if answer.strip() and tokenize(target) == tokenize(answer):
        raw_target = (target or "").strip()
        raw_answer = (answer or "").strip()
        if raw_target.casefold() != raw_answer.casefold():
            result.note += "（大小写/标点差异已忽略）"
    return result


def sentence_cache_key(target: str, answer: str) -> str:
    """同一参考句 + 同一学生答案只请求一次 AI。"""
    raw = f"{normalize_sentence(target)}|{normalize_sentence(answer)}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


def diff_summary(result: SentenceResult) -> str:
    """给 AI 的简短差异说明。"""
    parts = []
    if result.missing:
        parts.append("漏写：" + ", ".join(result.missing[:12]))
    if result.extra:
        parts.append("多写：" + ", ".join(result.extra[:12]))
    if result.wrong:
        parts.append(
            "替换：" + "; ".join(f"{a}→{b}" for a, b in result.wrong[:8])
        )
    return "；".join(parts) if parts else "无词级差异"

_COND_START = re.compile(
    r"^(if|when|while|although|though|because|since|unless|as)\b", re.I)
_BE_RE = re.compile(
    r"^(?P<subj>.+?)\b(?P<be>am|is|are|was|were|be|been|being)\b(?P<rest>.+)$",
    re.I)
_THERE_RE = re.compile(r"^there\s+(is|are|was|were)\b", re.I)
_IT_CLAUSE_RE = re.compile(
    r"^it\s+(is|was|seems|appears)\b.*\bthat\b", re.I)
_AUX_RE = re.compile(
    r"^(i|you|he|she|we|they|it|[A-Z][a-z]+)\s+"
    r"(will|would|can|could|should|may|might|must|has|have|had|do|does|did)\b",
    re.I)


def describe_structure(sentence: str) -> tuple[str, str, str]:
    """给参考句一个结构标签、意群拆法和一句可照着写的提示。

    只处理最常见的几种骨架；判断不了时给通用写法，不硬猜。
    """
    text = (sentence or "").strip()
    if not text:
        return ("先定主语，再选谓语。", "",
                "先想清楚“谁/什么 + 做什么”，再往外补。")
    if _COND_START.match(text):
        if "," in text:
            left, right = text.split(",", 1)
            return ("从句 + 主句",
                    f"【{left.strip()}】+【{right.strip()}】",
                    "先写连接词和条件/时间，再写主句；注意两边的时态。")
        return ("从句 + 主句", "",
                "先写连接词和条件/时间，再写主句；注意两边的时态。")
    if _THERE_RE.match(text):
        return ("There be + 名词 + 地点/时间", "",
                "There be 后面先放名词，再补地点或时间。")
    m = _IT_CLAUSE_RE.match(text)
    if m:
        left, right = re.split(r"\bthat\b", text, maxsplit=1, flags=re.I)
        return ("It + be + 形容词/名词 + that 从句",
                f"【{left.strip()}】+【that {right.strip()}】",
                "先写 It is + 形容词/名词，再用 that 从句说明真正的主语；中文常译成“……是……的”。")
    m = _BE_RE.match(text)
    if m and len(m.group("subj").split()) <= 8:
        return ("主语 + be 动词 + 表语",
                f"【{m.group('subj').strip()}】+【{m.group('be')}】"
                f"+【{m.group('rest').strip()}】",
                "先找主语，再把 be 动词和表语写完整；中文的“很”常对应 very，放在形容词前。")
    if _AUX_RE.match(text):
        return ("主语 + 助动词/情态动词 + 谓语", "",
                "先写主语，再写 will/have/can 这类词，最后写主要动作。")
    return ("主语 + 谓语 + 宾语/状语", "",
            "先定主语，再选谓语和时态，补宾语/表语，最后加时间地点。")
