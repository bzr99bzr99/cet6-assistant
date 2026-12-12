# -*- coding: utf-8 -*-
"""AI 精讲：用法、例句与句子解析（带 JSON 校验、缓存与重试）。"""
from __future__ import annotations

import logging
import re

from wordmem.core.ai_client import AIError, OpenAICompatClient, extract_json
from wordmem.core.repository import Repository
from wordmem.core.secret_store import unprotect

logger = logging.getLogger("wordmem.ai")

PROMPT_VERSION = 1
SYSTEM_PROMPT = (
    "你是中国大学英语六级（CET-6）词汇讲师。只输出一个 JSON 对象，"
    "不要 markdown、不要解释。"
)

_USER_TEMPLATE = """请为六级单词 "{word}"{phonetic} 生成精讲内容。

词典释义：
{meanings}

要求：
1. usage：2-3 条用法，每条包含词性 pos、常见搭配 pattern、中文说明 meaning_cn、
   一个不含目标词的短例 example。
2. sentence：一个 12-25 词、六级难度的自然英文句，必须使用该词的原形或变形；
   zh 为准确中文翻译。
3. parse：解析这个句子。
   - structure：一句话说明句子结构（如“主句 + 过去分词短语作状语”）。
   - chunks：2-5 个意群，每项 text（英文片段）、role（成分，如状语/主语/谓语/宾语）、
     note（中文说明）。
   - grammar：2-3 个语法点，每项 point（名称）与 explain（中文解释）。
   - word_use：目标词在本句中的具体用法。
4. 不要使用专有名词或生僻词；中文说明要简洁。
5. 严格按以下 JSON 结构输出：
{{"usage":[{{"pos":"v.","pattern":"abandon oneself to sth",
"meaning_cn":"沉溺于某事","example":"He abandoned himself to despair."}}],
"sentence":{{"en":"...","zh":"..."}},
"parse":{{"structure":"...","chunks":[{{"text":"...","role":"...",
"note":"..."}}],"grammar":[{{"point":"...","explain":"..."}}],
"word_use":"..."}}}}"""


# ---------------------------------------------------------------- 句子教练
SENTENCE_PROMPT_VERSION = 1
SENTENCE_SYSTEM_PROMPT = (
    "你是中国大学英语六级（CET-6）的中译英批改老师。只输出一个 JSON 对象，"
    "不要 markdown、不要解释。讲解要具体到学生这一句，不要泛泛而谈。"
)

_SENTENCE_TEMPLATE = """学生在做中译英练习。

中文提示：{zh}
参考英文句：{en}
关联单词：{word}{phonetic}
学生的答案：{answer}
本地词级差异：{diff}

请按下面的结构讲解，帮助学生学会“怎么写”，而不只是看答案：
1. verdict：一句话总评，先肯定写对的部分，再指出最需要改的一处。
2. structure：用中文说明参考句的骨架（主句/从句/非谓语/介词短语等）。
3. mapping：2-5 组中英对应片段，zh 是中文提示里的片段，en 是参考句里对应的英文。
4. mistakes：最多 3 条学生答案里的具体问题，your 是学生写法，better 是更好写法，
   why 用中文说明原因；没有明显错误就给空数组。
5. variants：最多 2 条可替换表达，en 是英文，note 说明适用场景或语气。
6. tip：一个可以迁移到六级写作/翻译的句型或记忆点。

严格输出：
{{"verdict":"...","structure":"...",
"mapping":[{{"zh":"...","en":"..."}}],
"mistakes":[{{"your":"...","better":"...","why":"..."}}],
"variants":[{{"en":"...","note":"..."}}],
"tip":"..."}}"""


def _clean(value, default: str = "") -> str:
    return value.strip() if isinstance(value, str) else default


def contains_word(sentence: str, word: str) -> bool:
    """目标词原形或常见屈折形式是否出现在句中。"""
    if not sentence or not word:
        return False
    pattern = re.compile(
        rf"\b{re.escape(word)}(?:s|es|ed|d|ing|eing)?\b", re.IGNORECASE)
    return bool(pattern.search(sentence))


def _normalize(raw: dict) -> dict:
    usage: list[dict] = []
    for item in raw.get("usage") or []:
        if not isinstance(item, dict):
            continue
        usage.append({
            "pos": _clean(item.get("pos")),
            "pattern": _clean(item.get("pattern")),
            "meaning_cn": _clean(item.get("meaning_cn")),
            "example": _clean(item.get("example")),
        })
        if len(usage) >= 3:
            break
    sentence = raw.get("sentence") if isinstance(raw.get("sentence"), dict) else {}
    parse = raw.get("parse") if isinstance(raw.get("parse"), dict) else {}
    chunks = []
    for item in parse.get("chunks") or []:
        if isinstance(item, dict):
            chunks.append({
                "text": _clean(item.get("text")),
                "role": _clean(item.get("role")),
                "note": _clean(item.get("note")),
            })
    grammar = []
    for item in parse.get("grammar") or []:
        if isinstance(item, dict):
            grammar.append({
                "point": _clean(item.get("point")),
                "explain": _clean(item.get("explain")),
            })
    return {
        "usage": usage,
        "sentence": {
            "en": _clean(sentence.get("en")),
            "zh": _clean(sentence.get("zh")),
        },
        "parse": {
            "structure": _clean(parse.get("structure")),
            "chunks": chunks,
            "grammar": grammar,
            "word_use": _clean(parse.get("word_use")),
        },
    }


def validate(data: dict, word: str) -> dict:
    """校验并补齐；不合格抛 AIError（可重试）。"""
    if not isinstance(data, dict):
        raise AIError("模型返回结构异常", "schema", True)
    out = _normalize(data)
    if not out["usage"]:
        raise AIError("缺少用法（usage）", "schema", True)
    if not out["sentence"]["en"] or not out["sentence"]["zh"]:
        raise AIError("缺少例句或翻译", "schema", True)
    if len(out["parse"]["chunks"]) < 2:
        raise AIError("句子解析缺少意群", "schema", True)
    if not out["parse"]["grammar"]:
        raise AIError("句子解析缺少语法点", "schema", True)
    if not out["parse"]["structure"]:
        out["parse"]["structure"] = "见意群划分"
    if not out["parse"]["word_use"]:
        out["parse"]["word_use"] = f"本句使用 {word} 的常见含义。"
    out["word_match"] = contains_word(out["sentence"]["en"], word)
    return out


def _text_field(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _sentence_value(prompt, name: str, default: str = "") -> str:
    if isinstance(prompt, dict):
        return _text_field(prompt.get(name)) or default
    return _text_field(getattr(prompt, name, "")) or default


def build_sentence_messages(prompt, answer: str, diff: str) -> list[dict]:
    """构造句子教练的对话消息。"""
    word = _sentence_value(prompt, "word")
    phonetic = _sentence_value(prompt, "phonetic")
    phonetic_text = f"（/{phonetic}/）" if phonetic else ""
    user = _SENTENCE_TEMPLATE.format(
        zh=_sentence_value(prompt, "zh"),
        en=_sentence_value(prompt, "en"),
        word=word,
        phonetic=phonetic_text,
        answer=(answer or "").strip() or "（未填写）",
        diff=(diff or "").strip() or "无词级差异",
    )
    return [
        {"role": "system", "content": SENTENCE_SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


def _normalize_sentence_teaching(raw: dict) -> dict:
    mapping = []
    for item in raw.get("mapping") or []:
        if not isinstance(item, dict):
            continue
        zh = _text_field(item.get("zh"))
        en = _text_field(item.get("en"))
        if zh and en:
            mapping.append({"zh": zh, "en": en})
        if len(mapping) >= 5:
            break
    mistakes = []
    for item in raw.get("mistakes") or []:
        if not isinstance(item, dict):
            continue
        mistakes.append({
            "your": _text_field(item.get("your")),
            "better": _text_field(item.get("better")),
            "why": _text_field(item.get("why")),
        })
        if len(mistakes) >= 3:
            break
    variants = []
    for item in raw.get("variants") or []:
        if not isinstance(item, dict):
            continue
        en = _text_field(item.get("en"))
        if en:
            variants.append({"en": en, "note": _text_field(item.get("note"))})
        if len(variants) >= 2:
            break
    return {
        "verdict": _text_field(raw.get("verdict")),
        "structure": _text_field(raw.get("structure")),
        "mapping": mapping,
        "mistakes": mistakes,
        "variants": variants,
        "tip": _text_field(raw.get("tip")),
    }


def validate_sentence_teaching(data: dict) -> dict:
    """校验句子教练 JSON；缺少中英对照或总评时抛 AIError（可重试）。"""
    if not isinstance(data, dict):
        raise AIError("模型返回结构异常", "schema", True)
    out = _normalize_sentence_teaching(data)
    if len(out["mapping"]) < 2:
        raise AIError("句子讲解缺少中英对照（mapping）", "schema", True)
    if not out["verdict"]:
        raise AIError("句子讲解缺少总评（verdict）", "schema", True)
    if not out["structure"]:
        out["structure"] = "见中英对照"
    if not out["tip"]:
        out["tip"] = ""
    return out


class AIContentService:
    """精讲生成入口；实际 HTTP 由调用方放到线程池执行。"""

    def __init__(self, repo: Repository, configs,
                 client_factory=None) -> None:
        self.repo = repo
        self.configs = configs
        self._factory = client_factory

    @property
    def config(self):
        return self.configs.config

    def configured(self) -> bool:
        c = self.config
        return bool(c.ai_base_url.strip() and c.ai_model.strip()
                    and unprotect(c.ai_api_key))

    def _client(self) -> OpenAICompatClient:
        c = self.config
        if self._factory is not None:
            return self._factory(c)
        if not self.configured():
            raise AIError("请先在设置中填写 AI 接口、模型和 Key", "not_configured", False)
        return OpenAICompatClient(
            c.ai_base_url, unprotect(c.ai_api_key), c.ai_model, c.ai_timeout)

    def model_key(self) -> str:
        return self.config.ai_model.strip() or "default"

    def cached(self, word: str) -> dict | None:
        return self.repo.get_ai_cache(word, self.model_key(), PROMPT_VERSION)

    def build_messages(self, word: str) -> list[dict]:
        phonetic = f"（音标 /{word['phonetic']}/）" if word.get("phonetic") else ""
        meanings = "\n".join(
            f"- {m.get('pos', '')} {m.get('meaning', '')}".strip()
            for m in word.get("meanings", [])) or "- （未提供）"
        user = _USER_TEMPLATE.format(
            word=word["text"], phonetic=phonetic, meanings=meanings)
        return [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user}]

    def generate(self, word: dict, force: bool = False) -> dict:
        """同步生成（主线程）；缓存命中直接返回，成功才写缓存。"""
        if not force:
            hit = self.cached(word["text"])
            if hit:
                return hit
        data = self.generate_remote(word)
        self.save_cache(word["text"], data)
        return data

    def generate_remote(self, word: dict) -> dict:
        """只做 HTTP 与校验，不碰 SQLite；可安全放进工作线程。"""
        client = self._client()
        try:
            messages = self.build_messages(word)
            content = client.chat(messages, max_tokens=900, json_mode=True)
            data = validate(extract_json(content), word["text"])
            if not data.get("word_match"):
                # 句子未用到目标词：追加一次纠正重试
                messages = messages + [
                    {"role": "assistant", "content": content},
                    {"role": "user",
                     "content": f"例句中没有出现 {word['text']}。请重新输出完整 JSON，"
                                f"确保 sentence.en 使用该词。"},
                ]
                content = client.chat(messages, max_tokens=900, json_mode=True)
                data = validate(extract_json(content), word["text"])
            if not data.get("word_match"):
                logger.warning("AI 句子仍未包含目标词: %s", word["text"])
            return data
        finally:
            client.close()

    # -------------------------------------------------------------- 句子教练
    def sentence_cached(self, key: str) -> dict | None:
        return self.repo.get_sentence_cache(
            key, self.model_key(), SENTENCE_PROMPT_VERSION
        )

    def generate_sentence_remote(self, prompt, answer: str, diff: str) -> dict:
        """批改一句中译英；只做 HTTP 与校验，不碰 SQLite。"""
        client = self._client()
        try:
            messages = build_sentence_messages(prompt, answer, diff)
            last_error: AIError | None = None
            for attempt in range(2):
                content = ""
                try:
                    content = client.chat(messages, max_tokens=700, json_mode=True)
                    return validate_sentence_teaching(extract_json(content))
                except AIError as exc:
                    last_error = exc
                    if attempt == 0 and content:
                        messages = messages + [
                            {"role": "assistant", "content": content},
                            {"role": "user",
                             "content": "上面的 JSON 缺少必要字段或格式不对。"
                                        "请只输出完整 JSON，mapping 至少 2 组，"
                                        "verdict 不能为空。"},
                        ]
                    else:
                        raise
            if last_error is not None:
                raise last_error
            raise AIError("模型没有返回可用的讲解", "schema", True)
        finally:
            client.close()

    def save_sentence_cache(self, key: str, data: dict) -> None:
        """在主线程写入句子教练缓存。"""
        self.repo.save_sentence_cache(
            key, self.model_key(), SENTENCE_PROMPT_VERSION, data
        )

    def save_cache(self, word: str, data: dict) -> None:
        """在主线程写入缓存，避免跨线程使用 SQLite 连接。"""
        self.repo.save_ai_cache(word, self.model_key(), PROMPT_VERSION, data)
