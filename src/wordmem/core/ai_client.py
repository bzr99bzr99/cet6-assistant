# -*- coding: utf-8 -*-
"""OpenAI 兼容 Chat Completions 客户端（不绑定任何厂商）。"""
from __future__ import annotations

import json
import logging
import time

import httpx

logger = logging.getLogger("wordmem.ai")


class AIError(Exception):
    """带用户可读信息的 AI 调用错误。"""

    def __init__(self, message: str, code: str = "error",
                 retryable: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.retryable = retryable


def endpoint(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return ""
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def extract_json(text: str) -> dict:
    """去掉代码围栏，截取首个 { 到末个 }。"""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1] if "\n" in raw else raw
        if raw.endswith("```"):
            raw = raw[:-3]
        raw = raw.strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise AIError("模型返回内容不是 JSON", "bad_json", True)
    try:
        data = json.loads(raw[start:end + 1])
    except ValueError as exc:
        raise AIError(f"模型返回 JSON 解析失败：{exc}", "bad_json", True) from exc
    if not isinstance(data, dict):
        raise AIError("模型返回的 JSON 不是对象", "bad_json", True)
    return data


class OpenAICompatClient:
    """最小实现：POST /chat/completions，Bearer 鉴权。"""

    def __init__(self, base_url: str, api_key: str, model: str,
                 timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.base_url = base_url.strip()
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout = max(5.0, float(timeout or 30))
        self._client = httpx.Client(
            timeout=self.timeout, transport=transport,
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"})

    def close(self) -> None:
        self._client.close()

    def chat(self, messages: list[dict], *, max_tokens: int = 900,
             temperature: float = 0.7, json_mode: bool = False,
             retry: bool = True) -> str:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        started = time.monotonic()
        attempts = 2 if retry else 1
        last: Exception | None = None
        for attempt in range(attempts):
            try:
                resp = self._client.post(endpoint(self.base_url), json=body)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last = exc
                logger.warning("AI 网络错误 attempt=%s: %s", attempt + 1, exc)
                if attempt + 1 < attempts:
                    time.sleep(1)
                    continue
                raise AIError("网络不可达或请求超时", "network", True) from exc

            status = resp.status_code
            if status == 400 and json_mode and attempt + 1 < attempts:
                # 部分服务商不支持 response_format，去掉后重试一次
                body.pop("response_format", None)
                json_mode = False
                logger.info("AI 400，去掉 response_format 重试")
                continue
            if status in (401, 403):
                raise AIError("API Key 无效或无权限", "auth", False)
            if status == 404:
                raise AIError("接口地址或模型不存在", "not_found", False)
            if status == 429:
                last = AIError("请求过多，请稍后重试", "rate_limit", True)
                if attempt + 1 < attempts:
                    time.sleep(1)
                    continue
                raise last
            if status >= 500:
                last = AIError(f"服务端错误（{status}）", "server", True)
                if attempt + 1 < attempts:
                    time.sleep(1)
                    continue
                raise last
            if status != 200:
                raise AIError(f"请求失败（HTTP {status}）", "http", False)

            try:
                data = resp.json()
                content = data["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise AIError("服务返回格式异常", "bad_response", True) from exc
            if not isinstance(content, str) or not content.strip():
                raise AIError("模型返回为空", "empty", True)
            logger.info("AI ok %.0fms model=%s", (time.monotonic() - started) * 1000,
                        self.model)
            return content
        raise last if isinstance(last, AIError) else AIError(
            "请求失败", "error", True)

    def ping(self) -> str:
        return self.chat([{"role": "user", "content": "只回复 OK"}],
                         max_tokens=8, temperature=0, retry=False)