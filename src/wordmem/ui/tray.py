# -*- coding: utf-8 -*-
"""系统托盘：常驻、快捷入口与气泡通知。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


class TrayIcon(QSystemTrayIcon):
    open_requested = Signal()
    hide_requested = Signal()
    new_requested = Signal()
    review_requested = Signal()
    spell_words_requested = Signal()
    spell_sentences_requested = Signal()
    settings_requested = Signal()
    pause_toggled = Signal(bool)
    quit_requested = Signal()

    def __init__(self, icon_path: str, parent=None) -> None:
        super().__init__(QIcon(icon_path), parent)
        self.setToolTip("六级助手 · 今天也要背单词")
        menu = QMenu()
        act_open = QAction("打开工作台", menu)
        act_hide = QAction("收进托盘", menu)
        act_new = QAction("学新词", menu)
        act_review = QAction("复习到期词", menu)
        act_spell_words = QAction("单词拼写", menu)
        act_spell_sentences = QAction("句子拼写", menu)
        self.act_pause = QAction("今日暂停提醒", menu)
        self.act_pause.setCheckable(True)
        act_settings = QAction("设置", menu)
        act_quit = QAction("退出", menu)

        act_open.triggered.connect(self.open_requested)
        act_hide.triggered.connect(self.hide_requested)
        act_new.triggered.connect(self.new_requested)
        act_review.triggered.connect(self.review_requested)
        act_spell_words.triggered.connect(self.spell_words_requested)
        act_spell_sentences.triggered.connect(self.spell_sentences_requested)
        self.act_pause.toggled.connect(self.pause_toggled)
        act_settings.triggered.connect(self.settings_requested)
        act_quit.triggered.connect(self.quit_requested)

        menu.addAction(act_open)
        menu.addAction(act_hide)
        menu.addSeparator()
        menu.addAction(act_new)
        menu.addAction(act_review)
        menu.addAction(act_spell_words)
        menu.addAction(act_spell_sentences)
        menu.addSeparator()
        menu.addAction(self.act_pause)
        menu.addAction(act_settings)
        menu.addSeparator()
        menu.addAction(act_quit)
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.open_requested.emit()

    def notify(self, title: str, message: str) -> None:
        if self.supportsMessages():
            self.showMessage(title, message, QSystemTrayIcon.Information, 6000)

    def set_paused(self, paused: bool) -> None:
        self.act_pause.blockSignals(True)
        self.act_pause.setChecked(paused)
        self.act_pause.blockSignals(False)