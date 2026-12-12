# -*- coding: utf-8 -*-
"""开机自启：写入 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run。"""
from __future__ import annotations

import sys
from pathlib import Path

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE = "CET6Assistant"


def launch_command() -> str:
    """打包后直接启动 exe；开发环境用 pythonw + run.py。"""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" --minimized'
    python = Path(sys.executable).resolve()
    pythonw = python.with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else python
    run_py = Path(__file__).resolve().parents[3] / "run.py"
    return f'"{exe}" "{run_py}" --minimized'


def is_enabled() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, _VALUE)
            return bool(value)
    except OSError:
        return False


def set_enabled(enabled: bool) -> bool:
    """写入/删除并读回校验；无注册表权限时返回 False。"""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, _VALUE, 0, winreg.REG_SZ, launch_command())
            else:
                try:
                    winreg.DeleteValue(key, _VALUE)
                except FileNotFoundError:
                    pass
        return is_enabled() == enabled
    except OSError:
        return False