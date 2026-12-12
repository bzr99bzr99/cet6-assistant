# -*- coding: utf-8 -*-
"""从 ECDICT 生成 CET6 内置词书。

用法：python scripts/import_ecdict.py
数据：ECDICT（https://github.com/skywind3000/ECDICT，MIT）中 tag 含 cet6 的词；过滤无释义/非纯字母后约 5395 词。
音标与例句优先复用上游词书里已有的高质量内容，缺失部分交给 AI 精讲生成。
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "src" / "wordmem" / "resources" / "data"
CACHE = ROOT / ".cache" / "ecdict.csv"
URL = "https://raw.githubusercontent.com/skywind3000/ECDICT/master/ecdict.csv"

POS_RE = re.compile(r"^([a-z]{1,6}\.)\s*", re.I)


def ensure_csv() -> Path:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    if CACHE.exists() and CACHE.stat().st_size > 1_000_000:
        return CACHE
    print(f"下载 ECDICT（约 66MB）-> {CACHE}")
    with urllib.request.urlopen(URL, timeout=120) as resp, \
            open(CACHE, "wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if total and done // (1024 * 1024) != (done - len(chunk)) // (1024 * 1024):
                print(f"  {done * 100 // total}%", flush=True)
    return CACHE


def load_enrichment() -> dict[str, dict]:
    """复用上游词书中的音标与例句。"""
    out: dict[str, dict] = {}
    for name in ("kaoyan_words.json", "ielts_words.json",
                 "cet4_words.json", "cet6_words.json"):
        path = DATA / name
        if not path.exists():
            continue
        book = json.loads(path.read_text(encoding="utf-8"))
        for item in book.get("words", []):
            key = item["word"].strip().lower()
            if not key:
                continue
            slot = out.setdefault(key, {"phonetic": "", "examples": []})
            if not slot["phonetic"] and item.get("phonetic"):
                slot["phonetic"] = item["phonetic"]
            if not slot["examples"] and item.get("examples"):
                slot["examples"] = item["examples"]
    return out


def parse_meanings(translation: str) -> list[dict]:
    meanings, seen = [], set()
    for raw in (translation or "").replace("\\n", "\n").splitlines():
        line = raw.strip(" ;；")
        if not line:
            continue
        match = POS_RE.match(line)
        pos, meaning = "", line
        if match:
            pos, meaning = match.group(1).lower(), line[match.end():].strip()
        if not meaning:
            continue
        label = f"{pos} {meaning}".strip()
        if label not in seen:
            seen.add(label)
            meanings.append({"pos": pos, "meaning": meaning})
        if len(meanings) >= 4:
            break
    return meanings


def main() -> int:
    path = ensure_csv()
    enrich = load_enrichment()
    words = []
    with open(path, "r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            tags = (row.get("tag") or "").lower().split()
            if "cet6" not in tags:
                continue
            word = (row.get("word") or "").strip()
            if not word or not word.replace(" ", "").isalpha():
                continue
            meanings = parse_meanings(row.get("translation", ""))
            if not meanings:
                continue
            extra = enrich.get(word.lower(), {})
            phonetic = (row.get("phonetic") or "").strip() or extra.get("phonetic", "")
            if phonetic and not phonetic.startswith("["):
                phonetic = f"[{phonetic}]"
            try:
                frq = int(row.get("frq") or 0)
            except ValueError:
                frq = 0
            words.append({
                "word": word,
                "phonetic": phonetic,
                "meanings": meanings,
                "examples": extra.get("examples", []),
                "_frq": frq,
            })
    words.sort(key=lambda w: (w["_frq"] <= 0, w["_frq"] or 10 ** 9,
                              w["word"].lower()))
    for w in words:
        w.pop("_frq", None)
    book = {
        "book": {
            "name": "CET6 词汇",
            "description": "大学英语六级核心词汇（ECDICT 词表，含音标与例句）",
        },
        "words": words,
    }
    (DATA / "cet6_words.json").write_text(
        json.dumps(book, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")
    registry = {
        "default_book": "cet6_words.json",
        "books": [{
            "file": "cet6_words.json",
            "name": "CET6 词汇",
            "description": "大学英语六级核心词汇（含音标与例句）",
        }],
    }
    (DATA / "book_registry.json").write_text(
        json.dumps(registry, ensure_ascii=False, indent=1), encoding="utf-8")
    for name in ("ielts_words.json", "cet4_words.json", "kaoyan_words.json"):
        target = DATA / name
        if target.exists():
            target.unlink()
    print(f"完成：{len(words)} 词，"
          f"带音标 {sum(1 for w in words if w['phonetic'])}，"
          f"带例句 {sum(1 for w in words if w['examples'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())