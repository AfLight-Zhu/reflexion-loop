"""记忆模块测试：短期历史统计、长期经验召回与 JSON 持久化。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from reflexion_loop.actions import describe_action
from reflexion_loop.errors import MemoryStoreError
from reflexion_loop.memory import LongTermMemory, ShortTermMemory, normalize_candidate
from reflexion_loop.models import IterationRecord


def _record(iteration: int, score: float, text: str | None = None, **extra: object) -> IterationRecord:
    return IterationRecord(
        iteration=iteration,
        candidate=text or f"候选-{iteration}",
        score=score,
        **extra,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# 短期记忆
# ---------------------------------------------------------------------------


def test_short_term_memory_tracks_best_and_streak() -> None:
    memory = ShortTermMemory(min_improvement=0.01)
    assert memory.append(_record(0, 0.30)) is True
    assert memory.append(_record(1, 0.50)) is True
    assert memory.append(_record(2, 0.40)) is False
    assert memory.append(_record(3, 0.505)) is False  # 提升 0.005 < 0.01，不算实质改进
    assert memory.append(_record(4, 0.60)) is True

    assert memory.best is not None and memory.best.iteration == 4
    assert memory.best_score == pytest.approx(0.60)
    assert memory.latest is not None and memory.latest.iteration == 4
    assert memory.non_improving_streak == 0
    assert len(memory) == 5
    assert [record.iteration for record in memory.records] == [0, 1, 2, 3, 4]


def test_short_term_memory_counts_ties_as_non_improving() -> None:
    memory = ShortTermMemory()
    memory.append(_record(0, 0.30))
    assert memory.append(_record(1, 0.30)) is False
    assert memory.append(_record(2, 0.31)) is False  # 提升 0.01 不大于 min_improvement
    assert memory.non_improving_streak == 2
    assert memory.best is not None and memory.best.iteration == 0


def test_short_term_memory_seen_iteration_normalizes_text() -> None:
    memory = ShortTermMemory()
    memory.record_candidate("Hello   World\n", 0)
    memory.record_candidate("hello world", 3)  # 首次出现已登记，不应覆盖
    assert memory.seen_iteration("  hello world ") == 0
    assert memory.seen_iteration("hello   WORLD") == 0
    assert memory.seen_iteration("完全不同的内容") is None
    assert normalize_candidate(" A\tB ") == "a b"


def test_short_term_memory_rejects_negative_min_improvement() -> None:
    with pytest.raises(ValueError):
        ShortTermMemory(min_improvement=-0.1)


# ---------------------------------------------------------------------------
# 长期记忆
# ---------------------------------------------------------------------------


def test_remember_builds_lesson_with_generic_guidance() -> None:
    memory = LongTermMemory()
    lesson = memory.remember("copywriting", issue_codes=["missing_cta", "missing_cta"], action="add_cta", gain=0.2)
    assert lesson.id == "copywriting:add_cta"
    assert lesson.guidance == describe_action("add_cta")
    assert lesson.issue_codes == ["missing_cta"]
    assert lesson.trials == 1 and lesson.successes == 1
    assert lesson.avg_gain == pytest.approx(0.2)
    assert len(memory) == 1
    assert memory.get("copywriting", "add_cta") is lesson


def test_remember_updates_running_statistics() -> None:
    memory = LongTermMemory()
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_cta", gain=0.2)
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_cta", gain=-0.1)
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_cta", gain=0.6)
    lesson = memory.get("copywriting", "add_cta")
    assert lesson is not None
    assert lesson.trials == 3 and lesson.successes == 2
    assert lesson.success_rate == pytest.approx(2 / 3)
    assert lesson.avg_gain == pytest.approx((0.2 - 0.1 + 0.6) / 3, abs=1e-6)


def test_remember_rejects_empty_action() -> None:
    with pytest.raises(ValueError):
        LongTermMemory().remember("copywriting", issue_codes=["missing_cta"], action="", gain=0.1)


def test_recall_only_returns_validated_experience_of_same_task_type() -> None:
    memory = LongTermMemory()
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_cta", gain=0.2)
    memory.remember("sql_repair", issue_codes=["missing_cta"], action="add_cta", gain=0.2)
    memory.remember("copywriting", issue_codes=["missing_keyword"], action="add_keywords", gain=-0.05)

    recalled = memory.recall("copywriting", ["missing_cta", "missing_keyword"])
    assert [lesson.id for lesson in recalled] == ["copywriting:add_cta"]

    # 没有任何成功记录的行动不会被召回
    assert memory.recall("copywriting", ["missing_keyword"]) == []
    # 问题码对不上不召回
    assert memory.recall("copywriting", ["hard_to_read"]) == []
    # 问题码为空不召回
    assert memory.recall("copywriting", []) == []


def test_recall_orders_by_success_rate_then_gain_and_respects_limit() -> None:
    memory = LongTermMemory()
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_cta", gain=0.1)
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_cta", gain=-0.1)  # 成功率降到 0.5
    memory.remember("copywriting", issue_codes=["missing_keyword"], action="add_keywords", gain=0.3)
    memory.remember("copywriting", issue_codes=["missing_engagement"], action="add_engagement", gain=0.15)
    memory.remember("copywriting", issue_codes=["missing_engagement"], action="add_engagement", gain=0.15)

    codes = ["missing_cta", "missing_keyword", "missing_engagement"]
    recalled = memory.recall("copywriting", codes)
    assert [lesson.action for lesson in recalled] == ["add_keywords", "add_engagement"]
    assert [lesson.action for lesson in memory.recall("copywriting", codes, limit=3)] == [
        "add_keywords",
        "add_engagement",
        "add_cta",
    ]
    assert memory.recall("copywriting", codes, limit=0) == []


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    memory = LongTermMemory()
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_cta", gain=0.2)
    memory.remember("sql_repair", issue_codes=["missing_limit"], action="add_limit", gain=0.15)
    target = tmp_path / "nested" / "lessons.json"

    saved_path = memory.save(target)
    assert saved_path == target
    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw["version"] == 1
    assert len(raw["lessons"]) == 2

    restored = LongTermMemory.load(target)
    assert len(restored) == 2
    lesson = restored.get("copywriting", "add_cta")
    assert lesson is not None
    assert lesson.trials == 1 and lesson.successes == 1
    assert lesson.avg_gain == pytest.approx(0.2)


def test_load_missing_file_returns_empty_memory(tmp_path: Path) -> None:
    memory = LongTermMemory.load(tmp_path / "not-exists.json")
    assert len(memory) == 0


@pytest.mark.parametrize(
    "payload",
    [
        "{不是合法 JSON",
        '{"version": 1, "lessons": {"a": 1}}',
        '{"version": 1, "lessons": [{"task_type": "x"}]}',
    ],
)
def test_load_corrupted_file_raises_memory_store_error(tmp_path: Path, payload: str) -> None:
    path = tmp_path / "corrupted.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(MemoryStoreError) as excinfo:
        LongTermMemory.load(path)
    assert excinfo.value.code == "memory_store_error"


def test_save_to_directory_path_raises_memory_store_error(tmp_path: Path) -> None:
    with pytest.raises(MemoryStoreError):
        LongTermMemory().save(tmp_path)
