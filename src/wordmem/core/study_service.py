# -*- coding: utf-8 -*-
"""业务服务层：学习会话编排与记忆曲线调度。"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Optional

from wordmem.core.models import (
    PASS_THRESHOLD,
    SessionItem,
    StudySession,
    Word,
    WordState,
)
from wordmem.core.repository import Repository
from wordmem.core.scheduler import next_schedule


@dataclass
class GradeResult:
    """一次判分的结果，供界面刷新。"""

    state: WordState
    requeued: bool


class StudyService:
    """封装「新词学习 / 到期复习」两条业务流。"""

    def __init__(self, repo: Repository, batch_size: int = 20,
                 requeue_gap: int = 3, daily_new: int = 0,
                 curve: str = "gentle",
                 rng: Optional[random.Random] = None) -> None:
        self.repo = repo
        self.batch_size = max(1, batch_size)
        self.requeue_gap = max(0, requeue_gap)
        self.daily_new = max(0, daily_new)
        self.curve = curve or "gentle"
        self._rng = rng if rng is not None else random.Random()

    @staticmethod
    def _now(value: date | datetime | None = None) -> datetime:
        if value is None:
            return datetime.now()
        if isinstance(value, datetime):
            return value
        return datetime.combine(value, time(23, 59, 59))

    # ------------------------------------------------------------ 会话管理
    def start_session(self, mode: str,
                      today: date | datetime | None = None) -> StudySession:
        """开启一组学习：mode 为 new（学新词）或 review（复习词）。"""
        now = self._now(today)
        session = StudySession(mode=mode)
        if mode == "new":
            limit = self.batch_size
            if self.daily_new:
                used = self.repo.today_stats(now.date())["new"]
                limit = min(limit, max(0, self.daily_new - used))
            words = self.repo.get_new_words(limit) if limit else []
        elif mode == "review":
            words = self._due_words(now)
        else:
            raise ValueError(f"unknown session mode: {mode}")
        for w in words:
            session.items.append(SessionItem(word=w, state=self.repo.get_state(w.id)))
        return session

    def _due_words(self, now: datetime) -> list[Word]:
        """取到期词，并限制步长 0 的词每天最多出现 2 次。"""
        words = self.repo.get_due_words(now, max(self.batch_size * 3, self.batch_size))
        out: list[Word] = []
        for word in words:
            state = self.repo.get_state(word.id)
            if state is not None and state.step <= 0:
                if self.repo.count_word_reviews_on(word.id, now.date()) >= 2:
                    continue
            out.append(word)
            if len(out) >= self.batch_size:
                break
        return out

    # ------------------------------------------------------------ 会话持久化
    def _session_key(self, mode: str) -> str:
        """会话快照的 meta 键，按活动词书隔离。

        多词书共用一张 words 表、word_id 全局唯一，若快照不区分词书，
        切换词书后 resume 仍会命中旧词书的词（get_word 照样取得到），把进度
        写进旧词书，导致当前词书复习数恒为 0。故键名带上 active_book_id。
        """
        return f"session_{mode}:{self.repo.get_active_book_id()}"

    def _batches_key(self) -> str:
        """已背组数的 meta 键，同样按活动词书隔离（复习入口门槛）。"""
        return f"completed_batches:{self.repo.get_active_book_id()}"

    def save_session(self, session: StudySession) -> None:
        """快照当前会话：单词顺序（含重现副本）、进度与统计，供中途退出后恢复。"""
        data = {
            "mode": session.mode,
            "index": session.index,
            "passed": session.passed,
            "failed": session.failed,
            "done": session.done,
            "items": [
                {"id": it.word.id, "requeued": it.requeued}
                for it in session.items
            ],
        }
        self.repo.set_meta(self._session_key(session.mode),
                           json.dumps(data, ensure_ascii=False))

    def clear_session(self, mode: str) -> None:
        self.repo.set_meta(self._session_key(mode), "")

    def resume_session(self, mode: str) -> Optional[StudySession]:
        """恢复上次未完成的会话；无快照或已失效时返回 None。"""
        raw = self.repo.get_meta(self._session_key(mode))
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            self.clear_session(mode)
            return None
        if data.get("mode") != mode:
            return None
        items: list[SessionItem] = []
        for it in data.get("items", []):
            word = self.repo.get_word(it["id"])
            if word is None:            # 词库已更换，旧会话失效
                self.clear_session(mode)
                return None
            items.append(SessionItem(
                word=word,
                state=self.repo.get_state(word.id),
                requeued=bool(it.get("requeued", False)),
            ))
        session = StudySession(mode=mode, items=items)
        session.index = min(int(data.get("index", 0)), len(items))
        session.passed = int(data.get("passed", 0))
        session.failed = int(data.get("failed", 0))
        session.done = int(data.get("done", 0))
        if session.finished:            # 已完成但未清除的异常残留
            self.clear_session(mode)
            return None
        return session

    def completed_batches(self) -> int:
        """当前活动词书已完整背完的学新词组数（复习入口门槛）。"""
        try:
            return int(self.repo.get_meta(self._batches_key()) or 0)
        except ValueError:
            return 0

    def complete_session(self, session: StudySession) -> None:
        """会话完成：清除快照；学新词整组背完记为一次已背组数。"""
        self.clear_session(session.mode)
        if session.mode == "new":
            self.repo.set_meta(self._batches_key(),
                               str(self.completed_batches() + 1))

    # ------------------------------------------------------------ 判分调度
    def grade(self, session: StudySession, item: SessionItem, quality: int,
              today: date | datetime | None = None) -> GradeResult:
        """对当前词判分（quality 为 SM-2 质量分）。

        - 本会话首次作答：按 SM-2 更新长期记忆状态，并计入唯一词统计；
        - 组内重现副本：仅刷新作答计数，不再改动难度因子/间隔，
          避免同一天反复答错把 ease 打穿；
        - 答错：隔 requeue_gap~requeue_gap+1 个词后随机重新排入本组，
          直到答对为止（默认基数 3 → 随机 3~4 词后重现，避免机械感）。
        """
        now = self._now(today)
        passed = quality >= PASS_THRESHOLD
        is_new = item.state is None or item.state.step < 0
        if item.requeued:
            state = item.state or WordState(word_id=item.word.id)
        else:
            state = next_schedule(item.state, quality, now, self.curve)
        state.word_id = item.word.id
        state.reviews += 1
        state.correct += 1 if passed else 0
        self.repo.save_state(state, passed, now, requeued=item.requeued,
                             is_new=is_new and not item.requeued, quality=quality)

        requeued = False
        if not passed:
            insert_at = min(session.index + 1 + self._requeue_offset(),
                            len(session.items))
            session.items.insert(
                insert_at,
                SessionItem(word=item.word, state=state, requeued=True),
            )
            requeued = True

        if not item.requeued:          # 仅首次作答计入唯一词统计
            if passed:
                session.passed += 1
            else:
                session.failed += 1
        if passed:
            session.done += 1          # 进度：仅「记住」才推进；答错会重现，不计入
        return GradeResult(state=state, requeued=requeued)

    def _requeue_offset(self) -> int:
        """答错后重现的间隔词数：在 [requeue_gap, requeue_gap+1] 内随机。

        默认 requeue_gap=3 → 随机 3~4 个词后重现；requeue_gap=0 时立即重现。
        随机源 self._rng 可注入，便于测试确定性。
        """
        base = self.requeue_gap
        if base <= 0:
            return 0
        return self._rng.randint(base, base + 1)

    # ------------------------------------------------------------ 拼写练习
    def spelling_words(self, limit: int = 10,
                       today: date | datetime | None = None) -> list[Word]:
        """拼写练习词池：优先到期词，不足则从活动词书随机补齐。

        只读取词库，不创建会话、不写 study_state；拼写练习不影响复习间隔。
        """
        limit = max(1, int(limit))
        now = self._now(today)
        picked: list[Word] = list(self._due_words(now)[:limit])
        if len(picked) < limit:
            exclude = {w.id for w in picked}
            picked.extend(
                self.repo.get_random_words(limit - len(picked), exclude)
            )
        self._rng.shuffle(picked)
        return picked[:limit]

    # ------------------------------------------------------------ 统计
    def home_summary(self, today: date | datetime | None = None) -> dict:
        """首页所需统计：总数 / 已学 / 剩余新词 / 待复习 / 今日进度。"""
        now = self._now(today)
        total = self.repo.count_words()
        learned = self.repo.count_learned()
        today_stats = self.repo.today_stats(now.date())
        goal = self.daily_new or self.batch_size
        return {
            "total": total,
            "learned": learned,
            "new_left": total - learned,
            "review_left": self.repo.count_due(now),
            "completed_batches": self.completed_batches(),
            "today_new": today_stats["new"],
            "today_reviews": today_stats["reviews"],
            "today_total": today_stats["new"] + today_stats["reviews"],
            "goal": goal,
            "streak": self.repo.streak(now.date()),
            "due_now": self.repo.count_due(now),
        }
