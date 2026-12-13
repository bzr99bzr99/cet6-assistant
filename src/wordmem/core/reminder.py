# -*- coding: utf-8 -*-
"""每日提醒：固定时刻、防重复、稍后与暂停。"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QObject, QTimer, Signal

from wordmem.core.study_service import StudyService


class ReminderScheduler(QObject):
    """每 30 秒检查一次；是否提醒由配置、到期词和今日完成度决定。"""

    due = Signal(str, str)

    CHECK_MS = 30_000

    def __init__(self, service: StudyService, configs, repo, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        self.configs = configs
        self.repo = repo
        self._timer = QTimer(self)
        self._timer.setInterval(self.CHECK_MS)
        self._timer.timeout.connect(self.check)
        self._snooze_until: datetime | None = None
        self._paused_date: date | None = None
        self._snoozed_fired = False

    @property
    def config(self):
        return self.configs.config

    def start(self) -> None:
        self._timer.start()
        self.check()

    def stop(self) -> None:
        self._timer.stop()

    def test(self) -> None:
        self.due.emit("六级助手 · 提醒测试",
                      "到点啦：今天还有单词没复习，点我打开工作台。")

    def snooze(self, minutes: int | None = None,
               now: datetime | None = None) -> None:
        minutes = self.config.snooze_minutes if minutes is None else minutes
        base = now or datetime.now()
        self._snooze_until = base + timedelta(minutes=max(1, minutes))
        self._snoozed_fired = False

    def pause_today(self) -> None:
        self._paused_date = date.today()
        self._snooze_until = None

    def resume(self) -> None:
        self._paused_date = None
        self._snooze_until = None

    def is_paused(self) -> bool:
        return self._paused_date == date.today()

    # ------------------------------------------------------------ 检查
    def check(self, now: datetime | None = None) -> None:
        now = now or datetime.now()
        if not self.config.reminder_enabled or self.is_paused():
            return
        if self._snooze_until is not None:
            if not self._snoozed_fired and now >= self._snooze_until:
                self._snoozed_fired = True
                self._snooze_until = None
                self._fire(now, "snooze")
            return

        slot = self._current_slot(now)
        if slot is None:
            return
        if self._already_fired(now.date(), slot):
            return
        summary = self.service.home_summary(now)
        has_work = (summary["review_left"] > 0
                    or (summary["new_left"] > 0
                        and summary["today_new"] < max(1, summary["goal"])))
        if not has_work:
            return
        self._mark_fired(now.date(), slot)
        self._fire(now, slot, summary)

    def _current_slot(self, now: datetime) -> str | None:
        """返回当前已到点且尚未提醒的最近时刻（分钟粒度）。"""
        slots = []
        for raw in self.config.reminder_times or []:
            try:
                hh, mm = str(raw).split(":", 1)
                slots.append(time(int(hh), int(mm)).strftime("%H:%M"))
            except (ValueError, TypeError):
                continue
        slots.sort()
        for slot in reversed(slots):
            hh, mm = slot.split(":")
            if now.time() >= time(int(hh), int(mm)):
                return slot
        return None

    def _already_fired(self, day: date, slot: str) -> bool:
        raw = self.repo.get_meta("reminder_state")
        if not raw:
            return False
        try:
            data = json.loads(raw)
        except ValueError:
            return False
        return data.get("date") == day.isoformat() and data.get("slot") == slot

    def _mark_fired(self, day: date, slot: str) -> None:
        self.repo.set_meta("reminder_state", json.dumps(
            {"date": day.isoformat(), "slot": slot}, ensure_ascii=False))

    def _fire(self, now: datetime, slot: str, summary: dict | None = None) -> None:
        summary = summary or self.service.home_summary(now)
        parts = []
        if summary["review_left"]:
            parts.append(f"{summary['review_left']} 个词待复习")
        remain_new = max(0, summary["goal"] - summary["today_new"])
        if summary["new_left"] and remain_new:
            parts.append(f"还可学 {remain_new} 个新词")
        body = "，".join(parts) or "今天的学习计划还没完成"
        self.due.emit("六级助手 · 该背单词了", body + "。点我打开工作台。")
