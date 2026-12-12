# -*- coding: utf-8 -*-
"""每日提醒：到点、每日多时段、防重复、稍后与暂停。"""
from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from PySide6.QtCore import QCoreApplication

from wordmem.config.settings import AppConfig
from wordmem.core.reminder import ReminderScheduler


class _Configs:
    def __init__(self) -> None:
        self.config = AppConfig()
        self.config.reminder_enabled = True
        self.config.reminder_times = ["12:30", "20:30"]


class _Service:
    def __init__(self) -> None:
        self.review_left = 3
        self.new_left = 10
        self.today_new = 5
        self.goal = 20

    def home_summary(self, now=None) -> dict:
        return {"review_left": self.review_left, "new_left": self.new_left,
                "today_new": self.today_new, "goal": self.goal}


class _Repo:
    def __init__(self) -> None:
        self.meta: dict[str, str] = {}

    def get_meta(self, key, default=None):
        return self.meta.get(key, default)

    def set_meta(self, key, value) -> None:
        self.meta[key] = value


_APP = QCoreApplication.instance() or QCoreApplication([])


class ReminderTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.configs = _Configs()
        self.repo = _Repo()
        self.service = _Service()
        self.scheduler = ReminderScheduler(
            self.service, self.configs, self.repo)
        self.fired: list[tuple[str, str]] = []
        self.scheduler.due.connect(
            lambda title, body: self.fired.append((title, body)))

    def test_fires_once_per_slot(self) -> None:
        day = date(2026, 9, 1)
        self.scheduler.check(datetime(2026, 9, 1, 12, 31))
        self.assertEqual(len(self.fired), 1)
        self.assertIn("3 个词待复习", self.fired[0][1])
        self.scheduler.check(datetime(2026, 9, 1, 12, 45))
        self.assertEqual(len(self.fired), 1)

    def test_second_slot_fires_later_same_day(self) -> None:
        self.scheduler.check(datetime(2026, 9, 1, 12, 31))
        self.scheduler.check(datetime(2026, 9, 1, 21, 0))
        self.assertEqual(len(self.fired), 2)

    def test_no_work_silent_then_fires_when_due(self) -> None:
        self.service.review_left = 0
        self.service.today_new = 20
        self.scheduler.check(datetime(2026, 9, 1, 12, 31))
        self.assertEqual(self.fired, [])
        self.service.review_left = 2
        self.scheduler.check(datetime(2026, 9, 1, 13, 0))
        self.assertEqual(len(self.fired), 1)

    def test_pause_today(self) -> None:
        self.scheduler.pause_today()
        self.scheduler.check(datetime.now())
        self.assertEqual(self.fired, [])
        self.scheduler.resume()

    def test_snooze_fires_again(self) -> None:
        now = datetime.now().replace(second=0, microsecond=0) + timedelta(days=0)
        self.scheduler.check(now)
        self.assertEqual(len(self.fired), 1)
        self.scheduler.snooze(1)
        self.scheduler.check(now + timedelta(seconds=30))
        self.assertEqual(len(self.fired), 1)
        self.scheduler.check(datetime.now() + timedelta(seconds=61))
        self.assertEqual(len(self.fired), 2)


if __name__ == "__main__":
    unittest.main()