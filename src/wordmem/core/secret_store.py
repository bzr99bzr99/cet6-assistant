# -*- coding: utf-8 -*-
"""API Key 本地保护：优先 Windows DPAPI，失败时退回明文前缀。"""
from __future__ import annotations

import base64

_DPAPI_PREFIX = "dpapi:"
_PLAIN_PREFIX = "plain:"


def protect(text: str) -> str:
    """加密保存；任何异常都不阻止用户保存配置。"""
    if not text:
        return ""
    try:
        import win32crypt

        blob = win32crypt.CryptProtectData(
            text.encode("utf-8"), "CET6Assistant", None, None, None, 0)
        return _DPAPI_PREFIX + base64.b64encode(blob).decode("ascii")
    except Exception:
        return _PLAIN_PREFIX + base64.b64encode(text.encode("utf-8")).decode("ascii")


def unprotect(value: str) -> str:
    if not value:
        return ""
    try:
        if value.startswith(_DPAPI_PREFIX):
            import win32crypt

            blob = base64.b64decode(value[len(_DPAPI_PREFIX):])
            return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1].decode(
                "utf-8")
        if value.startswith(_PLAIN_PREFIX):
            return base64.b64decode(value[len(_PLAIN_PREFIX):]).decode("utf-8")
        return value
    except Exception:
        return ""


def is_protected(value: str) -> bool:
    return value.startswith(_DPAPI_PREFIX) or value.startswith(_PLAIN_PREFIX)