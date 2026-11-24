"""记忆：短期迭代历史（单任务内）+ 长期经验记忆（跨任务复用“哪种改法有效”）。

- :class:`ShortTermMemory`：保存当前任务的迭代记录，负责维护历史最优、连续无改进计数、
  候选文本指纹（循环检测）；
- :class:`LongTermMemory`：按 ``(task_type, action)`` 聚合统计“某类任务上某个改进行动”
  的试验次数、成功次数与平均增益；只有被验证有效（successes > 0）的经验才会被
  :meth:`LongTermMemory.recall` 召回，避免把一次偶然失败当成规律。
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .actions import describe_action
from .errors import MemoryStoreError, ReflexionError
from .models import IterationRecord

_MEMORY_FILE_VERSION = 1


def normalize_candidate(text: str) -> str:
    """归一化候选文本（压缩空白、统一小写），用于循环检测指纹。"""
    return re.sub(r"\s+", " ", text).strip().lower()


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# 短期记忆
# ---------------------------------------------------------------------------


class ShortTermMemory:
    """当前任务的迭代历史与统计：历史最优、无改进连续轮数、候选指纹表。"""

    def __init__(self, *, min_improvement: float = 0.01) -> None:
        if min_improvement < 0:
            raise ValueError("min_improvement 不能为负数")
        self._records: list[IterationRecord] = []
        self._min_improvement = min_improvement
        self._best_index: int | None = None
        self._non_improving_streak = 0
        self._seen: dict[str, int] = {}

    def __len__(self) -> int:
        return len(self._records)

    @property
    def records(self) -> tuple[IterationRecord, ...]:
        return tuple(self._records)

    @property
    def best(self) -> IterationRecord | None:
        if self._best_index is None:
            return None
        return self._records[self._best_index]

    @property
    def best_score(self) -> float:
        best = self.best
        return best.score if best is not None else 0.0

    @property
    def latest(self) -> IterationRecord | None:
        return self._records[-1] if self._records else None

    @property
    def non_improving_streak(self) -> int:
        """连续多少轮没有刷新历史最优（未达到 min_improvement）。"""
        return self._non_improving_streak

    def append(self, record: IterationRecord) -> bool:
        """追加一轮记录并返回它是否刷新了历史最优。初始轮（iteration=0）恒为最优。"""
        if record.iteration == 0 or self._best_index is None:
            is_best = True
            self._best_index = len(self._records)
            self._non_improving_streak = 0
        else:
            is_best = record.score > self.best_score + self._min_improvement
            if is_best:
                self._best_index = len(self._records)
                self._non_improving_streak = 0
            else:
                self._non_improving_streak += 1
        self._records.append(record)
        self.record_candidate(record.candidate, record.iteration)
        return is_best

    # ---- 循环检测辅助 ----

    def record_candidate(self, text: str, iteration: int) -> None:
        self._seen.setdefault(normalize_candidate(text), iteration)

    def seen_iteration(self, text: str) -> int | None:
        """该候选文本此前出现过的轮次；未出现过返回 None。"""
        return self._seen.get(normalize_candidate(text))


# ---------------------------------------------------------------------------
# 长期记忆
# ---------------------------------------------------------------------------


class Lesson(BaseModel):
    """一条长期经验：在某类任务上，用某个行动处理某类问题是否有效。"""

    task_type: str
    action: str
    issue_codes: list[str] = Field(default_factory=list)
    guidance: str = Field(default="", description="通用经验描述（与具体任务文案无关）")
    trials: int = Field(default=0, ge=0)
    successes: int = Field(default=0, ge=0)
    avg_gain: float = Field(default=0.0, description="每次尝试的平均分数增益（含失败）")
    created_at: str = ""
    updated_at: str = ""

    @property
    def id(self) -> str:
        """经验唯一标识：``task_type:action``。"""
        return f"{self.task_type}:{self.action}"

    @property
    def success_rate(self) -> float:
        return self.successes / self.trials if self.trials else 0.0


class LongTermMemory:
    """长期经验库：跨任务复用“哪类改法是真的有效”，支持 JSON 持久化。"""

    def __init__(self, lessons: dict[tuple[str, str], Lesson] | None = None) -> None:
        self._lessons: dict[tuple[str, str], Lesson] = dict(lessons or {})

    def __len__(self) -> int:
        return len(self._lessons)

    def remember(
        self, task_type: str, *, issue_codes: Sequence[str], action: str, gain: float
    ) -> Lesson:
        """记录一次“用 ``action`` 处理 ``issue_codes``”的尝试结果（``gain`` 为相对历史最优的分数变化）。"""
        if not action:
            raise ValueError("action 不能为空")
        key = (task_type, action)
        now = _utc_now()
        lesson = self._lessons.get(key)
        if lesson is None:
            lesson = Lesson(
                task_type=task_type,
                action=action,
                guidance=describe_action(action),
                created_at=now,
                updated_at=now,
            )
            self._lessons[key] = lesson
        lesson.trials += 1
        for code in issue_codes:
            if code and code not in lesson.issue_codes:
                lesson.issue_codes.append(code)
        if gain > 0:
            lesson.successes += 1
        lesson.avg_gain = round((lesson.avg_gain * (lesson.trials - 1) + gain) / lesson.trials, 6)
        lesson.updated_at = now
        return lesson

    def recall(
        self,
        task_type: str,
        issue_codes: Sequence[str],
        *,
        limit: int = 2,
        min_success_rate: float = 0.5,
    ) -> list[Lesson]:
        """召回同类任务、命中相同问题码、且历史成功率达标的正向经验（按成功率/增益/试验数排序）。"""
        if limit <= 0:
            return []
        wanted = {code for code in issue_codes if code}
        if not wanted:
            return []
        candidates = [
            lesson
            for lesson in self._lessons.values()
            if lesson.task_type == task_type
            and lesson.successes > 0
            and lesson.success_rate >= min_success_rate
            and wanted.intersection(lesson.issue_codes)
        ]
        candidates.sort(key=lambda item: (item.success_rate, item.avg_gain, item.trials), reverse=True)
        return candidates[:limit]

    def get(self, task_type: str, action: str) -> Lesson | None:
        return self._lessons.get((task_type, action))

    def lessons(self) -> list[Lesson]:
        return sorted(self._lessons.values(), key=lambda item: (item.task_type, item.action))

    # ---- 持久化 ----

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": _MEMORY_FILE_VERSION,
            "lessons": [lesson.model_dump() for lesson in self.lessons()],
        }

    def save(self, path: str | Path) -> Path:
        """写入 JSON 文件（自动创建父目录），失败抛 :class:`MemoryStoreError`。"""
        target = Path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            raise MemoryStoreError(f"长期记忆写入失败：{target}（{exc}）", details={"path": str(target)}) from exc
        return target

    @classmethod
    def load(cls, path: str | Path) -> LongTermMemory:
        """从 JSON 文件加载；文件不存在返回空记忆，内容非法抛 :class:`MemoryStoreError`。"""
        source = Path(path)
        if not source.exists():
            return cls()
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            raw_lessons = payload.get("lessons") if isinstance(payload, dict) else None
            if not isinstance(raw_lessons, list):
                raise ValueError("缺少 lessons 列表")
            lessons: dict[tuple[str, str], Lesson] = {}
            for raw in raw_lessons:
                lesson = Lesson.model_validate(raw)
                lessons[(lesson.task_type, lesson.action)] = lesson
            return cls(lessons)
        except (OSError, ValueError, ReflexionError) as exc:
            raise MemoryStoreError(f"长期记忆读取失败：{source}（{exc}）", details={"path": str(source)}) from exc
