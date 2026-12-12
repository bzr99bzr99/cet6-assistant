# -*- coding: utf-8 -*-
"""句子拼写 / 中译英练习：中文提示，写英文，词级批改 + 可选 AI 讲解。"""
from __future__ import annotations

import html

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from wordmem.core.ai_client import AIError
from wordmem.core.sentence_bank import SentenceBank, SentencePrompt
from wordmem.core.sentence_check import (
    SentenceResult,
    describe_structure,
    diff_summary,
    score_sentence,
    sentence_cache_key,
)
from wordmem.ui import theme
from wordmem.ui.icons import icon
from wordmem.ui.widgets import IconButton, PillButton, SmoothBar

_POS_CN = {
    "n.": "名词", "vt.": "及物动词", "vi.": "不及物动词", "v.": "动词",
    "a.": "形容词", "ad.": "副词", "adv.": "副词", "prep.": "介词",
    "conj.": "连词", "pron.": "代词", "num.": "数词", "interj.": "感叹词",
    "aux.": "助动词", "pl.": "复数",
}


class _CoachSignals(QObject):
    ok = Signal(object)
    fail = Signal(str)


class SentenceCoachWorker(QRunnable):
    """在线程池里请求 AI 句子讲解；只做 HTTP，缓存回主线程写。"""

    def __init__(self, service, prompt: SentencePrompt, answer: str,
                 diff: str) -> None:
        super().__init__()
        self.service = service
        self.prompt = prompt
        self.answer = answer
        self.diff = diff
        self.signals = _CoachSignals()

    def run(self) -> None:  # noqa: D401
        try:
            data = self.service.generate_sentence_remote(
                self.prompt, self.answer, self.diff
            )
            self.signals.ok.emit(data)
        except AIError as exc:
            self.signals.fail.emit(exc.message)
        except Exception as exc:  # pragma: no cover - 兜底
            self.signals.fail.emit(f"AI 讲解失败：{exc}")


class SentenceInput(QPlainTextEdit):
    """Enter 提交，Shift+Enter 换行。"""

    submit_requested = Signal()

    def keyPressEvent(self, ev) -> None:  # noqa: N802
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            if ev.modifiers() & Qt.ShiftModifier:
                super().keyPressEvent(ev)
            else:
                self.submit_requested.emit()
            return
        super().keyPressEvent(ev)


def _esc(text: str) -> str:
    return html.escape(text or "")


class SentenceSpellView(QWidget):
    """中译英句子练习页。每轮 8 句，本地即时批改，AI 讲解异步增强。"""

    back_requested = Signal()

    def __init__(self, ctx, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.bank = SentenceBank(ctx.repo)
        self.prompts: list[SentencePrompt] = []
        self.index = 0
        self.scores: list[int] = []
        self.first_exact = 0
        self.fixed = 0
        self.hints_used = 0
        self.revealed = 0
        self.skipped = 0
        self._first_done = False
        self._first_score: int | None = None
        self._mode = "answering"
        self._last_result: SentenceResult | None = None
        self._last_answer = ""
        self._recent: set[str] = set()
        self._ai_token = 0
        self._local_html = ""
        self._ai_html = ""
        self._coach_worker = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 2)
        lay.setSpacing(0)

        header = QHBoxLayout()
        self.btn_back = IconButton("back", size=30, icon_size=16, tooltip="返回首页")
        title = QLabel("句子拼写")
        title.setStyleSheet(f"color:{theme.INK}; font-size:16px; font-weight:600;")
        self.progress_label = QLabel("0 / 0")
        self.progress_label.setStyleSheet(
            "color:#5f7480; font-size:13px; font-weight:500;")
        self.score_label = QLabel("—")
        self.score_label.setStyleSheet(
            "color:#2a7a57; font-size:13px; font-weight:600;")
        header.addWidget(self.btn_back)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.progress_label)
        header.addSpacing(8)
        header.addWidget(self.score_label)
        lay.addLayout(header)
        lay.addSpacing(8)

        self.prompt_label = QLabel("")
        self.prompt_label.setAlignment(Qt.AlignCenter)
        self.prompt_label.setWordWrap(True)
        self.prompt_label.setMinimumHeight(66)
        self.prompt_label.setStyleSheet(
            f"color:{theme.INK_DARK}; font-size:17px; font-weight:600;"
            "background:rgba(255,255,255,150); border-radius:10px; padding:10px;")
        lay.addWidget(self.prompt_label)

        self.hint_label = QLabel("")
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet(
            f"color:{theme.INK_SOFT}; font-size:12px; padding:2px 4px;")
        lay.addWidget(self.hint_label)

        self.input_edit = SentenceInput()
        self.input_edit.setPlaceholderText(
            "先定主语，再选谓语/时态，补完句子 · Enter 提交 · Shift+Enter 换行")
        self.input_edit.setFixedHeight(78)
        self.input_edit.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.input_edit.setStyleSheet(
            "QPlainTextEdit { background:rgba(255,255,255,185);"
            " border:1px solid #d6dee2; border-radius:10px;"
            " padding:8px 10px; font-size:14px; color:#20323b; }"
            "QPlainTextEdit:focus { border:2px solid #3fa26b; }")
        lay.addWidget(self.input_edit)
        lay.addSpacing(4)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.btn_submit = PillButton("提交", "check", theme.GREEN)
        self.btn_hint = PillButton("提示", "bulb", theme.INK_SOFT)
        self.btn_reveal = PillButton("看答案", "eye", theme.INK_SOFT)
        self.btn_retry = PillButton("再写一次", "refresh", theme.INK_SOFT)
        self.btn_next = PillButton("下一句", "arrow_right", theme.GREEN)
        self.btn_speak = IconButton("speaker", color="#41606d", size=32,
                                    icon_size=16, tooltip="朗读参考句")
        for b in (self.btn_submit, self.btn_hint, self.btn_reveal,
                  self.btn_retry, self.btn_next):
            b.setFixedHeight(38)
            actions.addWidget(b, 1)
        actions.addWidget(self.btn_speak, 0)
        lay.addLayout(actions)
        lay.addSpacing(4)

        self.result_view = QTextBrowser()
        self.result_view.setOpenExternalLinks(False)
        self.result_view.setFixedHeight(154)
        self.result_view.setStyleSheet(
            "QTextBrowser { background:rgba(255,255,255,115);"
            " border:1px solid rgba(120,145,155,60); border-radius:10px;"
            " padding:6px 8px; color:#20323b; font-size:13px; }")
        lay.addWidget(self.result_view, 1)

        lay.addSpacing(4)
        self.bar = SmoothBar(fill_color="#b7d8c8")
        lay.addWidget(self.bar)
        lay.addSpacing(6)

        footer = QHBoxLayout()
        self.btn_again = PillButton("再来一组", "refresh", theme.GREEN)
        self.btn_again.hide()
        self.btn_finish = PillButton("结束练习", "back", theme.INK_SOFT)
        footer.addWidget(self.btn_again, 1)
        footer.addWidget(self.btn_finish, 1)
        lay.addLayout(footer)

        self.btn_back.clicked.connect(self.back_requested)
        self.btn_finish.clicked.connect(self.back_requested)
        self.btn_again.clicked.connect(self.begin)
        self.btn_submit.clicked.connect(self._submit)
        self.btn_hint.clicked.connect(self._hint)
        self.btn_reveal.clicked.connect(self._reveal)
        self.btn_retry.clicked.connect(self._retry)
        self.btn_next.clicked.connect(self._next)
        self.btn_speak.clicked.connect(self._speak)
        self.input_edit.submit_requested.connect(self._submit)

        self._show_empty("准备开始…")

    # ================================================================ 题目
    def begin(self) -> None:
        self.prompts = self.bank.pick(8, self._recent)
        self.index = 0
        self.scores = []
        self.first_exact = 0
        self.fixed = 0
        self.hints_used = 0
        self.revealed = 0
        self.skipped = 0
        self._first_done = False
        self._first_score = None
        self._ai_token += 1
        self._coach_worker = None
        self._ai_html = ""
        if not self.prompts:
            self._show_empty("当前词书没有可用整句例句")
            return
        self._recent |= {p.key for p in self.prompts}
        if len(self._recent) > 120:
            self._recent = {p.key for p in self.prompts}
        self._load_prompt()

    def _load_prompt(self) -> None:
        prompt = self.prompts[self.index]
        self._first_done = False
        self._first_score = None
        self._last_result = None
        self._last_answer = ""
        self._mode = "answering"
        self._ai_token += 1
        self._ai_html = ""
        self._coach_worker = None

        self.prompt_label.show()
        self.hint_label.show()
        self.input_edit.show()
        self.result_view.show()
        self.bar.show()
        self.btn_finish.show()
        self.btn_again.hide()
        self.btn_finish.setText("结束练习")
        self.btn_finish.setIcon(icon("back", theme.INK_SOFT, 20))

        self.prompt_label.setText(prompt.zh)
        phonetic = f" /{prompt.phonetic}/" if prompt.phonetic else ""
        self.hint_label.setText(
            f"第 {self.index + 1} / {len(self.prompts)} 句 · "
            f"关联单词：{prompt.word}{phonetic}")
        self.progress_label.setText(f"{self.index + 1} / {len(self.prompts)}")
        self.score_label.setText("—")
        self.bar.set_fraction(self.index / max(1, len(self.prompts)))
        self.input_edit.clear()
        self.input_edit.setFocus()
        self._local_html = (
            '<div style="color:#6b7f8a; font-size:12px;">'
            "先自己写一遍。提交后会给词级批改；卡住可以点“提示”。</div>"
        )
        self._render_result()
        self._refresh_actions()

    # ================================================================ 判分
    def _submit(self) -> None:
        if not self.prompts or self.index >= len(self.prompts):
            return
        if self._mode not in ("answering", "retrying"):
            return
        answer = self.input_edit.toPlainText().strip()
        if not answer:
            self.result_view.setHtml(
                '<div style="color:#c0392b;">先写出英文句子，再提交。</div>')
            self.input_edit.setFocus()
            return
        prompt = self.prompts[self.index]
        result = score_sentence(prompt.en, answer)
        self._last_result = result
        self._last_answer = answer

        if self._mode == "retrying":
            if result.exact:
                self.fixed += 1
            self._render_result(result, retry=True)
            self._mode = "submitted"
            self.score_label.setText(f"订正 {result.score} 分")
            self._refresh_actions()
            self._start_ai(prompt, answer, result)
            return

        self._first_done = True
        self._first_score = result.score
        self.scores.append(result.score)
        if result.exact:
            self.first_exact += 1
        self._render_result(result)
        self._mode = "submitted"
        self.score_label.setText(f"{result.score} 分")
        self.bar.set_fraction((self.index + 1) / max(1, len(self.prompts)))
        self._refresh_actions()
        self._start_ai(prompt, answer, result)

    def _hint(self) -> None:
        if not self.prompts or self.index >= len(self.prompts):
            return
        if self._mode not in ("answering", "retrying"):
            return
        self.hints_used += 1
        prompt = self.prompts[self.index]
        words = prompt.en.split()
        if self.hints_used == 1:
            head = " ".join(words[:3])
            self.hint_label.setText(
                f"提示：{head} …（共 {len(words)} 词）· 关联词：{prompt.word}")
        elif self.hints_used == 2:
            self.hint_label.setText(f"提示：首词 {words[0]}，共 {len(words)} 词")
        else:
            self.hint_label.setText(f"参考句：{prompt.en}")

    def _reveal(self) -> None:
        if not self.prompts or self.index >= len(self.prompts):
            return
        if self._mode != "answering":
            return
        prompt = self.prompts[self.index]
        self.revealed += 1
        self._first_done = True
        self._first_score = None
        self._mode = "revealed"
        self.score_label.setText("已看答案")
        self._local_html = self._answer_html(prompt, None, revealed=True)
        self._ai_html = ""
        self._render_result()
        self._refresh_actions()

    def _retry(self) -> None:
        if not self.prompts:
            return
        prompt = self.prompts[self.index]
        self._mode = "retrying"
        self.score_label.setText("重写中")
        self.input_edit.clear()
        self.input_edit.setFocus()
        last = self._first_score
        tip = f"上次 {last} 分。" if last is not None else "先别看参考，重写一遍。"
        self._local_html = (
            f'<div style="color:#41606d; font-size:13px;">{tip}'
            "参考句已收起，写出你记得的版本再提交。</div>"
        )
        self._ai_html = ""
        self._ai_token += 1
        self._render_result()
        self._refresh_actions()
        # 把中文提示留在上方，供重新组织句子。
        self.prompt_label.setText(prompt.zh)

    def _next(self) -> None:
        if not self.prompts:
            return
        if self._mode == "answering":
            self.skipped += 1
        self.index += 1
        if self.index < len(self.prompts):
            self._load_prompt()
        else:
            self._show_done()

    def _speak(self) -> None:
        if self.prompts and self.index < len(self.prompts):
            self.ctx.speaker.speak(self.prompts[self.index].en)

    # ================================================================ 渲染
    def _answer_html(self, prompt: SentencePrompt,
                     result: SentenceResult | None,
                     revealed: bool = False) -> str:
        body = [
            '<div style="font-size:13px; line-height:1.55;">',
            f'<div style="color:#2a7a57; font-weight:600;">参考句</div>',
            f'<div style="color:#20323b; font-size:14px;">{_esc(prompt.en)}</div>',
            f'<div style="color:#5f7480; margin-top:2px;">{_esc(prompt.zh)}</div>',
            self._keyword_html(prompt),
            self._structure_html(prompt.en),
        ]
        if result is not None:
            body.extend(self._diff_html(result))
        elif revealed:
            body.append(
                '<div style="color:#6b7f8a; margin-top:4px;">'
                "先对照参考句的结构，再点“再写一次”不看答案重写。</div>")
        body.append("</div>")
        return "".join(body)

    def _structure_html(self, sentence: str) -> str:
        label, chunks, tip = describe_structure(sentence)
        body = (
            f'<div style="margin-top:5px; color:#2a7a57; font-size:12px;">'
            f"参考结构：{_esc(label)}</div>"
        )
        if tip:
            body += (
                f'<div style="margin-top:2px; color:#6b7f8a; font-size:11px;">'
                f"写法：{_esc(tip)}</div>"
            )
        if chunks:
            body += (
                f'<div style="margin-top:2px; color:#41606d; font-size:12px;">'
                f"拆开看：{_esc(chunks)}</div>"
            )
        return body

    def _keyword_html(self, prompt: SentencePrompt) -> str:
        try:
            word = self.ctx.repo.get_word(prompt.word_id)
        except Exception:
            word = None
        meanings = ""
        if word is not None and word.meanings:
            meanings = "；".join(
                f"{_POS_CN.get(m.pos, m.pos)}：{m.meaning}".strip("：")
                for m in word.meanings[:2]
            )
        phonetic = f" /{prompt.phonetic}/" if prompt.phonetic else ""
        suffix = f" · {_esc(meanings)}" if meanings else ""
        return (
            f'<div style="color:#41606d; font-size:12px; margin-top:3px;">'
            f"关联词：{_esc(prompt.word)}{_esc(phonetic)}{suffix}</div>")

    def _diff_html(self, result: SentenceResult) -> list[str]:
        pieces = [
            f'<div style="margin-top:4px; color:{theme.INK_SOFT}; font-size:12px;">'
            f"词级批改：{result.score} 分 · {_esc(result.note)}</div>"
        ]
        if result.exact:
            pieces.append(
                '<div style="color:#2a7a57; margin-top:2px;">完全正确，'
                "可以直接进入下一句。</div>")
            return pieces
        if result.missing:
            pieces.append(
                '<div style="color:#c0392b; margin-top:2px;">漏写：'
                + _esc(", ".join(result.missing[:12])) + "</div>")
        if result.extra:
            pieces.append(
                '<div style="color:#8a6d3b; margin-top:1px;">多写：'
                + _esc(", ".join(result.extra[:12])) + "</div>")
        if result.wrong:
            pairs = "；".join(
                f"{_esc(a)} → {_esc(b)}" for a, b in result.wrong[:8])
            pieces.append(
                f'<div style="color:#c0392b; margin-top:1px;">替换：{pairs}</div>')
        pieces.append(
            f'<div style="color:#6b7f8a; margin-top:3px;">参考句词级标记：'
            f"{result.diff_html}</div>")
        return pieces

    def _render_result(self, result: SentenceResult | None = None,
                       retry: bool = False) -> None:
        if result is not None:
            prompt = self.prompts[self.index]
            head = (
                f'<div style="color:#2a7a57; font-weight:600; font-size:13px;">'
                f"{'订正后 ' if retry else ''}{result.score} / 100</div>"
            )
            if retry and result.exact:
                head = ('<div style="color:#2a7a57; font-weight:600; '
                        'font-size:13px;">订正正确！</div>')
            local = [head, self._answer_html(prompt, result)]
            self._local_html = "".join(local)
        self._render_combined()

    def _render_combined(self) -> None:
        self.result_view.setHtml(self._local_html + self._ai_html)
        self.result_view.verticalScrollBar().setValue(0)

    # ================================================================ AI
    def _start_ai(self, prompt: SentencePrompt, answer: str,
                  result: SentenceResult) -> None:
        if not getattr(self.ctx.config, "ai_enabled", False):
            return
        service = self.ctx.ai
        if service is None or not service.configured():
            self._ai_html = (
                '<div style="color:#8a9aa2; font-size:12px; margin-top:6px;">'
                "配置 AI 后，这里会讲解句子骨架、中英对应和易错点。</div>")
            self._render_combined()
            return
        key = sentence_cache_key(prompt.en, answer)
        hit = service.sentence_cached(key)
        if hit:
            self._ai_html = self._render_ai(hit)
            self._render_combined()
            return
        self._ai_token += 1
        token = self._ai_token
        self._ai_html = (
            '<div style="color:#6b7f8a; font-size:12px; margin-top:6px;">'
            "AI 正在讲解这句……</div>")
        self._render_combined()
        worker = SentenceCoachWorker(
            service, prompt, answer, diff_summary(result))
        self._coach_worker = worker
        worker.signals.ok.connect(
            lambda data, t=token, k=key: self._on_ai_ok(t, k, data))
        worker.signals.fail.connect(
            lambda msg, t=token: self._on_ai_fail(t, msg))
        QThreadPool.globalInstance().start(worker)

    def _on_ai_ok(self, token: int, key: str, data: dict) -> None:
        if token != self._ai_token:
            return
        if self.ctx.ai is not None:
            try:
                self.ctx.ai.save_sentence_cache(key, data)
            except Exception:
                pass
        self._ai_html = self._render_ai(data)
        self._render_combined()

    def _on_ai_fail(self, token: int, message: str) -> None:
        if token != self._ai_token:
            return
        self._ai_html = (
            f'<div style="color:#8a6d3b; font-size:12px; margin-top:6px;">'
            f"AI 讲解暂不可用：{_esc(message)}</div>")
        self._render_combined()

    def _render_ai(self, data: dict) -> str:
        parts = ['<div style="margin-top:8px; border-top:1px solid #d8e0e3;'
                 ' padding-top:6px;">',
                 '<div style="color:#2a7a57; font-weight:600; font-size:13px;">'
                 "AI 讲解</div>"]
        verdict = data.get("verdict") or ""
        structure = data.get("structure") or ""
        if verdict:
            parts.append(f'<div style="margin-top:2px;">{_esc(verdict)}</div>')
        if structure:
            parts.append(
                f'<div style="margin-top:3px; color:#41606d;">句子骨架：'
                f"{_esc(structure)}</div>")
        mapping = data.get("mapping") or []
        if mapping:
            parts.append('<div style="margin-top:4px; color:#41606d;">中英对应：</div>')
            for item in mapping[:5]:
                parts.append(
                    f'<div style="margin-left:8px; color:#20323b;">'
                    f"{_esc(item.get('zh'))} → {_esc(item.get('en'))}</div>")
        mistakes = data.get("mistakes") or []
        if mistakes:
            parts.append('<div style="margin-top:4px; color:#c0392b;">易错点：</div>')
            for item in mistakes[:3]:
                your = item.get("your") or "（未写）"
                better = item.get("better") or ""
                why = item.get("why") or ""
                parts.append(
                    f'<div style="margin-left:8px; color:#20323b;">'
                    f"你的：{_esc(your)}"
                    + (f"；更好：{_esc(better)}" if better else "")
                    + (f"；{_esc(why)}" if why else "") + "</div>")
        variants = data.get("variants") or []
        if variants:
            parts.append('<div style="margin-top:4px; color:#41606d;">可替换表达：</div>')
            for item in variants[:2]:
                note = item.get("note") or ""
                parts.append(
                    f'<div style="margin-left:8px; color:#20323b;">'
                    f"{_esc(item.get('en'))}"
                    + (f"（{_esc(note)}）" if note else "") + "</div>")
        tip = data.get("tip") or ""
        if tip:
            parts.append(
                f'<div style="margin-top:4px; color:#2a7a57;">迁移点：'
                f"{_esc(tip)}</div>")
        parts.append("</div>")
        return "".join(parts)

    # ================================================================ 状态
    def _refresh_actions(self) -> None:
        mode = self._mode
        self.btn_submit.setVisible(mode in ("answering", "retrying"))
        self.btn_hint.setVisible(mode in ("answering", "retrying"))
        self.btn_reveal.setVisible(mode == "answering")
        self.btn_retry.setVisible(mode in ("submitted", "revealed"))
        self.btn_next.setVisible(mode in ("submitted", "revealed", "retrying"))
        self.btn_speak.setVisible(mode in ("submitted", "revealed"))
        self.btn_submit.setText("提交" if mode == "answering" else "提交订正")
        self.btn_retry.setEnabled(mode in ("submitted", "revealed"))
        self.input_edit.setReadOnly(mode not in ("answering", "retrying"))
        self.input_edit.setFocus() if mode in ("answering", "retrying") else None

    def _show_empty(self, message: str) -> None:
        self._mode = "done"
        self.prompts = []
        self.prompt_label.setText(message)
        self.hint_label.setText("可以换一本含整句例句的词书，或先做单词拼写。")
        for w in (self.input_edit, self.result_view, self.bar,
                  self.btn_submit, self.btn_hint, self.btn_reveal,
                  self.btn_retry, self.btn_next, self.btn_speak):
            w.hide()
        self.progress_label.setText("0 / 0")
        self.score_label.setText("—")
        self.btn_finish.show()
        self.btn_finish.setText("返回首页")
        self.btn_finish.setIcon(icon("back", theme.INK_SOFT, 20))
        self.btn_again.hide()

    def _show_done(self) -> None:
        self._mode = "done"
        self._ai_token += 1
        answered = len(self.scores)
        avg = round(sum(self.scores) / answered) if answered else 0
        self.prompt_label.setText("这一轮完成了")
        self.hint_label.setText(
            f"答题 {answered} 句 · 平均 {avg} 分 · 一次写对 {self.first_exact} 句")
        extras = []
        if self.fixed:
            extras.append(f"订正后写对 {self.fixed} 句")
        if self.revealed:
            extras.append(f"看过答案 {self.revealed} 句")
        if self.hints_used:
            extras.append(f"用提示 {self.hints_used} 次")
        if self.skipped:
            extras.append(f"跳过 {self.skipped} 句")
        extras.append("句子练习不计入艾宾浩斯复习")
        self.result_view.setHtml(
            '<div style="font-size:14px; line-height:1.7; color:#20323b;">'
            f"<b>平均分：{avg}</b><br>"
            + "<br>".join(_esc(x) for x in extras)
            + "</div>")
        self.result_view.show()
        self.input_edit.hide()
        for w in (self.btn_submit, self.btn_hint, self.btn_reveal,
                  self.btn_retry, self.btn_next, self.btn_speak, self.bar):
            w.hide()
        self.btn_finish.show()
        self.btn_finish.setText("返回首页")
        self.btn_finish.setIcon(icon("back", theme.INK_SOFT, 20))
        self.btn_again.show()
        self.score_label.setText(f"{avg} 分" if answered else "—")
        self.bar.set_fraction(1.0)

    def showEvent(self, ev) -> None:  # noqa: N802
        if self._mode in ("answering", "retrying"):
            self.input_edit.setFocus()
        super().showEvent(ev)