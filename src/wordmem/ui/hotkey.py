# -*- coding: utf-8 -*-
"""全局快捷键（Windows RegisterHotKey），失败时静默降级。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x0001, 0x0002, 0x0004, 0x0008
_HOTKEY_ID = 0xB001


def parse_sequence(text: str) -> tuple[int, int] | None:
    """把 'Ctrl+Alt+W' 解析为 (modifiers, vk)。"""
    parts = [p.strip().lower() for p in (text or "").split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods = 0
    key = ""
    for part in parts:
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part in ("win", "meta"):
            mods |= MOD_WIN
        else:
            key = part
    if not key or len(key) != 1 or not key.isalnum():
        return None
    vk = ord(key.upper())
    return mods, vk


class _HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback) -> None:
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
            except (TypeError, ValueError):
                return False, 0
            if msg.message == WM_HOTKEY and msg.wParam == _HOTKEY_ID:
                self.callback()
                return True, 0
        return False, 0


class GlobalHotkey:
    """注册/注销一个全局快捷键；对象需由调用方持有。"""

    def __init__(self, app, hwnd: int) -> None:
        self.app = app
        self.hwnd = hwnd
        self._filter = _HotkeyFilter(self._trigger)
        self._callback = None
        self._registered = False

    def _trigger(self) -> None:
        if self._callback is not None:
            self._callback()

    def register(self, sequence: str, callback) -> bool:
        self.unregister()
        parsed = parse_sequence(sequence)
        if parsed is None:
            return False
        mods, vk = parsed
        try:
            user32 = ctypes.windll.user32
            ok = bool(user32.RegisterHotKey(self.hwnd, _HOTKEY_ID, mods, vk))
        except (AttributeError, OSError):
            return False
        if not ok:
            return False
        self._callback = callback
        self.app.installNativeEventFilter(self._filter)
        self._registered = True
        return True

    def unregister(self) -> None:
        if self._registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(self.hwnd, _HOTKEY_ID)
            except (AttributeError, OSError):
                pass
            self.app.removeNativeEventFilter(self._filter)
            self._registered = False
            self._callback = None