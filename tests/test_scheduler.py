# -*- coding: utf-8 -*-
"""分钟级艾宾浩斯调度测试。"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from wordmem.core.models import GRADE_AGAIN, GRADE_GOOD, GRADE_HARD, WordState
from wordmem.core.scheduler import CURVES, next_schedule


def at(minute: int = 0) -> datetime:
    return datetime(2026, 9, 1, 9, 0) + timedelta(minutes=minute)


class SchedulerTestCase(unittest.TestCase):
    def test_gentle_first_correct_is_ten_minutes(self) -> None:
        state = next_schedule(None, GRADE_GOOD, at())
        self.assertEqual(state.step, 0)
        self.assertEqual(state.interval_minutes, 10)
        self.assertEqual(state.due_at, at(10))
        self.assertEqual(state.due_date, at(10).date())

    def test_daily_curve_starts_at_one_day(self) -> None:
        state = next_schedule(None, GRADE_GOOD, at(), curve="daily")
        self.assertEqual(state.interval_minutes, 1440)
        self.assertEqual(state.due_at, at(1440))

    def test_again_resets_step_and_counts_lapse(self) -> None:
        state = next_schedule(None, GRADE_GOOD, at())
        state = next_schedule(state, GRADE_GOOD, at(10))
        self.assertEqual(state.step, 1)
        again = next_schedule(state, GRADE_AGAIN, at(20))
        self.assertEqual(again.step, 0)
        self.assertEqual(again.lapses, 1)
        self.assertEqual(again.interval_minutes, CURVES["gentle"][0])

    def test_first_glance_hard_does_not_advance(self) -> None:
        state = next_schedule(None, GRADE_HARD, at())
        self.assertEqual(state.step, 0)
        self.assertEqual(state.reps, 1)

    def test_chain_mastery(self) -> None:
        state: WordState | None = None
        now = at()
        for _ in range(8):
            state = next_schedule(state, GRADE_GOOD, now)
            now = state.due_at
        self.assertEqual(state.status, "mastered")
        self.assertGreaterEqual(state.interval_minutes, 21 * 1440)

    def test_curve_capped_at_last_point(self) -> None:
        state = next_schedule(None, GRADE_GOOD, at())
        now = at()
        for _ in range(20):
            state = next_schedule(state, GRADE_GOOD, now)
            now = state.due_at
        self.assertEqual(state.interval_minutes, CURVES["gentle"][-1])
        self.assertEqual(state.due_at, now)


if __name__ == "__main__":
    unittest.main()