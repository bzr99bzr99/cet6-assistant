# -*- coding: utf-8 -*-
"""学习页的 AI 精讲面板：用法、例句、意群与语法解析。"""
from __future__ import annotations

import html

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from wordmem.core.ai_client import AIError
from wordmem.ui import theme
from wordmem.ui.widgets import Card, IconButton


class _WorkerSignals(QObject):
    ok = Signal(object)
    fail = Signal(str)


class AIWorker(QRunnable):
    """在线程池里跑同步 HTTP；信号回到 UI 线程。"""

    def __init__(self, service, word: dict, force: bool = False) -> None:
        super().__init__()
        self.service = service
        self.word = word
        self.force = force
        self.signals = _WorkerSignals()

    def run(self) -> None:  # noqa: D401
        try:
            data = self.service.generate_remote(self.word)
            self.signals.ok.emit(data)
        except AIError as exc:
            self.signals.fail.emit(exc.message)
        except Exception as exc:  # pragma: no cover - 兜底
            self.signals.fail.emit(f"生成失败：{exc}")


def _label(text: str, color: str = theme.INK, size: int = 13,
           bold: bool = False, wrap: bool = True) -> QLabel:
    lb = QLabel(text)
    lb.setWordWrap(wrap)
    lb.setTextFormat(Qt.RichText if "<" in text else Qt.PlainText)
    lb.setStyleSheet(
        f"color:{color}; font-size:{size}px;"
        + ("font-weight:600;" if bold else ""))
    return lb


class InsightPanel(Card):
    """可折叠精讲卡片；内容放 QScrollArea，避免长文撑破小窗。"""

    refresh_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(alpha=165, radius=12, parent=parent)
        self._expanded = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(4)

        header = QHBoxLayout()
        self.title = QLabel("AI 精讲")
        self.title.setStyleSheet(
            f"color:{theme.GREEN}; font-size:13px; font-weight:600;")
        self.status = QLabel("")
        self.status.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:11px;")
        self.btn_refresh = IconButton("undo", color=theme.GREEN, size=24,
                                      icon_size=12, tooltip="重新生成")
        self.btn_toggle = QPushButton("收起")
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.setStyleSheet(
            "QPushButton{border:none;background:transparent;color:#5a6a72;"
            "font-size:11px;} QPushButton:hover{color:#2f3e46;}")
        self.btn_toggle.clicked.connect(self.toggle)
        header.addWidget(self.title)
        header.addWidget(self.status)
        header.addStretch(1)
        header.addWidget(self.btn_refresh)
        header.addWidget(self.btn_toggle)
        lay.addLayout(header)

        self.body = QWidget()
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(0, 2, 2, 2)
        self.body_lay.setSpacing(5)
        lay.addWidget(self.body, 1)

        self.btn_refresh.clicked.connect(self.refresh_requested)

    # ------------------------------------------------------------ 状态
    def _clear(self) -> None:
        while self.body_lay.count():
            item = self.body_lay.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    def begin_loading(self, cached: bool = False) -> None:
        self._clear()
        self.show()
        self._set_status("缓存" if cached else "生成中…")
        self.body_lay.addWidget(_label("正在生成用法、例句与解析…",
                                       theme.INK_SOFT, 13))

    def show_hint(self, message: str) -> None:
        self._clear()
        self.show()
        self._set_status("未配置")
        self.body_lay.addWidget(_label(message, theme.INK_SOFT, 12))

    def show_error(self, message: str) -> None:
        self._clear()
        self.show()
        self._set_status("失败")
        self.body_lay.addWidget(_label(message, "#b4603a", 13))
        tip = _label("可在「设置 → AI 精讲」检查接口、模型和 Key，或点右上角重试。",
                     theme.INK_SOFT, 12)
        self.body_lay.addWidget(tip)

    def show_content(self, data: dict) -> None:
        self._clear()
        self.show()
        self._set_status("已缓存" if data.get("_cached") else "")
        usage = data.get("usage") or []
        if usage:
            self.body_lay.addWidget(_label("用法", theme.GREEN, 12, True))
            for item in usage:
                text = (f"<b>{html.escape(item.get('pos', ''))}</b> "
                        f"{html.escape(item.get('pattern', ''))} "
                        f"{html.escape(item.get('meaning_cn', ''))}")
                lb = _label(text, theme.INK, 13)
                self.body_lay.addWidget(lb)
                if item.get("example"):
                    self.body_lay.addWidget(
                        _label(item["example"], theme.INK_SOFT, 12))

        sentence = data.get("sentence") or {}
        if sentence.get("en"):
            self.body_lay.addWidget(_label("例句", theme.GREEN, 12, True))
            en = html.escape(sentence["en"])
            word = data.get("word") or ""
            if word:
                import re
                en = re.sub(rf"\b({re.escape(word)})(s|es|ed|d|ing|eing)?\b",
                            r"<b>\1\2</b>", en, flags=re.IGNORECASE)
            self.body_lay.addWidget(_label(en, theme.INK_DARK, 14))
            self.body_lay.addWidget(_label(sentence.get("zh", ""),
                                           "#5a6a72", 12))

        parse = data.get("parse") or {}
        if parse.get("structure"):
            self.body_lay.addWidget(_label(
                f"<b>结构：</b>{html.escape(parse['structure'])}", theme.INK, 13))
        chunks = parse.get("chunks") or []
        if chunks:
            self.body_lay.addWidget(_label("意群", theme.GREEN, 12, True))
            for chunk in chunks:
                text = (f"<b>{html.escape(chunk.get('text', ''))}</b> "
                        f"<span style='color:#5f7480'>"
                        f"（{html.escape(chunk.get('role', ''))}）</span> "
                        f"{html.escape(chunk.get('note', ''))}")
                self.body_lay.addWidget(_label(text, theme.INK, 13))
        grammar = parse.get("grammar") or []
        if grammar:
            self.body_lay.addWidget(_label("语法", theme.GREEN, 12, True))
            for item in grammar:
                self.body_lay.addWidget(_label(
                    f"<b>{html.escape(item.get('point', ''))}</b>："
                    f"{html.escape(item.get('explain', ''))}", theme.INK, 13))
        if parse.get("word_use"):
            self.body_lay.addWidget(_label(
                f"<b>本句用法：</b>{html.escape(parse['word_use'])}",
                theme.INK, 13))
        self.body_lay.addStretch(1)

    # ------------------------------------------------------------ 折叠
    def toggle(self) -> None:
        self._expanded = not self._expanded
        self.body.setVisible(self._expanded)
        self.btn_toggle.setText("收起" if self._expanded else "展开")

    def reset(self) -> None:
        self._clear()
        self.hide()