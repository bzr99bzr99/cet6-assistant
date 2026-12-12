# -*- coding: utf-8 -*-
"""首页：词书进度卡片 + 学新词 / 复习词入口。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from wordmem.ui import theme
from wordmem.ui.widgets import Card, IconButton, PillButton, SmoothBar


class NumberCard(Card):
    """底部统计卡片：大数字 + 胶囊操作按钮；点击整张卡片即可触发操作。"""

    clicked = Signal()

    def __init__(self, action_text: str, icon_name: str, parent=None) -> None:
        super().__init__(alpha=190, radius=12, parent=parent)
        self._base_alpha = 190
        self._hover_alpha = 225
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(action_text)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 16, 14, 14)
        lay.setSpacing(12)

        self.number = QLabel("0")
        self.number.setAlignment(Qt.AlignCenter)
        f = QFont()
        f.setPixelSize(24)
        f.setBold(True)
        self.number.setFont(f)
        self.number.setStyleSheet(f"color:{theme.INK_DARK};")

        self.button = PillButton(action_text, icon_name, theme.GREEN)
        self.button.setFixedHeight(40)
        # 按钮点击同样视为整卡点击（QPushButton 拦截鼠标事件，需单独接线）
        self.button.clicked.connect(self.clicked)

        lay.addStretch(1)
        lay.addWidget(self.number)
        lay.addWidget(self.button)
        lay.addStretch(1)

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(ev)

    def enterEvent(self, ev) -> None:  # noqa: N802
        self._alpha = self._hover_alpha
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev) -> None:  # noqa: N802
        self._alpha = self._base_alpha
        self.update()
        super().leaveEvent(ev)


class BookCard(Card):
    """词书进度卡片。"""

    def __init__(self, parent=None) -> None:
        super().__init__(alpha=175, radius=14, parent=parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 14, 16)
        lay.setSpacing(6)

        top = QHBoxLayout()
        self.name = QLabel("词书")
        self.name.setStyleSheet(f"color:{theme.GREEN}; font-size:15px; font-weight:600;")
        self.list_btn = IconButton("list", color=theme.GREEN, size=26,
                                   icon_size=14, tooltip="查看全部单词")
        self.more = IconButton("chevron", color=theme.GREEN, size=26, icon_size=14,
                               tooltip="词书详情")
        top.addWidget(self.name)
        top.addStretch(1)
        top.addWidget(self.list_btn)
        top.addWidget(self.more)
        lay.addLayout(top)

        lay.addStretch(1)
        self.counter = QLabel("0 / 0")
        self.counter.setAlignment(Qt.AlignCenter)
        f = QFont()
        f.setPixelSize(19)
        self.counter.setFont(f)
        self.counter.setStyleSheet(f"color:{theme.INK};")
        lay.addWidget(self.counter)
        lay.addSpacing(6)

        self.bar = SmoothBar(show_label=True, fill_color=theme.GREEN_ICON)
        self.bar.setFixedHeight(20)
        lay.addWidget(self.bar)


class TodayCard(Card):
    """今日进度 + 连续天数。"""

    def __init__(self, parent=None) -> None:
        super().__init__(alpha=170, radius=12, parent=parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        row = QHBoxLayout()
        self.today = QLabel("今日 0 / 0")
        self.today.setStyleSheet(
            f"color:{theme.INK_DARK}; font-size:14px; font-weight:600;")
        self.streak = QLabel("连续 0 天")
        self.streak.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:13px;")
        row.addWidget(self.today)
        row.addStretch(1)
        row.addWidget(self.streak)
        lay.addLayout(row)
        self.bar = SmoothBar(fill_color=theme.GREEN_ICON)
        self.bar.setFixedHeight(16)
        lay.addWidget(self.bar)


class HomeView(QWidget):
    """首页视图。"""

    start_session = Signal(str)  # "new" / "review"
    word_list_requested = Signal()
    book_manage_requested = Signal()
    spell_words_requested = Signal()
    spell_sentences_requested = Signal()
    settings_saved = Signal()

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx

        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 4)
        lay.setSpacing(0)

        header = QHBoxLayout()
        self.btn_settings = IconButton("settings", size=34, icon_size=19,
                                       tooltip="设置")
        self.btn_stats = IconButton("chart", size=34, icon_size=19,
                                    tooltip="学习统计")
        header.addWidget(self.btn_settings)
        header.addStretch(1)
        header.addWidget(self.btn_stats)
        lay.addLayout(header)

        lay.addStretch(1)
        self.book_card = BookCard()
        lay.addWidget(self.book_card)
        lay.addSpacing(10)
        self.today_card = TodayCard()
        lay.addWidget(self.today_card)
        lay.addSpacing(8)

        practice = QHBoxLayout()
        practice.setSpacing(10)
        self.btn_spell_words = PillButton("单词拼写", "pen", theme.GREEN)
        self.btn_spell_sentences = PillButton("句子拼写", "sentence", theme.GREEN)
        for btn in (self.btn_spell_words, self.btn_spell_sentences):
            btn.setFixedHeight(38)
            practice.addWidget(btn, 1)
        lay.addLayout(practice)
        lay.addStretch(1)

        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        self.card_new = NumberCard("学新词", "book_new")
        self.card_review = NumberCard("复习词", "book_review")
        bottom.addWidget(self.card_new, 1)
        bottom.addWidget(self.card_review, 1)
        lay.addLayout(bottom)

        # ---- 信号 ----
        self.card_new.clicked.connect(lambda: self._start("new"))
        self.card_review.clicked.connect(lambda: self._start("review"))
        self.btn_settings.clicked.connect(self._open_settings)
        self.btn_stats.clicked.connect(self._open_stats)
        self.book_card.more.clicked.connect(self._open_book_info)
        self.book_card.list_btn.clicked.connect(self._open_word_list)
        self.btn_spell_words.clicked.connect(
            lambda: self.spell_words_requested.emit())
        self.btn_spell_sentences.clicked.connect(
            lambda: self.spell_sentences_requested.emit())

        self.refresh()

    def _start(self, mode: str) -> None:
        """整卡点击入口；无可用词时按钮禁用，不触发会话。"""
        button = self.card_new.button if mode == "new" else self.card_review.button
        if button.isEnabled():
            self.start_session.emit(mode)

    # ------------------------------------------------------------ 数据刷新
    def refresh(self) -> None:
        summary = self.ctx.service.home_summary()
        book = self.ctx.repo.get_active_book()
        total, learned = summary["total"], summary["learned"]

        self.book_card.name.setText(book.name if book else "词书")
        self.book_card.counter.setText(f"{learned} / {total}")
        fraction = learned / total if total else 0.0
        self.book_card.bar.set_fraction(fraction)

        goal = max(1, summary["goal"])
        self.card_new.number.setText(f"{summary['today_new']}/{goal}")
        self.card_review.number.setText(str(summary["review_left"]))
        remain_new = max(0, summary["new_left"])
        self.card_new.button.setEnabled(remain_new > 0)
        self.card_new.setToolTip(f"今日已学 {summary['today_new']} 词，"
                                 f"目标 {goal}；词书剩余 {summary['new_left']} 词")
        self.card_review.button.setEnabled(summary["review_left"] > 0)
        self.card_review.setToolTip(f"已到期待复习 {summary['review_left']} 词")
        self.btn_spell_words.setEnabled(total > 0)
        self.btn_spell_sentences.setEnabled(total > 0)
        self.btn_spell_words.setToolTip("看中文拼英文，逐字母指出错在哪")
        self.btn_spell_sentences.setToolTip("看中文写完整英文句子，词级批改 + AI 讲解")

        self.today_card.today.setText(
            f"今日 {summary['today_total']} 词 · 新学 {summary['today_new']}")
        self.today_card.streak.setText(f"连续 {summary['streak']} 天")
        self.today_card.bar.set_fraction(summary["today_total"] / goal)

    # ------------------------------------------------------------ 弹窗
    def _open_settings(self) -> None:
        from wordmem.ui.views.dialogs import SettingsDialog

        dlg = SettingsDialog(self.ctx, self.window())
        dlg.exec()
        self.refresh()   # 弹窗内可能重置进度/改动配置，关闭后刷新首页数据
        self.settings_saved.emit()

    def _open_stats(self) -> None:
        from wordmem.ui.views.dialogs import StatsDialog

        StatsDialog(self.ctx, self.window()).exec()

    def _open_book_info(self) -> None:
        self.book_manage_requested.emit()

    def _open_word_list(self) -> None:
        self.word_list_requested.emit()
