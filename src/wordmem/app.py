# -*- coding: utf-8 -*-
"""应用组装与入口：日志、单实例、托盘、提醒、热键与主窗口。"""
from __future__ import annotations

import logging
import sys
import traceback
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from wordmem import __app_name__, __version__
from wordmem.config.paths import database_file, log_dir
from wordmem.config.settings import ConfigManager
from wordmem.core import autostart
from wordmem.core.ai_content import AIContentService
from wordmem.core.book_manager import BookManager
from wordmem.core.reminder import ReminderScheduler
from wordmem.core.repository import Repository
from wordmem.core.single_instance import SingleInstance
from wordmem.core.study_service import StudyService
from wordmem.core.tts import speaker as tts_speaker
from wordmem.ui.hotkey import GlobalHotkey
from wordmem.ui.main_window import AppContext, MainWindow
from wordmem.ui.tray import TrayIcon

logger = logging.getLogger("wordmem")


def _setup_logging() -> None:
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        log_dir() / "app.log", maxBytes=1_000_000, backupCount=2,
        encoding="utf-8")
    fmt = logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s")
    handler.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    root.addHandler(logging.StreamHandler())


def _excepthook(exc_type, exc, tb) -> None:  # pragma: no cover
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    logger.error("未捕获异常:\n%s", text)
    try:
        QMessageBox.critical(None, f"{__app_name__} 错误",
                             f"发生未处理的错误，详情请查看日志。\n\n{exc}")
    except Exception:
        pass


def _icon_path() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
        for candidate in (base / "packaging" / "app.ico", base / "app.ico"):
            if candidate.exists():
                return candidate
        return base / "app.ico"
    return Path(__file__).resolve().parents[2] / "packaging" / "app.ico"


def build_context() -> AppContext:
    """依赖装配：配置 -> 仓库 -> 词书管理 -> 服务 -> AI -> 提醒。"""
    configs = ConfigManager()
    repo = Repository(db_path=database_file())
    book_mgr = BookManager(repo)
    book_mgr.register_builtin_books()
    book_mgr.ensure_default_active()
    service = StudyService(
        repo, batch_size=configs.config.batch_size,
        requeue_gap=configs.config.requeue_gap,
        daily_new=configs.config.daily_new, curve=configs.config.curve)
    ai = AIContentService(repo, configs)
    reminder = ReminderScheduler(service, configs, repo)
    return AppContext(repo, service, configs, tts_speaker,
                      book_manager=book_mgr, ai=ai, reminder=reminder)


def main() -> int:
    _setup_logging()
    sys.excepthook = _excepthook

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(_icon_path())))

    single = SingleInstance("CET6Assistant-single")
    if not single.acquire():
        logger.info("已有实例在运行，已通知其显示")
        return 0

    ctx = build_context()
    app.setQuitOnLastWindowClosed(not ctx.config.close_to_tray)

    window = MainWindow(ctx)
    window.tray = TrayIcon(str(_icon_path()), window)
    window.tray.show()

    tray = window.tray
    tray.open_requested.connect(window.show_from_tray)
    tray.hide_requested.connect(window.hide_to_tray)
    tray.new_requested.connect(lambda: _open_session(window, "new"))
    tray.review_requested.connect(lambda: _open_session(window, "review"))
    tray.spell_words_requested.connect(
        lambda: _open_practice(window, "words"))
    tray.spell_sentences_requested.connect(
        lambda: _open_practice(window, "sentences"))
    tray.settings_requested.connect(window.home_view._open_settings)
    tray.quit_requested.connect(window.quit_app)
    tray.pause_toggled.connect(lambda paused: _toggle_pause(ctx, paused))

    reminder = ctx.reminder
    if reminder is not None:
        reminder.due.connect(lambda title, body: _on_reminder(window, title, body))
        reminder.start()
        tray.set_paused(reminder.is_paused())

    single.activated.connect(window.show_from_tray)

    minimized = "--minimized" in sys.argv
    if minimized:
        window.hide()
    else:
        window.show()
    window.winId()  # 提前创建原生句柄，供 RegisterHotKey 使用

    hotkey = GlobalHotkey(app, int(window.winId()))
    if ctx.config.hotkey_enabled and ctx.config.hotkey:
        if hotkey.register(ctx.config.hotkey, window.show_from_tray):
            logger.info("全局热键已注册：%s", ctx.config.hotkey)
        else:
            logger.warning("全局热键注册失败：%s", ctx.config.hotkey)

    if not autostart.is_enabled() == bool(ctx.config.autostart):
        autostart.set_enabled(bool(ctx.config.autostart))

    def _cleanup() -> None:
        hotkey.unregister()
        if reminder is not None:
            reminder.stop()
        ctx.configs.save()
        tray.hide()
        single.close()

    app.aboutToQuit.connect(_cleanup)
    logger.info("%s v%s 启动完成", __app_name__, __version__)
    return app.exec()


def _open_session(window: MainWindow, mode: str) -> None:
    window.show_from_tray()
    window._start_session(mode)


def _open_practice(window: MainWindow, kind: str) -> None:
    window.show_from_tray()
    if kind == "words":
        window._begin_word_spell()
    else:
        window._begin_sentence_spell()


def _toggle_pause(ctx: AppContext, paused: bool) -> None:
    if ctx.reminder is None:
        return
    if paused:
        ctx.reminder.pause_today()
    else:
        ctx.reminder.resume()


def _on_reminder(window: MainWindow, title: str, body: str) -> None:
    tray = window.tray
    if tray is not None:
        tray.notify(title, body)
    if getattr(window.ctx.config, "reminder_style", "tray") == "popup":
        window.show_from_tray()


if __name__ == "__main__":
    sys.exit(main())