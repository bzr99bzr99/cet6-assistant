# -*- coding: utf-8 -*-
"""对话框：学习统计 / 设置（学习、提醒、AI、窗口四个分页）。"""
from __future__ import annotations

import re
from datetime import date

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from wordmem.core import autostart
from wordmem.core.ai_client import AIError, OpenAICompatClient
from wordmem.core.secret_store import protect
from wordmem.ui import theme
from wordmem.ui.widgets import IconButton, SmoothBar, Switch


class BaseDialog(QDialog):
    """无边框白色圆角对话框基类：标题 + 关闭按钮 + 内容区。"""

    def __init__(self, title: str, parent: QWidget | None = None,
                 size: tuple[int, int] = (360, 340),
                 popup_close: bool = False) -> None:
        super().__init__(parent)
        if popup_close:
            self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint
                                | Qt.NoDropShadowWindowHint)
            self.setAttribute(Qt.WA_NoMouseReplay, True)
        else:
            self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
            self.setModal(True)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(*size)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.panel = QFrame(self)
        self.panel.setObjectName("panel")
        self.panel.setStyleSheet(
            "#panel { background: white; border-radius: 14px; }")
        outer.addWidget(self.panel)

        panel_lay = QVBoxLayout(self.panel)
        panel_lay.setContentsMargins(20, 14, 16, 18)
        panel_lay.setSpacing(12)

        head = QHBoxLayout()
        title_label = QLabel(title)
        title_label.setStyleSheet(
            f"color:{theme.INK_DARK}; font-size:16px; font-weight:600;")
        close = IconButton("close", color="#8a8f93", size=26, icon_size=13,
                           tooltip="关闭")
        close.clicked.connect(self.reject)
        head.addWidget(title_label)
        head.addStretch(1)
        head.addWidget(close)
        panel_lay.addLayout(head)
        self.body = QVBoxLayout()
        self.body.setSpacing(10)
        panel_lay.addLayout(self.body)


class MiniBars(QWidget):
    """最近 N 天学习量迷你柱状图。"""

    def __init__(self, values: list[tuple[str, int]], parent=None) -> None:
        super().__init__(parent)
        self.values = values
        self.setFixedHeight(64)

    def paintEvent(self, ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.values:
            return
        n = len(self.values)
        gap = 3
        width = max(2, (self.width() - gap * (n - 1)) / n)
        peak = max(1, max(v for _, v in self.values))
        base = self.height() - 14
        for i, (day, value) in enumerate(self.values):
            x = i * (width + gap)
            h = (base - 4) * value / peak
            color = QColor(theme.GREEN_ICON)
            color.setAlpha(210 if value else 60)
            p.setBrush(color)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(int(x), int(base - h), int(width), int(max(2, h)),
                              2, 2)
            if i == n - 1:
                p.setPen(QPen(QColor(theme.INK_SOFT)))
                p.drawText(int(x - 6), self.height() - 1, "今天")


class StatsDialog(BaseDialog):
    """学习统计：今日、连续天数、掌握度与最近 14 天柱状图。"""

    def __init__(self, ctx, parent=None) -> None:
        super().__init__("学习统计", parent, (380, 420), popup_close=True)
        stats = ctx.repo.stats_summary(date.today())

        tiles = [
            ("今日新学", stats.get("new_today", 0), theme.GREEN),
            ("今日复习", stats.get("reviews_today", 0), theme.INK_DARK),
            ("连续天数", stats.get("streak", 0), theme.ORANGE),
            ("待复习", stats["due"], theme.ORANGE),
            ("已学习", stats["learned"], theme.INK_DARK),
            ("已掌握", stats["mastered"], theme.GREEN),
        ]
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        for i, (key, value, color) in enumerate(tiles):
            grid.addWidget(self._tile(key, value, color), i // 2, i % 2)
        self.body.addLayout(grid)

        cap = QLabel("最近 14 天学习量")
        cap.setStyleSheet(
            f"color:{theme.INK_SOFT}; font-size:13px; padding-left:2px;")
        self.body.addWidget(cap)
        self.body.addWidget(MiniBars(ctx.repo.daily_counts(date.today(), 14)))

        cap2 = QLabel("总体进度")
        cap2.setStyleSheet(
            f"color:{theme.INK_SOFT}; font-size:13px; padding-left:2px;")
        self.body.addWidget(cap2)
        bar = SmoothBar(show_label=True, fill_color=theme.GREEN_ICON)
        bar.set_fraction(stats["learned"] / max(1, stats["total"]))
        bar.setFixedHeight(20)
        self.body.addWidget(bar)
        self.body.addStretch(1)

    @staticmethod
    def _tile(key: str, value, color: str) -> QFrame:
        tile = QFrame()
        tile.setStyleSheet("QFrame { background:#f4f7f8; border-radius:10px; }")
        lay = QVBoxLayout(tile)
        lay.setContentsMargins(14, 8, 14, 7)
        lay.setSpacing(0)
        v = QLabel(str(value))
        v.setStyleSheet(f"color:{color}; font-size:18px; font-weight:700;")
        k = QLabel(key)
        k.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:12px;")
        lay.addWidget(v)
        lay.addWidget(k)
        return tile


class _PingSignals(QObject):
    ok = Signal(str)
    fail = Signal(str)


class _PingWorker(QRunnable):
    def __init__(self, base_url: str, key: str, model: str, timeout: int) -> None:
        super().__init__()
        self.base_url = base_url
        self.key = key
        self.model = model
        self.timeout = timeout
        self.signals = _PingSignals()

    def run(self) -> None:
        client = None
        try:
            client = OpenAICompatClient(self.base_url, self.key, self.model,
                                        self.timeout)
            self.signals.ok.emit(client.ping())
        except AIError as exc:
            self.signals.fail.emit(exc.message)
        except Exception as exc:  # pragma: no cover
            self.signals.fail.emit(str(exc))
        finally:
            if client is not None:
                client.close()


class SettingsDialog(BaseDialog):
    """四页设置：学习计划 / 提醒常驻 / AI 精讲 / 窗口贴边。"""

    def __init__(self, ctx, parent=None) -> None:
        super().__init__("设置", parent, (460, 560), popup_close=True)
        self.ctx = ctx
        cfg = ctx.config
        self._clear_key = False

        tabs = QTabWidget()
        tabs.setStyleSheet(
            "QTabWidget::pane{border:none;}"
            "QTabBar::tab{background:transparent;color:#5a6a72;"
            "padding:6px 12px;font-size:13px;border-bottom:2px solid transparent;}"
            "QTabBar::tab:selected{color:#2f3e46;font-weight:600;"
            "border-bottom:2px solid #3fa26b;}")

        # ---------------------------------------------------------- 学习
        study = QWidget()
        sl = QVBoxLayout(study)
        sl.setContentsMargins(0, 8, 0, 0)
        sl.setSpacing(8)
        self.spin, box1 = self._stepper(5, 100, cfg.batch_size)
        sl.addWidget(self._tile("每组学习词数", box1))
        self.daily_spin, box2 = self._stepper(5, 100, cfg.daily_new)
        sl.addWidget(self._tile("每日新词上限", box2))
        self.curve = QComboBox()
        self.curve.addItem("轻量：10 分钟起", "gentle")
        self.curve.addItem("标准：5 分钟起", "classic")
        self.curve.addItem("按天：1 天起", "daily")
        idx = self.curve.findData(cfg.curve)
        self.curve.setCurrentIndex(max(0, idx))
        sl.addWidget(self._tile("艾宾浩斯曲线", self.curve))
        self.gap_spin, box3 = self._stepper(1, 5, cfg.requeue_gap)
        sl.addWidget(self._tile("答错重现间隔（词数）", box3,
                                "答错后在该词数与其 +1 之间随机重现"))
        self.auto_pron = Switch()
        self.auto_pron.setChecked(cfg.auto_pronounce)
        sl.addWidget(self._tile("出词时自动发音", self.auto_pron))
        sl.addStretch(1)
        tabs.addTab(study, "学习")

        # ---------------------------------------------------------- 提醒
        remind = QWidget()
        rl = QVBoxLayout(remind)
        rl.setContentsMargins(0, 8, 0, 0)
        rl.setSpacing(8)
        self.reminder_on = Switch()
        self.reminder_on.setChecked(cfg.reminder_enabled)
        rl.addWidget(self._tile("每日提醒", self.reminder_on))
        self.times_edit = QLineEdit(self._times_text(cfg.reminder_times))
        self.times_edit.setPlaceholderText("如 12:30, 20:30")
        self.times_edit.setFixedWidth(170)
        rl.addWidget(self._tile("提醒时刻", self.times_edit, "24 小时制，逗号分隔"))
        self.snooze_spin, box4 = self._stepper(5, 120, cfg.snooze_minutes)
        rl.addWidget(self._tile("稍后提醒（分钟）", box4))
        self.style_box = QComboBox()
        self.style_box.addItem("仅托盘气泡", "tray")
        self.style_box.addItem("气泡 + 弹出窗口", "popup")
        self.style_box.setCurrentIndex(
            1 if cfg.reminder_style == "popup" else 0)
        rl.addWidget(self._tile("提醒方式", self.style_box))
        self.autostart_sw = Switch()
        self.autostart_sw.setChecked(cfg.autostart)
        rl.addWidget(self._tile("开机自启", self.autostart_sw))
        self.hotkey_on = Switch()
        self.hotkey_on.setChecked(cfg.hotkey_enabled)
        rl.addWidget(self._tile("全局快捷键", self.hotkey_on))
        self.hotkey_edit = QLineEdit(cfg.hotkey)
        self.hotkey_edit.setFixedWidth(130)
        rl.addWidget(self._tile("快捷键", self.hotkey_edit,
                                "如 Ctrl+Alt+W；保存后生效"))
        test_btn = QPushButton("测试提醒")
        test_btn.setCursor(Qt.PointingHandCursor)
        test_btn.setFixedHeight(32)
        test_btn.setStyleSheet(
            "QPushButton{color:#2f7a52;border:1px solid #b9d8c8;"
            "border-radius:10px;font-size:13px;}"
            "QPushButton:hover{background:#f0f8f4;}")
        test_btn.clicked.connect(self._test_reminder)
        rl.addWidget(test_btn)
        rl.addStretch(1)
        tabs.addTab(remind, "提醒")

        # ---------------------------------------------------------- AI
        ai = QWidget()
        al = QVBoxLayout(ai)
        al.setContentsMargins(0, 8, 0, 0)
        al.setSpacing(8)
        self.ai_on = Switch()
        self.ai_on.setChecked(cfg.ai_enabled)
        al.addWidget(self._tile("学习时生成 AI 精讲", self.ai_on))
        self.base_edit = QLineEdit(cfg.ai_base_url)
        self.base_edit.setPlaceholderText("如 https://api.deepseek.com/v1")
        al.addWidget(self._tile("接口地址", self.base_edit))
        self.model_edit = QLineEdit(cfg.ai_model)
        self.model_edit.setPlaceholderText("如 deepseek-chat")
        al.addWidget(self._tile("模型", self.model_edit))
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.key_edit.setPlaceholderText(
            "已保存，留空不修改" if cfg.ai_api_key else "sk-...")
        al.addWidget(self._tile("API Key", self.key_edit))
        self.timeout_spin, box5 = self._stepper(10, 90, cfg.ai_timeout)
        al.addWidget(self._tile("超时（秒）", box5))
        self.prefetch_spin, box6 = self._stepper(0, 10, cfg.ai_prefetch)
        al.addWidget(self._tile("空闲预取词数", box6,
                                "开始一组后后台预生成后几个词的解析"))
        row = QHBoxLayout()
        ping_btn = QPushButton("测试连接")
        ping_btn.setCursor(Qt.PointingHandCursor)
        ping_btn.setStyleSheet(
            "QPushButton{color:#2f7a52;border:1px solid #b9d8c8;"
            "border-radius:10px;font-size:13px;padding:5px 10px;}"
            "QPushButton:hover{background:#f0f8f4;}")
        ping_btn.clicked.connect(self._test_ai)
        self.ping_label = QLabel("")
        self.ping_label.setStyleSheet(
            f"color:{theme.INK_SOFT}; font-size:12px;")
        row.addWidget(ping_btn)
        row.addWidget(self.ping_label, 1)
        al.addLayout(row)
        clear_cache_btn = QPushButton("清空 AI 解析缓存")
        clear_cache_btn.setCursor(Qt.PointingHandCursor)
        clear_cache_btn.setStyleSheet(
            "QPushButton{color:#8a5a2b;border:1px solid #e6d2bb;"
            "border-radius:10px;font-size:13px;padding:5px 10px;}")
        clear_cache_btn.clicked.connect(self._clear_ai_cache)
        al.addWidget(clear_cache_btn)
        al.addStretch(1)
        tabs.addTab(ai, "AI")

        # ---------------------------------------------------------- 窗口
        window = QWidget()
        wl = QVBoxLayout(window)
        wl.setContentsMargins(0, 8, 0, 0)
        wl.setSpacing(8)
        self.tray_close = Switch()
        self.tray_close.setChecked(cfg.close_to_tray)
        wl.addWidget(self._tile(
            "点关闭时收进托盘", self.tray_close,
            "关闭后程序继续在托盘运行；关掉则点 × 直接退出"))
        self.tray_min = Switch()
        self.tray_min.setChecked(cfg.minimize_to_tray)
        wl.addWidget(self._tile(
            "点最小化时收进托盘", self.tray_min,
            "不在任务栏留窗口，点托盘图标恢复"))
        self.edge_on = Switch()
        self.edge_on.setChecked(cfg.edge_dock)
        wl.addWidget(self._tile(
            "贴边自动显隐", self.edge_on,
            "开启后窗口收进屏幕边缘，鼠标靠近露出，移开自动收起"))
        self.edge_side = QComboBox()
        self.edge_side.addItem("右侧", "right")
        self.edge_side.addItem("左侧", "left")
        self.edge_side.setCurrentIndex(
            1 if cfg.edge_side == "left" else 0)
        wl.addWidget(self._tile("贴边位置", self.edge_side,
                                "窗口靠近哪侧屏幕边缘就收进哪侧"))
        self.edge_delay_spin, box7 = self._stepper(200, 2000, cfg.edge_delay_ms)
        box7.setToolTip("鼠标停在边缘多久后弹出；单位毫秒")
        wl.addWidget(self._tile("靠近多久后弹出（毫秒）", box7))
        self.edge_peek_spin, box8 = self._stepper(2, 40, cfg.edge_peek)
        box8.setToolTip("收起后留在屏幕内的像素宽度，用来把鼠标引回来")
        wl.addWidget(self._tile("收起时露出宽度（像素）", box8))
        tip = QLabel("提示：贴边开启后，点标题栏的贴边按钮也可以手动收起/弹出；"
                     "拖动窗口到屏幕边缘即可贴到那一侧。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:12px;")
        wl.addWidget(tip)
        wl.addStretch(1)
        tabs.addTab(window, "窗口")

        self.body.addWidget(tabs, 1)

        bottom = QHBoxLayout()
        reset_btn = QPushButton("恢复初始学习进度")
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.setFixedHeight(34)
        reset_btn.setStyleSheet(
            "QPushButton { color:#b03a3a; border:1px solid #e5c4c4;"
            " border-radius:10px; font-size:12px; padding:0 8px; }"
            "QPushButton:hover { background:#fdf1f1; }")
        reset_btn.clicked.connect(self._reset_progress)
        apply_btn = QPushButton("保存")
        apply_btn.setCursor(Qt.PointingHandCursor)
        apply_btn.setFixedHeight(36)
        apply_btn.setMinimumWidth(76)
        apply_btn.setStyleSheet(
            f"QPushButton {{ color:white; background:{theme.GREEN};"
            f" border-radius:18px; font-size:15px; font-weight:600;"
            f" padding:0 18px; }}"
            f"QPushButton:hover {{ background:{theme.GREEN_ICON}; }}")
        apply_btn.clicked.connect(self._save)
        bottom.addWidget(reset_btn)
        bottom.addStretch(1)
        bottom.addWidget(apply_btn)
        self.body.addLayout(bottom)

    # ------------------------------------------------------------ 构件
    @staticmethod
    def _times_text(times) -> str:
        if isinstance(times, str):
            return times
        return ", ".join(str(t) for t in (times or []))

    @staticmethod
    def _tile(text: str, content: QWidget, tooltip: str = "") -> QFrame:
        tile = QFrame()
        tile.setStyleSheet("QFrame { background:#f4f7f8; border-radius:10px; }")
        lay = QHBoxLayout(tile)
        lay.setContentsMargins(12, 7, 10, 7)
        lay.setSpacing(8)
        label = QLabel(text)
        label.setStyleSheet(f"color:{theme.INK}; font-size:13px;")
        lay.addWidget(label)
        lay.addStretch(1)
        lay.addWidget(content)
        if tooltip:
            for w in (tile, *tile.findChildren(QWidget)):
                w.setToolTip(tooltip)
        return tile

    @staticmethod
    def _stepper(lo: int, hi: int, value: int) -> tuple[QSpinBox, QWidget]:
        spin = QSpinBox()
        spin.setRange(lo, hi)
        spin.setValue(value)
        spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        spin.setAlignment(Qt.AlignCenter)
        spin.setFixedSize(54, 28)
        spin.setStyleSheet(
            "QSpinBox { background:white; border:1px solid #dbe3e6;"
            " border-radius:8px; color:#2f3e46; font-size:14px;"
            " font-weight:600; }"
            "QSpinBox:focus { border:1px solid #3fa26b; }")
        minus = IconButton("minus", color=theme.GREEN, size=28, icon_size=12,
                           tooltip="减少")
        plus = IconButton("plus", color=theme.GREEN, size=28, icon_size=12,
                          tooltip="增加")
        minus.clicked.connect(lambda: spin.stepBy(-1))
        plus.clicked.connect(lambda: spin.stepBy(1))
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        lay.addWidget(minus)
        lay.addWidget(spin)
        lay.addWidget(plus)
        return spin, box

    def _parse_times(self) -> list[str] | None:
        raw = self.times_edit.text().replace("，", ",")
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        valid = []
        for part in parts:
            if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", part):
                QMessageBox.warning(self, "格式错误",
                                    f"提醒时刻“{part}”不是 HH:MM 格式。")
                return None
            hh, mm = part.split(":")
            valid.append(f"{int(hh):02d}:{mm}")
        if self.reminder_on.isChecked() and not valid:
            QMessageBox.warning(self, "缺少时刻", "请至少填写一个提醒时刻。")
            return None
        return sorted(set(valid))

    # ------------------------------------------------------------ 动作
    def _test_reminder(self) -> None:
        if self.ctx.reminder is not None:
            self.ctx.reminder.test()

    def _test_ai(self) -> None:
        base, model = self.base_edit.text().strip(), self.model_edit.text().strip()
        key = self.key_edit.text().strip()
        if not key:
            from wordmem.core.secret_store import unprotect
            key = unprotect(self.ctx.config.ai_api_key)
        if not (base and key and model):
            self.ping_label.setText("请先填写接口、Key 和模型")
            return
        self.ping_label.setText("连接中…")
        worker = _PingWorker(base, key, model, self.timeout_spin.value())
        worker.signals.ok.connect(lambda text: self.ping_label.setText(
            f"连接成功：{text[:20]}"))
        worker.signals.fail.connect(
            lambda text: self.ping_label.setText(f"失败：{text}"))
        QThreadPool.globalInstance().start(worker)

    def _clear_ai_cache(self) -> None:
        if QMessageBox.question(
                self, "确认", "清空后所有词会重新调用 AI 生成，确定吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.ctx.repo.clear_ai_cache()
            QMessageBox.information(self, "完成", "AI 解析缓存已清空。")

    def _save(self) -> None:
        times = self._parse_times()
        if times is None:
            return
        cfg = self.ctx.config
        cfg.batch_size = self.spin.value()
        cfg.daily_new = self.daily_spin.value()
        cfg.curve = self.curve.currentData()
        cfg.requeue_gap = self.gap_spin.value()
        cfg.auto_pronounce = self.auto_pron.isChecked()

        cfg.reminder_enabled = self.reminder_on.isChecked()
        cfg.reminder_times = times
        cfg.snooze_minutes = self.snooze_spin.value()
        cfg.reminder_style = self.style_box.currentData()
        cfg.close_to_tray = self.tray_close.isChecked()
        cfg.minimize_to_tray = self.tray_min.isChecked()
        cfg.hotkey_enabled = self.hotkey_on.isChecked()
        cfg.hotkey = self.hotkey_edit.text().strip() or "Ctrl+Alt+W"

        cfg.edge_dock = self.edge_on.isChecked()
        cfg.edge_side = self.edge_side.currentData()
        cfg.edge_delay_ms = self.edge_delay_spin.value()
        cfg.edge_peek = self.edge_peek_spin.value()

        cfg.ai_enabled = self.ai_on.isChecked()
        cfg.ai_base_url = self.base_edit.text().strip()
        cfg.ai_model = self.model_edit.text().strip()
        cfg.ai_timeout = self.timeout_spin.value()
        cfg.ai_prefetch = self.prefetch_spin.value()
        key = self.key_edit.text().strip()
        if key:
            cfg.ai_api_key = protect(key)

        old_autostart = cfg.autostart
        cfg.autostart = self.autostart_sw.isChecked()
        if cfg.autostart != old_autostart and not autostart.set_enabled(cfg.autostart):
            QMessageBox.warning(self, "开机自启",
                                "写入注册表失败，可能是权限限制；设置已保存，"
                                "但需要手动把程序快捷方式放入启动目录。")
        self.ctx.configs.save()
        self.accept()

    def _reset_progress(self) -> None:
        ret = QMessageBox.question(
            self, "确认", "确定要清空全部学习记录吗？此操作不可恢复。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret == QMessageBox.Yes:
            self.ctx.repo.reset_progress()
            QMessageBox.information(self, "完成", "学习进度已重置。")
            self.accept()