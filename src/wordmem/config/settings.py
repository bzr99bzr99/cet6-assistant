# -*- coding: utf-8 -*-
"""应用配置：内存数据类 + JSON 持久化。"""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field

from wordmem.config.paths import config_file

_FONT_SCALES = (0.85, 1.0, 1.18)


@dataclass
class AppConfig:
    """全局用户配置。"""

    batch_size: int = 20            # 每组学习词数
    daily_new: int = 20             # 每日新词上限
    curve: str = "gentle"           # 艾宾浩斯曲线：gentle / classic / daily
    requeue_gap: int = 3            # 答错重现间隔基数：实际在 [gap, gap+1] 内随机（默认 3 → 随机 3~4 词后重现）
    auto_pronounce: bool = True     # 出词时自动发音
    ui_opacity: float = 1.0         # 界面不透明度（0.25 ~ 1.0）
    ghost_mode: bool = False        # 透明模式（低不透明度 + 高亮轮廓）
    auto_hide: bool = False         # 鼠标移出窗口时隐藏内容区（仅保留菜单栏，窗口原位不动）
    edge_dock: bool = False         # 贴边自动收起：窗口缩到屏幕边缘，只留细条
    edge_side: str = "auto"         # auto / left / right
    edge_delay_ms: int = 550        # 鼠标移出后延迟收起
    edge_peek: int = 10             # 收起后留在屏幕内的细条宽度
    font_level: int = 1             # 单词字号档位 0/1/2

    # ---- 提醒与常驻 ----
    reminder_enabled: bool = True
    reminder_times: list = field(default_factory=lambda: ["12:30", "20:30"])
    snooze_minutes: int = 15
    reminder_style: str = "tray"    # tray / popup
    close_to_tray: bool = True      # 点关闭按钮时收进托盘（False 则退出）
    minimize_to_tray: bool = True   # 点最小化按钮时收进托盘（不在任务栏保留）
    autostart: bool = False
    hotkey_enabled: bool = False
    hotkey: str = "Ctrl+Alt+W"

    # ---- AI 精讲 ----
    ai_enabled: bool = True
    ai_base_url: str = "https://api.deepseek.com/v1"
    ai_api_key: str = ""
    ai_model: str = "deepseek-chat"
    ai_timeout: int = 30
    ai_prefetch: int = 3

    def scale(self) -> float:
        """当前字号缩放系数。"""
        return _FONT_SCALES[self.font_level] if 0 <= self.font_level < len(_FONT_SCALES) else 1.0

    def cycle_font(self) -> float:
        """循环切换字号档位，返回新缩放系数。"""
        self.font_level = (self.font_level + 1) % len(_FONT_SCALES)
        return self.scale()


class ConfigManager:
    """线程安全的配置加载 / 保存。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.config = self.load()

    def load(self) -> AppConfig:
        try:
            raw = json.loads(config_file().read_text(encoding="utf-8"))
            valid = {f: raw[f] for f in AppConfig.__dataclass_fields__ if f in raw}
            return AppConfig(**valid)
        except (OSError, ValueError, TypeError):
            return AppConfig()

    def save(self) -> None:
        with self._lock:
            try:
                config_file().write_text(
                    json.dumps(asdict(self.config), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except OSError:
                pass  # 配置写入失败不致命，保持静默
