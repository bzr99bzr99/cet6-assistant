# -*- coding: utf-8 -*-
"""贴边自动显隐。

窗口贴到屏幕左/右边缘后，收起时只留一条 ``peek`` 像素的细条；
鼠标移到细条上展开，移出窗口后延迟收回。

几何计算与 Qt 控制分开：``compute_dock_geometry`` 是纯函数，便于测试。
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QObject,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QCursor
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QWidget,
)


@dataclass(frozen=True)
class DockGeometry:
    """一次贴边布局的坐标。"""

    visible_x: int
    hidden_x: int
    y: int
    trigger: QRect
    side: str


def pick_side(window_rect: QRect, screen_rect: QRect, preference: str = "auto") -> str:
    """选择贴边方向。``auto`` 时按窗口中心离哪边更近决定。"""
    if preference in ("left", "right"):
        return preference
    center = window_rect.center().x()
    return "left" if abs(center - screen_rect.left()) < abs(screen_rect.right() - center) else "right"


def compute_dock_geometry(
    screen_rect: QRect,
    window_rect: QRect,
    side: str,
    peek: int = 10,
) -> DockGeometry:
    """计算展开/收起位置和屏幕边缘的触发条。

    ``screen_rect`` 使用 ``availableGeometry``，保证任务栏不遮挡。
    ``window_rect`` 只需要尺寸和当前纵向位置。
    """
    width = max(1, window_rect.width())
    height = max(1, window_rect.height())
    peek = max(2, int(peek))

    if side == "left":
        visible_x = screen_rect.left()
        hidden_x = screen_rect.left() - width + peek
        trigger = QRect(screen_rect.left() - 2, window_rect.y(), peek + 8, height)
    else:
        visible_x = screen_rect.right() - width + 1
        hidden_x = screen_rect.right() - peek + 1
        trigger = QRect(screen_rect.right() - peek - 6, window_rect.y(), peek + 8, height)

    y = window_rect.y()
    if y < screen_rect.top():
        y = screen_rect.top()
    if y + height > screen_rect.bottom() + 1:
        y = screen_rect.bottom() + 1 - height
    if y < screen_rect.top():
        y = screen_rect.top()
    trigger.moveTop(y)
    return DockGeometry(visible_x, hidden_x, y, trigger, side)


class EdgeDockController(QObject):
    """贴边收起/展开控制器。

    由主窗口持有；窗口关闭到托盘时轮询会因 ``isVisible()`` 为假自动跳过，
    真正退出时调用 :meth:`stop`。
    """

    POLL_MS = 100
    ANIM_MS = 160

    def __init__(self, window: QWidget, configs) -> None:
        super().__init__(window)
        self.window = window
        self.configs = configs

        self._enabled = False
        self._hidden = False
        self._side = "right"
        self._geo: DockGeometry | None = None
        self._previous_topmost = False
        self._pre_enable_pos: QPoint | None = None
        self._busy = False

        self._anim = QPropertyAnimation(window, b"pos", self)
        self._anim.setDuration(self.ANIM_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        self._poll = QTimer(self)
        self._poll.setInterval(self.POLL_MS)
        self._poll.timeout.connect(self._on_poll)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._collapse)

    # ------------------------------------------------------------------ 状态
    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def hidden(self) -> bool:
        return self._hidden

    @property
    def side(self) -> str:
        return self._side

    def set_enabled(self, enabled: bool, animate: bool = True) -> None:
        """开关贴边模式。"""
        enabled = bool(enabled)
        if enabled == self._enabled:
            if enabled:
                self.reveal()
            return

        self._hide_timer.stop()
        self._anim.stop()
        self._busy = False

        if enabled:
            self._pre_enable_pos = self.window.pos()
            self._previous_topmost = bool(
                self.window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
            )
            self.window.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            self.window.show()
            self._enabled = True
            self._hidden = False
            self._recompute()
            self._apply_visible(animate=False)
            self._poll.start()
        else:
            self._enabled = False
            self._hidden = False
            self._poll.stop()
            self.window.setWindowFlag(
                Qt.WindowType.WindowStaysOnTopHint, self._previous_topmost
            )
            self.window.show()
            if self._pre_enable_pos is not None:
                self.window.move(self._pre_enable_pos)
                self._pre_enable_pos = None
            elif self._geo is not None:
                self.window.move(self._geo.visible_x, self._geo.y)
            self.window.setCursor(Qt.CursorShape.ArrowCursor)
            self.window.update()

    def stop(self) -> None:
        """退出前停止所有计时器与动画。"""
        self._hide_timer.stop()
        self._poll.stop()
        self._anim.stop()
        self._busy = False

    def suspend(self) -> None:
        """窗口隐藏到托盘时暂停轮询。"""
        self._poll.stop()
        self._hide_timer.stop()

    def resume(self) -> None:
        """从托盘恢复后重新开始轮询，并重算贴边坐标。"""
        if not self._enabled:
            return
        self.refresh_geometry()
        if not self._poll.isActive():
            self._poll.start()

    # ------------------------------------------------------------------ 显隐
    def reveal(self, activate: bool = False) -> None:
        """展开到屏幕内的完整位置。"""
        if not self._enabled:
            if self.window.isVisible():
                self.window.raise_()
            return
        self._hide_timer.stop()
        if self._geo is None:
            self._recompute()
        if self._geo is None:
            return
        self._hidden = False
        self.window.setCursor(Qt.CursorShape.ArrowCursor)
        if not self.window.isVisible():
            self.window.show()
        self.window.raise_()
        if activate:
            self.window.activateWindow()
        self._move_to(self._geo.visible_x)
        if not self._poll.isActive():
            self._poll.start()
        self.window.update()

    def collapse_now(self, animate: bool = True) -> None:
        """立即收起（托盘/调试用）。"""
        self._hide_timer.stop()
        self._collapse(animate=animate)

    def handle_drag_finished(self) -> None:
        """标题栏拖动结束后吸附到最近的边缘。"""
        if not self._enabled:
            return
        screen = self._screen_at(self.window.frameGeometry().center())
        self._side = pick_side(
            self.window.frameGeometry(), screen, self.configs.config.edge_side
        )
        self._recompute()
        if self._geo is None:
            return
        self._hidden = False
        self.window.move(self._geo.visible_x, self._geo.y)
        self._hide_timer.start(self._delay())

    def refresh_geometry(self) -> None:
        """窗口尺寸或屏幕变化后重算坐标。"""
        if not self._enabled:
            return
        self._recompute()
        if self._geo is None:
            return
        if self._hidden:
            self.window.move(self._geo.hidden_x, self._geo.y)
        elif self._anim.state() != QAbstractAnimation.State.Running:
            self.window.move(self._geo.visible_x, self._geo.y)

    def draw_hint(self, painter: QPainter) -> None:
        """收起后画一条小竖条，提示可以从这里拉出。"""
        if not self._enabled or not self._hidden or self._geo is None:
            return
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(63, 162, 107, 200))
        h = min(48, max(26, self.window.height() // 10))
        y = (self.window.height() - h) / 2
        if self._side == "left":
            rect = QRectF(3, y, 3, h)
        else:
            rect = QRectF(self.window.width() - 6, y, 3, h)
        painter.drawRoundedRect(rect, 1.5, 1.5)
        painter.restore()

    # ------------------------------------------------------------------ 内部
    def _delay(self) -> int:
        try:
            return max(100, min(3000, int(self.configs.config.edge_delay_ms)))
        except (TypeError, ValueError):
            return 550

    def _screen_at(self, point: QPoint) -> QRect:
        screen = QGuiApplication.screenAt(point)
        if screen is None:
            screen = self.window.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return QRect(0, 0, 1280, 800)
        return screen.availableGeometry()

    def _recompute(self) -> None:
        screen = self._screen_at(self.window.frameGeometry().center())
        preference = getattr(self.configs.config, "edge_side", "auto")
        self._side = pick_side(self.window.frameGeometry(), screen, preference)
        self._geo = compute_dock_geometry(
            screen,
            self.window.frameGeometry(),
            self._side,
            getattr(self.configs.config, "edge_peek", 10),
        )

    def _apply_visible(self, animate: bool) -> None:
        if self._geo is None:
            return
        self._hidden = False
        if animate:
            self._move_to(self._geo.visible_x)
        else:
            self.window.move(self._geo.visible_x, self._geo.y)
        self.window.setCursor(Qt.CursorShape.ArrowCursor)
        self.window.update()

    def _move_to(self, x: int) -> None:
        if self._geo is None:
            return
        target = QPoint(int(x), int(self._geo.y))
        if self.window.pos() == target:
            return
        self._anim.stop()
        self._busy = True
        self._anim.setStartValue(self.window.pos())
        self._anim.setEndValue(target)
        self._anim.start()

    def _on_anim_finished(self) -> None:
        self._busy = False
        if self._geo is None:
            return
        if self._hidden:
            self.window.move(self._geo.hidden_x, self._geo.y)
            self.window.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.window.move(self._geo.visible_x, self._geo.y)
        self.window.update()

    def _collapse(self, animate: bool = True) -> None:
        if not self._enabled or self._hidden or self._geo is None:
            return
        if self.window.isMinimized() or not self.window.isVisible():
            return
        if self._should_hold_open():
            return
        self._hidden = True
        if animate:
            self._move_to(self._geo.hidden_x)
        else:
            self.window.move(self._geo.hidden_x, self._geo.y)
            self.window.setCursor(Qt.CursorShape.PointingHandCursor)
            self.window.update()

    def _typing(self) -> bool:
        focus = QApplication.focusWidget()
        if focus is None or not self.window.isActiveWindow():
            return False
        if focus is not self.window and not self.window.isAncestorOf(focus):
            return False
        return isinstance(focus, (QLineEdit, QPlainTextEdit, QTextEdit))

    def _native_cursor(self) -> QPoint:
        """Windows 原生光标坐标（物理像素）。

        Qt 的 ``QCursor.pos()`` 在部分高 DPI 机器上会给出逻辑坐标，
        和窗口几何混用会导致“鼠标在窗口里却判断为在外”。这里统一用
        Win32 物理坐标，保证贴边触发和“是否停在窗口上”判断一致。
        """
        try:
            import ctypes
            from ctypes import wintypes

            point = wintypes.POINT()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
                return QPoint(point.x, point.y)
        except Exception:
            pass
        return QCursor.pos()

    def _native_window_rect(self) -> QRect:
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            hwnd = int(self.window.winId())
            if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return QRect(
                    rect.left,
                    rect.top,
                    max(1, rect.right - rect.left),
                    max(1, rect.bottom - rect.top),
                )
        except Exception:
            pass
        return self.window.frameGeometry()

    def _should_hold_open(self) -> bool:
        cursor = self._native_cursor()
        if self._native_window_rect().adjusted(-4, -4, 4, 4).contains(cursor):
            return True
        if QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            return True
        if QApplication.activeModalWidget() is not None:
            return True
        if QApplication.activePopupWidget() is not None:
            return True
        if self._typing():
            return True
        if self._anim.state() == QAbstractAnimation.State.Running:
            return True
        return False

    def _on_poll(self) -> None:
        if not self._enabled or not self.window.isVisible() or self.window.isMinimized():
            return
        if self.window.isMaximized():
            self._hide_timer.stop()
            if self._hidden:
                self.reveal()
            return
        cursor = self._native_cursor()
        if self._hidden:
            # 收起后窗口仍留一条窄边。鼠标落到这条边上（或非常靠近边缘）就展开；
            # 统一用 Win32 物理坐标，避免高 DPI 下与窗口逻辑坐标错位。
            strip = self._native_window_rect().adjusted(-12, -12, 12, 12)
            if strip.contains(cursor):
                self.reveal()
                return
            if self._geo and self._geo.trigger.contains(cursor):
                self.reveal()
            return
        if self._should_hold_open():
            self._hide_timer.stop()
        elif not self._hide_timer.isActive():
            self._hide_timer.start(self._delay())
