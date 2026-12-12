# -*- coding: utf-8 -*-
"""艾宾浩斯分钟级调度：三种曲线、步骤推进与下次到期时间。"""
from __future__ import annotations

from datetime import datetime, timedelta

from wordmem.core.models import (
    EF_MIN,
    MATURITY_DAYS,
    PASS_THRESHOLD,
    STATUS_LEARNING,
    STATUS_MASTERED,
    WordState,
    _ef_delta,
)

# 单位为分钟。step 是曲线下标；答对前进一格，答错回到 0。
CURVES: dict[str, tuple[int, ...]] = {
    "gentle": (10, 1440, 2880, 5760, 10080, 21600, 43200, 86400),
    "classic": (5, 30, 720, 1440, 2880, 5760, 10080, 21600, 43200, 86400),
    "daily": (1440, 2880, 5760, 10080, 21600, 43200, 86400),
}
DEFAULT_CURVE = "gentle"


def get_curve(name: str | None) -> tuple[int, ...]:
    """按名称取曲线；未知名称回退默认曲线。"""
    return CURVES.get(name or DEFAULT_CURVE, CURVES[DEFAULT_CURVE])


def next_schedule(state: WordState | None, quality: int, now: datetime,
                  curve: str = DEFAULT_CURVE) -> WordState:
    """按分钟级艾宾浩斯曲线推进一个词的状态（原地修改并返回）。

    - 未学（step < 0）首次答对 -> step 0；
    - 答对 -> step + 1（封顶最后一档）；
    - 答错 -> step 0，lapses + 1；
    - 保留 ease 以便统计，但间隔只由曲线决定。
    """
    state = state or WordState(word_id=-1)
    points = get_curve(curve)
    passed = quality >= PASS_THRESHOLD

    if passed:
        if state.step is None or state.step < 0:
            state.step = 0
        else:
            state.step = min(state.step + 1, len(points) - 1)
        state.reps += 1
    else:
        state.lapses += 1
        state.reps = 0
        state.step = 0

    state.interval_minutes = int(points[state.step])
    state.ease = max(EF_MIN, state.ease + _ef_delta(quality))
    state.interval = int(round(state.interval_minutes / 1440))
    state.status = (STATUS_MASTERED
                    if state.interval_minutes >= MATURITY_DAYS * 1440
                    else STATUS_LEARNING)
    state.due_at = now + timedelta(minutes=state.interval_minutes)
    state.due_date = state.due_at.date()
    state.last_review_at = now
    state.last_review = now.date()
    return state