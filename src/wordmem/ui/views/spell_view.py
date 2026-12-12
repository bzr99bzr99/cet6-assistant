# -*- coding: utf-8 -*-
"""拼写练习页：中文释义出题，输入英文拼写，答错给出字母级纠正与例句。"""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from wordmem.core.models import StudySession, Word
from wordmem.core.spelling import is_correct, letter_diff, progressive_hint
from wordmem.ui import theme
from wordmem.ui.icons import icon
from wordmem.ui.widgets import IconButton, PillButton, SmoothBar

_COLOR_CORRECT = theme.GREEN
_COLOR_WRONG = "#c0392b"
_COLOR_HINT = theme.INK_SOFT

_POS_CN = {
    "n.": "名词", "vt.": "及物动词", "vi.": "不及物动词", "v.": "动词",
    "a.": "形容词", "ad.": "副词", "adv.": "副词", "prep.": "介词",
    "conj.": "连词", "pron.": "代词", "num.": "数词", "interj.": "感叹词",
    "aux.": "助动词", "pl.": "复数",
}


def _pos_text(word: Word) -> str:
    """释义前的词性缩写转成中文，避免把 a. 当成题目的一部分。"""
    seen: list[str] = []
    for meaning in word.meanings:
        text = _POS_CN.get(meaning.pos, meaning.pos)
        if text and text not in seen:
            seen.append(text)
    return " / ".join(seen)


def spell_words(session: StudySession) -> list[Word]:
    """会话内去重后的拼写单词列表（按首次出现顺序）。"""
    seen: set[int] = set()
    words: list[Word] = []
    for item in session.items:
        if item.word.id not in seen:
            seen.add(item.word.id)
            words.append(item.word)
    return words


def _esc(text: str) -> str:
    return html.escape(text or "")


class SpellInput(QLineEdit):
    """拼写输入框：回车提交校验，空格显示渐进提示。"""

    submit_requested = Signal()
    hint_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.IBeamCursor)
        self.setPlaceholderText("输入英文拼写后按回车校验 · 空格查看提示")

    def keyPressEvent(self, ev) -> None:  # noqa: N802
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.submit_requested.emit()
            return
        if ev.key() == Qt.Key_Space:
            self.hint_requested.emit()
            return
        super().keyPressEvent(ev)


class SpellView(QWidget):
    """单词拼写教学：答错不跳词，指出字母差异并给出例句，重写正确后继续。"""

    back_requested = Signal()

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.words: list[Word] = []
        self.index = 0
        self.correct_count = 0
        self.first_try_ok = 0
        self.missed = 0
        self._word_attempted = False
        self._wrong_attempts = 0
        self._hint_level = 0
        self._locked = False
        self._advance_ready = False
        self._feedback_timer: QTimer | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 2)
        lay.setSpacing(0)

        header = QHBoxLayout()
        self.btn_back = IconButton("back", size=30, icon_size=16, tooltip="返回首页")
        title = QLabel("拼写练习")
        title.setStyleSheet(f"color:{theme.INK}; font-size:16px; font-weight:600;")
        self.progress_label = QLabel("0 / 0")
        self.progress_label.setStyleSheet(
            "color:#5f7480; font-size:14px; font-weight:500;")
        header.addWidget(self.btn_back)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.progress_label)
        lay.addLayout(header)
        lay.addSpacing(12)

        self.meaning_label = QLabel("")
        self.meaning_label.setAlignment(Qt.AlignCenter)
        self.meaning_label.setWordWrap(True)
        self.meaning_label.setStyleSheet(
            f"color:{theme.INK_DARK}; font-size:23px; font-weight:600;")
        lay.addWidget(self.meaning_label)
        lay.addSpacing(4)

        phon_row = QHBoxLayout()
        phon_row.setSpacing(6)
        self.btn_speaker = IconButton("speaker", color="#41606d", size=28,
                                      icon_size=16, tooltip="朗读单词")
        self.phonetic = QLabel("")
        self.phonetic.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:15px;")
        phon_row.addStretch(1)
        phon_row.addWidget(self.btn_speaker)
        phon_row.addWidget(self.phonetic)
        phon_row.addStretch(1)
        lay.addLayout(phon_row)
        lay.addSpacing(14)

        self.input_edit = SpellInput()
        self.input_edit.setFixedHeight(44)
        self.input_edit.setAlignment(Qt.AlignCenter)
        self.input_edit.setStyleSheet(
            f"QLineEdit {{ background: rgba(255,255,255,185);"
            f" border:1px solid #d6dee2; border-radius:22px;"
            f" padding:0 18px; font-size:18px; color:{theme.INK_DARK}; }}"
            f"QLineEdit:focus {{ border:2px solid {theme.GREEN}; }}")
        lay.addWidget(self.input_edit)
        lay.addSpacing(6)

        self.feedback_label = QLabel("")
        self.feedback_label.setAlignment(Qt.AlignCenter)
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setFixedHeight(124)
        self.feedback_label.setStyleSheet(
            f"color:{theme.INK_SOFT}; font-size:13px;")
        lay.addWidget(self.feedback_label)

        self.btn_skip = PillButton("先跳过这个词", "back", theme.INK_SOFT)
        self.btn_skip.setFixedHeight(34)
        self.btn_skip.hide()
        lay.addWidget(self.btn_skip)

        # ---- 完成态 ----
        self.done_label = QLabel("拼写完成！")
        self.done_label.setAlignment(Qt.AlignCenter)
        self.done_label.setStyleSheet(
            f"color:{theme.INK}; font-size:24px; font-weight:600;")
        self.done_summary = QLabel("")
        self.done_summary.setAlignment(Qt.AlignCenter)
        self.done_summary.setWordWrap(True)
        self.done_summary.setStyleSheet(f"color:{theme.INK_SOFT}; font-size:14px;")
        lay.addWidget(self.done_label)
        lay.addWidget(self.done_summary)

        lay.addStretch(1)

        self.bar = SmoothBar(fill_color="#b7d8c8")
        lay.addWidget(self.bar)
        lay.addSpacing(10)

        footer = QHBoxLayout()
        self.btn_finish = PillButton("结束拼写", "back", theme.GREEN)
        footer.addWidget(self.btn_finish, 1)
        lay.addLayout(footer)

        self.btn_back.clicked.connect(self.back_requested)
        self.btn_finish.clicked.connect(self.back_requested)
        self.btn_speaker.clicked.connect(self._pronounce)
        self.btn_skip.clicked.connect(self._skip)
        self.input_edit.submit_requested.connect(self._submit)
        self.input_edit.hint_requested.connect(self._show_hint)

        self._show_idle()

    # ================================================================ 状态
    def _show_idle(self) -> None:
        self.meaning_label.hide()
        self.btn_speaker.hide()
        self.phonetic.hide()
        self.input_edit.hide()
        self.feedback_label.hide()
        self.progress_label.hide()
        self.bar.hide()
        self.btn_finish.hide()
        self.btn_skip.hide()
        self.done_label.hide()
        self.done_summary.hide()

    def begin(self, session: StudySession) -> None:
        """以本次会话去重后的单词开始拼写练习。"""
        self.begin_words(spell_words(session))

    def begin_words(self, words: list[Word]) -> None:
        """从首页/托盘的随机词池开始拼写练习。"""
        seen: set[int] = set()
        self.words = []
        for word in words:
            if word.id not in seen:
                seen.add(word.id)
                self.words.append(word)
        self.index = 0
        self.correct_count = 0
        self.first_try_ok = 0
        self.missed = 0
        self._clear_timer()
        if not self.words:
            self._show_done()
            return
        self._show_idle()
        self._load_word()

    def _load_word(self) -> None:
        word = self.words[self.index]
        self._word_attempted = False
        self._wrong_attempts = 0
        self._hint_level = 0
        self._locked = False
        self._advance_ready = False
        self.btn_skip.hide()
        self.input_edit.setReadOnly(False)

        self.done_label.hide()
        self.done_summary.hide()
        self.meaning_label.show()
        self.btn_speaker.show()
        self.phonetic.show()
        self.input_edit.show()
        self.feedback_label.show()
        self.progress_label.show()
        self.bar.show()
        self.btn_finish.setText("结束拼写")
        self.btn_finish.setIcon(icon("back", theme.GREEN_ICON, 20))
        self.btn_finish.show()

        self.meaning_label.setText("；".join(m.meaning for m in word.meanings))
        pos = _pos_text(word)
        self.phonetic.setText(f"{pos} · {word.phonetic}".strip() if pos else word.phonetic)
        self.progress_label.setText(f"{self.index + 1} / {len(self.words)}")
        self.bar.set_fraction(self.index / max(1, len(self.words)))
        self.input_edit.clear()
        self._clear_feedback()
        self._show_prompt_hint()
        self.input_edit.setFocus()

        if self.ctx.config.auto_pronounce:
            self._pronounce()

    # ================================================================ 交互
    def _submit(self) -> None:
        if not self.words or self.index >= len(self.words):
            return
        if self._locked:
            if self._advance_ready:
                self._advance_ready = False
                self._next()
            return
        text = self.input_edit.text().strip()
        if not text:
            return
        word = self.words[self.index]
        if is_correct(word.text, text):
            if self._word_attempted:
                self.missed += 1
            else:
                self.first_try_ok += 1
            self.correct_count += 1
            self._locked = True
            self._advance_ready = True
            self.input_edit.setReadOnly(True)
            self.btn_skip.hide()
            self._set_feedback(self._correct_html(word), "#1f6b47", 0, None)
        else:
            self._word_attempted = True
            self._wrong_attempts += 1
            self._render_wrong(word, text)
            self.input_edit.clear()
            self.input_edit.setFocus()
            if self._wrong_attempts >= 2:
                self.btn_skip.show()

    def _show_hint(self) -> None:
        if self._locked or not self.words or self.index >= len(self.words):
            return
        self._word_attempted = True
        self._hint_level = min(2, self._hint_level + 1)
        word = self.words[self.index]
        hint = progressive_hint(word.text, self._hint_level)
        if self._hint_level >= 2:
            text = f'完整拼写：<b>{_esc(hint)}</b>'
        else:
            text = f"提示：{_esc(hint)}"
        self._set_feedback(
            f'<span style="color:{_COLOR_HINT}; font-size:17px;">{text}</span>',
            _COLOR_HINT,
            0,
            None,
        )
        self.input_edit.setFocus()

    def _skip(self) -> None:
        if self._locked or not self.words:
            return
        self.missed += 1
        self.btn_skip.hide()
        self._next()

    def _correct_html(self, word: Word) -> str:
        """答对后仍把词义和例句留在眼前，完成一次“拼写 + 用法”闭环。"""
        phonetic = f" /{_esc(word.phonetic)}/" if word.phonetic else ""
        meanings = "；".join(m.label() for m in word.meanings[:2])
        example = ""
        if word.examples:
            ex = word.examples[0]
            example = (
                f'<div style="font-size:13px; color:#41606d; margin-top:3px;">'
                f"例：{_esc(ex.text)}<br>"
                f'<span style="color:#6b7f8a;">{_esc(ex.translation)}</span></div>'
            )
        meaning_line = (
            f'<div style="font-size:13px; color:#41606d; margin-top:2px;">'
            f"{_esc(meanings)}</div>" if meanings else ""
        )
        return (
            '<div style="text-align:center; line-height:1.4;">'
            f'<div style="color:{_COLOR_CORRECT}; font-size:19px;'
            f' font-weight:600;">✓ 拼写正确：{_esc(word.text)}{phonetic}</div>'
            f"{meaning_line}{example}"
            '<div style="color:#6b7f8a; font-size:12px; margin-top:5px;">'
            "按回车进入下一个</div></div>"
        )

    def _render_wrong(self, word: Word, attempt: str) -> None:
        diff = letter_diff(word.text, attempt)
        example = ""
        if word.examples:
            ex = word.examples[0]
            example = (
                f'<div style="font-size:13px; color:#41606d; margin-top:3px;">'
                f"例：{_esc(ex.text)}<br>"
                f'<span style="color:#6b7f8a;">{_esc(ex.translation)}</span></div>'
            )
        retry = (
            '<div style="font-size:13px; color:#5f7480; margin-top:2px;">'
            "再写一遍正确拼写后继续。</div>"
        )
        self._set_feedback(
            '<div style="text-align:center; line-height:1.4;">'
            f'<div style="font-size:19px; font-weight:700; color:{_COLOR_WRONG};">'
            f"正确拼写：{_esc(word.text)}</div>"
            f'<div style="font-size:15px; margin-top:3px;">字母对照：'
            f"{diff.target_html}</div>"
            f'<div style="font-size:13px; color:#8a5a4a; margin-top:2px;">'
            f"{_esc(diff.message)}</div>"
            f"{example}{retry}</div>",
            _COLOR_WRONG,
            0,
            None,
        )

    def _show_prompt_hint(self) -> None:
        self._set_feedback(
            f'<span style="color:{_COLOR_HINT}; font-size:13px;">'
            "输入后按回车校验 · 不会可空格提示</span>",
            _COLOR_HINT,
            0,
            None,
        )

    def _next(self) -> None:
        self.index += 1
        if self.index < len(self.words):
            self._load_word()
        else:
            self._show_done()

    def _pronounce(self) -> None:
        if self.words and 0 <= self.index < len(self.words):
            self.ctx.speaker.speak(self.words[self.index].text)

    # ------------------------------------------------------------ 反馈
    def _set_feedback(self, text: str, color: str, ms: int, on_done) -> None:
        self._clear_timer()
        self.feedback_label.setStyleSheet(
            f"color:{color}; font-size:13px; background:transparent;")
        self.feedback_label.setText(text)
        if ms <= 0:
            return
        self._feedback_timer = QTimer(self)
        self._feedback_timer.setSingleShot(True)
        self._feedback_timer.timeout.connect(
            lambda: self._finish_feedback(on_done))
        self._feedback_timer.start(ms)

    def _finish_feedback(self, on_done) -> None:
        self._feedback_timer = None
        if on_done is not None:
            on_done()

    def _clear_timer(self) -> None:
        if self._feedback_timer is not None:
            self._feedback_timer.stop()
            self._feedback_timer.deleteLater()
            self._feedback_timer = None

    def _clear_feedback(self) -> None:
        self._clear_timer()
        self.feedback_label.clear()

    # ------------------------------------------------------------ 完成态
    def _show_done(self) -> None:
        self._clear_timer()
        self._locked = True
        self.meaning_label.hide()
        self.btn_speaker.hide()
        self.phonetic.hide()
        self.input_edit.hide()
        self.feedback_label.hide()
        self.progress_label.hide()
        self.bar.hide()
        self.btn_skip.hide()

        total = len(self.words)
        if total == 0:
            self.done_label.setText("暂无单词")
            self.done_summary.setText("当前词书没有可用于拼写的单词。")
        else:
            self.done_label.setText("拼写完成！")
            self.done_summary.setText(
                f"共拼写 {total} 词 · 一次拼对 {self.first_try_ok} · "
                f"需重试 {self.missed}")
        self.done_label.show()
        self.done_summary.show()
        self.btn_finish.setText("返回首页")
        self.btn_finish.setIcon(icon("back", theme.GREEN_ICON, 20))
        self.btn_finish.show()

    # ================================================================ 其它
    def showEvent(self, ev) -> None:  # noqa: N802
        if self.words and self.index < len(self.words) and not self._locked:
            self.input_edit.setFocus()
        super().showEvent(ev)