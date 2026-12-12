# -*- coding: utf-8 -*-
"""背单词页：出题态（单词+音标）与作答态（释义+例句轮播），含判分调度。"""
from __future__ import annotations

import html
import re

from PySide6.QtCore import QThreadPool, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from wordmem.core.models import (
    GRADE_AGAIN,
    GRADE_GOOD,
    GRADE_HARD,
    StudySession,
)
from wordmem.ui import theme
from wordmem.ui.icons import icon
from wordmem.ui.insight import AIWorker, InsightPanel
from wordmem.ui.widgets import Card, Dots, IconButton, PillButton, SmoothBar

_WORD_FONT_SIZES = (28, 34, 40)
_MEANING_FONT_SIZES = (17, 20, 23)


def _bold_headword(sentence: str, word: str) -> str:
    """将例句中的目标词加粗显示（富文本）。"""
    escaped = html.escape(sentence)
    if not word:
        return escaped
    pattern = re.compile(rf"\b({re.escape(word)})\b", re.IGNORECASE)
    return pattern.sub(r"<b>\1</b>", escaped)


class StudyView(QWidget):
    """学习视图：同一布局在出题 / 作答 / 完成 三种状态间切换。"""

    back_requested = Signal()
    spell_requested = Signal()    # 完成页点击"开始拼写"

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.session: StudySession | None = None
        self._known_clicked = False      # 出题态点了"已认识"还是"不认识"
        self._answer_mode = False        # 是否处于作答态
        self._example_index = 0
        self._current_item = None
        self._insight_token = 0
        self._workers: set[AIWorker] = set()  # 防止 QRunnable 被回收导致信号丢失

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 2)
        lay.setSpacing(0)

        # ---- 顶部：返回 + 字号 ----
        header = QHBoxLayout()
        self.btn_back = IconButton("back", size=30, icon_size=16, tooltip="返回首页")
        self.btn_font = FontToggle()
        header.addWidget(self.btn_back)
        header.addStretch(1)
        header.addWidget(self.btn_font)
        lay.addLayout(header)
        lay.addSpacing(6)

        # ---- 单词区 ----
        self.word_label = QLabel("word")
        self.word_label.setStyleSheet(f"color:{theme.INK}; font-weight:600;")
        self.word_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay.addWidget(self.word_label)
        lay.addSpacing(8)

        phon_row = QHBoxLayout()
        phon_row.setSpacing(6)
        self.btn_speaker = IconButton("speaker", color="#41606d", size=28,
                                      icon_size=16, tooltip="朗读单词")
        self.phonetic = QLabel("")
        self.phonetic.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:14px;")
        phon_row.addWidget(self.btn_speaker)
        phon_row.addWidget(self.phonetic)
        phon_row.addStretch(1)
        lay.addLayout(phon_row)
        lay.addSpacing(10)

        # ---- 可滚动正文（释义 / 例句 / AI 精讲） ----
        self._spacer = QWidget()
        self._spacer.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        lay.addWidget(self._spacer)
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QScrollArea.NoFrame)
        self.detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.detail_scroll.setStyleSheet(
            "QScrollArea{background:transparent;border:none;}"
            "QScrollArea>QWidget>QWidget{background:transparent;}"
            "QScrollBar:vertical{background:transparent;width:6px;margin:0;}"
            "QScrollBar::handle:vertical{background:#c9d6da;border-radius:3px;"
            "min-height:24px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical"
            "{height:0;}")
        self.detail = QWidget()
        detail_lay = QVBoxLayout(self.detail)
        detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_lay.setSpacing(10)

        # 释义
        self.meaning_box = QVBoxLayout()
        self.meaning_box.setSpacing(6)
        detail_lay.addLayout(self.meaning_box)

        # 例句卡片（作答态显示）
        self.example_card = Card(alpha=150, radius=14)
        ex_lay = QVBoxLayout(self.example_card)
        ex_lay.setContentsMargins(18, 14, 14, 10)
        ex_lay.setSpacing(8)
        self.example_text = QLabel("")
        self.example_text.setWordWrap(True)
        self.example_text.setTextFormat(Qt.RichText)
        self.example_text.setStyleSheet(
            f"color:{theme.INK_DARK}; font-size:15px;")
        self.example_trans = QLabel("")
        self.example_trans.setWordWrap(True)
        self.example_trans.setStyleSheet("color:#5a6a72; font-size:14px;")
        nav = QHBoxLayout()
        self.dots = Dots()
        self.btn_prev = IconButton("back", color="#5a6a72", size=26, icon_size=13,
                                   tooltip="上一条例句")
        self.btn_next = IconButton("chevron", color="#5a6a72", size=26, icon_size=13,
                                   tooltip="下一条例句")
        nav.addWidget(self.dots)
        nav.addStretch(1)
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.btn_next)
        ex_lay.addWidget(self.example_text)
        ex_lay.addWidget(self.example_trans)
        ex_lay.addSpacing(4)
        ex_lay.addLayout(nav)
        detail_lay.addWidget(self.example_card)

        # AI 精讲（可折叠，作答后加载）
        self.insight = InsightPanel()
        self.insight.hide()
        self.insight.refresh_requested.connect(self._refresh_insight)
        detail_lay.addWidget(self.insight)
        detail_lay.addStretch(1)

        self.detail_scroll.setWidget(self.detail)
        lay.addWidget(self.detail_scroll, 1)

        # ---- 完成态 ----
        self.done_label = QLabel("本组完成")
        self.done_label.setAlignment(Qt.AlignCenter)
        self.done_label.setStyleSheet(
            f"color:{theme.INK}; font-size:24px; font-weight:600;")
        self.done_summary = QLabel("")
        self.done_summary.setAlignment(Qt.AlignCenter)
        self.done_summary.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:14px;")
        lay.addWidget(self.done_label)
        lay.addWidget(self.done_summary)

        # ---- 进度 ----
        self.progress_label = QLabel("0 / 0")
        self.progress_label.setAlignment(Qt.AlignCenter)
        self.progress_label.setStyleSheet(
            f"color:#5f7480; font-size:15px; font-weight:500;")
        lay.addWidget(self.progress_label)
        lay.addSpacing(4)
        self.bar = SmoothBar(fill_color="#f4edc9")
        lay.addWidget(self.bar)
        lay.addSpacing(10)

        # ---- 底部操作按钮 ----
        footer = QHBoxLayout()
        footer.setSpacing(16)
        self.btn_left = PillButton("不认识", "alert", theme.ORANGE)
        self.btn_right = PillButton("已认识", "check", theme.GREEN)
        footer.addWidget(self.btn_left, 1)
        footer.addWidget(self.btn_right, 1)
        lay.addLayout(footer)

        # ---- 信号 ----
        self.btn_back.clicked.connect(self.back_requested)
        self.btn_font.clicked.connect(self._cycle_font)
        self.btn_speaker.clicked.connect(self._pronounce)
        self.btn_left.clicked.connect(self._on_left)
        self.btn_right.clicked.connect(self._on_right)
        self.btn_prev.clicked.connect(lambda: self._switch_example(-1))
        self.btn_next.clicked.connect(lambda: self._switch_example(1))

        self.meaning_labels: list[QLabel] = []
        self._show_idle()

    # ================================================================ 状态
    def _show_idle(self) -> None:
        self.word_label.hide()
        self.btn_speaker.hide()
        self.phonetic.hide()
        self._set_meanings_visible(False)
        self.example_card.hide()
        self.insight.reset()
        self.done_label.hide()
        self.done_summary.hide()
        self.btn_left.hide()
        self.btn_right.hide()
        self.progress_label.hide()
        self.bar.hide()
        self.detail_scroll.hide()
        self._spacer.show()

    def _set_meanings_visible(self, visible: bool) -> None:
        for lb in self.meaning_labels:
            lb.setVisible(visible)

    def begin(self, session: StudySession) -> None:
        """开始一组新的学习会话。"""
        self.session = session
        self._show_question()

    # ------------------------------------------------------------ 出题态
    def _show_question(self) -> None:
        item = self.session.current()
        self._current_item = item
        self._answer_mode = False
        word = item.word

        self.done_label.hide()
        self.done_summary.hide()
        self._set_meanings_visible(False)
        self.example_card.hide()
        self.insight.reset()
        self.detail_scroll.hide()
        self._spacer.show()

        self.word_label.show()
        self.btn_speaker.show()
        self.phonetic.show()
        self.word_label.setText(word.text)
        self.phonetic.setText(word.phonetic)

        self.btn_left.setText("不认识")
        self.btn_left.setIcon(icon("alert", theme.ORANGE_ICON, 20))
        self.btn_right.setText("已认识")
        self.btn_right.setIcon(icon("check", theme.GREEN_ICON, 20))

        self._update_progress()
        self.btn_left.show()
        self.btn_right.show()
        self.progress_label.show()
        self.bar.show()

        if self.ctx.config.auto_pronounce:
            self._pronounce()

    def _update_progress(self) -> None:
        self.progress_label.setText(
            f"{self.session.position} / {self.session.total}")
        self.bar.set_fraction((self.session.position - 1) / max(1, self.session.total))

    # ------------------------------------------------------------ 作答态
    def _show_answer(self, known_clicked: bool) -> None:
        self._known_clicked = known_clicked
        self._answer_mode = True
        word = self._current_item.word

        # 释义
        for lb in self.meaning_labels:
            self.meaning_box.removeWidget(lb)
            lb.deleteLater()
        self.meaning_labels = []
        for m in word.meanings:
            lb = QLabel(m.label())
            lb.setStyleSheet(f"color:{theme.INK}; font-weight:500;")
            lb.setWordWrap(True)
            self.meaning_box.addWidget(lb)
            self.meaning_labels.append(lb)
        self._set_meanings_visible(True)

        # 例句
        self._example_index = 0
        self._render_example()
        self.example_card.setVisible(bool(word.examples))
        self._load_insight(word)
        self.detail_scroll.show()
        self._spacer.hide()
        self.detail_scroll.verticalScrollBar().setValue(0)

        # 按钮语义切换
        if known_clicked:
            self.btn_left.setText("记错了")
            self.btn_left.setIcon(icon("undo", theme.ORANGE_ICON, 20))
            self.btn_left.show()
        else:
            # "不认识"路径：只保留"下一词"一个按钮
            self.btn_left.hide()
        self.btn_right.setText("下一词")
        self.btn_right.setIcon(icon("arrow_right", theme.GREEN_ICON, 20))
        self._apply_font_scale()

    def _render_example(self) -> None:
        examples = self._current_item.word.examples
        if not examples:
            self.dots.set_state(1, 0)
            self.example_text.setText("")
            self.example_trans.setText("")
            return
        i = self._example_index
        ex = examples[i]
        self.example_text.setText(_bold_headword(ex.text, self._current_item.word.text))
        self.example_trans.setText(ex.translation)
        self.dots.set_state(len(examples), i)

    def _switch_example(self, delta: int) -> None:
        examples = self._current_item.word.examples
        if not examples:
            return
        self._example_index = (self._example_index + delta) % len(examples)
        self._render_example()

    # ================================================================ 交互
    def _on_left(self) -> None:
        if self.session is None:
            return
        if self.session.finished:          # 完成态下左键即"返回首页"
            self.back_requested.emit()
            return
        if not self._answer_mode:          # 出题态：不认识 -> 作答态
            self._show_answer(known_clicked=False)
            return
        # 作答态：仅"已认识 -> 记错了"会走到这里
        self._grade_and_advance(False)

    def _on_right(self) -> None:
        if self.session is None:
            return
        if self.session.finished:
            self.spell_requested.emit()   # 完成态：开始拼写
            return
        if not self._answer_mode:          # 出题态：已认识 -> 作答态
            self._show_answer(known_clicked=True)
            return
        # 作答态："下一词"：已认识来源判对，不认识来源判错
        self._grade_and_advance(self._known_clicked)

    def _grade_and_advance(self, passed: bool) -> None:
        item = self._current_item
        self.ctx.service.grade(self.session, item, self._quality(passed))
        self.session.index += 1
        if self.session.finished:
            self.ctx.service.complete_session(self.session)
            self._show_done()
        else:
            # 每次推进都保存快照，中途退出后可恢复本组
            self.ctx.service.save_session(self.session)
            self._show_question()

    def _quality(self, passed: bool) -> int:
        """将 UI 作答路径映射为 SM-2 质量分。"""
        if not passed:
            return GRADE_AGAIN              # 记错了 / 不认识直接下一词
        return GRADE_GOOD if self._known_clicked else GRADE_HARD

    # ------------------------------------------------------------ 完成态
    def _show_done(self) -> None:
        self.word_label.hide()
        self.btn_speaker.hide()
        self.phonetic.hide()
        self._set_meanings_visible(False)
        self.example_card.hide()
        self.insight.reset()
        self.btn_left.hide()
        self.btn_right.hide()
        self.progress_label.hide()
        self.bar.hide()
        self.detail_scroll.hide()
        self._spacer.show()

        mode = "复习" if self.session.mode == "review" else "学习"
        unique = self.session.passed + self.session.failed
        self.done_label.setText("本组完成！")
        self.done_summary.setText(
            f"本次{mode} {unique} 词 · "
            f"记住 {self.session.passed} · 需巩固 {self.session.failed}")
        self.done_label.show()
        self.done_summary.show()

        # 完成页提供"返回首页"与"开始拼写"两个入口
        self.btn_left.setText("返回首页")
        self.btn_left.setIcon(icon("back", theme.GREEN_ICON, 20))
        self.btn_right.setText("开始拼写")
        self.btn_right.setIcon(icon("check", theme.GREEN_ICON, 20))
        self.btn_left.show()
        self.btn_right.show()

    # ------------------------------------------------------------ AI 精讲
    def _word_payload(self, word) -> dict:
        return {
            "text": word.text,
            "phonetic": word.phonetic,
            "meanings": [{"pos": m.pos, "meaning": m.meaning}
                         for m in word.meanings],
        }

    def _load_insight(self, word, force: bool = False) -> None:
        ai = getattr(self.ctx, "ai", None)
        if not getattr(self.ctx.config, "ai_enabled", True) or ai is None:
            self.insight.reset()
            return
        self._insight_token += 1
        token = self._insight_token
        self.insight.show()
        if not ai.configured():
            self.insight.show_hint(
                "还没有配置 AI 精讲。点左上角 ⚙ → AI，填入接口地址、模型和 Key 后，"
                "这里会显示用法、例句与逐句解析。")
            return
        self.insight.begin_loading()
        if not force:
            cached = ai.cached(word.text)
            if cached:
                cached = dict(cached)
                cached["word"] = word.text
                cached["_cached"] = True
                self.insight.show_content(cached)
                return
        worker = AIWorker(ai, self._word_payload(word), force=force)
        self._workers.add(worker)
        worker.signals.ok.connect(
            lambda data, t=token, w=word.text, wk=worker:
            self._finish_insight(wk, t, w, data, None))
        worker.signals.fail.connect(
            lambda msg, t=token, w=word.text, wk=worker:
            self._finish_insight(wk, t, w, None, msg))
        QThreadPool.globalInstance().start(worker)

    def _finish_insight(self, worker, token: int, word: str,
                        data: dict | None, message: str | None) -> None:
        self._workers.discard(worker)
        if data is not None:
            self._insight_ok(token, word, data)
        else:
            self._insight_fail(token, word, message or "生成失败")

    def _insight_ok(self, token: int, word: str, data: dict) -> None:
        if token != self._insight_token:
            return
        if self._current_item is None or self._current_item.word.text != word:
            return
        data = dict(data)
        data["word"] = word
        ai = getattr(self.ctx, "ai", None)
        if ai is not None:
            ai.save_cache(word, data)
        self.insight.show_content(data)
        # AI 已给出更完整的例句与解析，收起静态例句，把空间让给精讲
        if data.get("sentence", {}).get("en"):
            self.example_card.hide()
        QTimer.singleShot(0, lambda: self.detail_scroll.verticalScrollBar().setValue(0))

    def _insight_fail(self, token: int, word: str, message: str) -> None:
        if token != self._insight_token:
            return
        if self._current_item is None or self._current_item.word.text != word:
            return
        self.insight.show_error(message)

    def _refresh_insight(self) -> None:
        if self._current_item is not None:
            self._load_insight(self._current_item.word, force=True)

    # ------------------------------------------------------------ 其它
    def _pronounce(self) -> None:
        if self._current_item is not None:
            self.ctx.speaker.speak(self._current_item.word.text)

    def _cycle_font(self) -> None:
        self.ctx.config.cycle_font()
        self.ctx.configs.save()
        self._apply_font_scale()

    def _apply_font_scale(self) -> None:
        level = self.ctx.config.font_level
        f = QFont()
        f.setPixelSize(_WORD_FONT_SIZES[level])
        f.setBold(True)
        self.word_label.setFont(f)
        mf = QFont()
        mf.setPixelSize(_MEANING_FONT_SIZES[level])
        for lb in self.meaning_labels:
            lb.setFont(mf)

    def showEvent(self, ev) -> None:  # noqa: N802
        self._apply_font_scale()
        super().showEvent(ev)


class FontToggle(IconButton):
    """Aa 字号切换按钮（复用图标按钮的悬停效果）。"""

    def __init__(self, parent=None) -> None:
        super().__init__("dot", color="#41606d", size=30, icon_size=0,
                         tooltip="切换单词字号", parent=parent)

    def paintEvent(self, ev) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.isDown() or self.isChecked():
            p.setBrush(QColor(47, 62, 70, 36))
        elif self.underMouse():
            p.setBrush(QColor(47, 62, 70, 20))
        else:
            p.setBrush(Qt.NoBrush)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(self.rect(), 8, 8)
        p.setPen(QColor("#41606d"))
        f = p.font()
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, "Aa")
