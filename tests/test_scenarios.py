"""场景构造与领域模型边界校验测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from reflexion_loop.models import (
    EvaluationResult,
    IterationRecord,
    LoopResult,
    Reflection,
    TaskSpec,
    TerminationReason,
)
from reflexion_loop.scenarios import (
    SCENARIO_BUILDERS,
    build_copywriting_task,
    build_second_copywriting_task,
    build_sql_repair_task,
)


def test_scenario_registry_exposes_two_demos() -> None:
    assert sorted(SCENARIO_BUILDERS) == ["copywriting", "sql_repair"]
    assert SCENARIO_BUILDERS["copywriting"]().task_type == "copywriting"
    assert SCENARIO_BUILDERS["sql_repair"]().task_type == "sql_repair"


def test_copywriting_task_rules_and_goal() -> None:
    task = build_copywriting_task()
    assert task.task_id == "copywriting-001"
    assert task.rules["must_include"] == ["随手记", "自动记账", "3秒"]
    assert task.rules["min_chars"] == 60 and task.rules["max_chars"] == 140
    assert "随手记" in task.goal and "emoji" in task.goal
    assert task.metadata["product"] == "随手记"


def test_second_copywriting_task_has_its_own_keywords() -> None:
    first = build_copywriting_task()
    second = build_second_copywriting_task()
    assert second.task_id == "copywriting-002"
    assert second.rules["must_include"] == ["轻记账", "一键导入", "3秒对账"]
    assert second.rules["must_include"] != first.rules["must_include"]
    # 规则字典必须互不共享，修改一个不影响另一个
    second.rules["must_include"].append("测试")
    assert first.rules["must_include"] == ["随手记", "自动记账", "3秒"]


def test_sql_task_rules() -> None:
    task = build_sql_repair_task()
    assert task.task_type == "sql_repair"
    assert task.rules["top_n"] == 5
    assert task.rules["alias"] == "total_amount"
    assert task.rules["date_from"] == "2026-01-01"
    assert "Top 5" in task.goal or "前 5 名" in task.goal


@pytest.mark.parametrize("field", ["task_id", "task_type", "goal"])
def test_task_spec_rejects_blank_fields(field: str) -> None:
    payload = {"task_id": "t-1", "task_type": "copywriting", "goal": "写文案"}
    payload[field] = "   "
    with pytest.raises(ValidationError):
        TaskSpec(**payload)


def test_task_spec_forbids_unknown_fields_and_bad_iterations() -> None:
    with pytest.raises(ValidationError):
        TaskSpec(task_id="t", task_type="copywriting", goal="g", unknown_field=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        TaskSpec(task_id="t", task_type="copywriting", goal="g", max_iterations=0)


@pytest.mark.parametrize("score", [-0.1, 1.01])
def test_evaluation_result_rejects_out_of_range_score(score: float) -> None:
    with pytest.raises(ValidationError):
        EvaluationResult(score=score)


@pytest.mark.parametrize("field", ["diagnosis", "instruction"])
def test_reflection_rejects_blank_text(field: str) -> None:
    payload = {"diagnosis": "诊断", "instruction": "指令"}
    payload[field] = "  "
    with pytest.raises(ValidationError):
        Reflection(**payload)


def test_termination_reason_guard_classification() -> None:
    assert {reason for reason in TerminationReason if reason.is_guard} == {
        TerminationReason.LOOP_DETECTED,
        TerminationReason.TIMEOUT,
        TerminationReason.ACTOR_ERROR,
    }


def test_loop_result_helpers() -> None:
    result = LoopResult(
        task_id="t-1",
        task_type="generic",
        answer="最终版",
        best_score=0.8,
        best_iteration=2,
        initial_score=0.2,
        termination_reason=TerminationReason.QUALITY_MET,
        iterations=[
            IterationRecord(iteration=0, candidate="v0", score=0.2, delta=0.2, improvement=0.2, is_best=True),
            IterationRecord(
                iteration=1, candidate="v1", score=0.1, delta=-0.1, improvement=-0.1, reverted_to_best=True
            ),
            IterationRecord(iteration=2, candidate="v2", score=0.8, delta=0.7, improvement=0.7, is_best=True),
        ],
    )
    assert result.score_trace == [0.2, 0.1, 0.8]
    assert result.best_trace == [0.2, 0.2, 0.8]
    assert result.total_improvement == pytest.approx(0.6)
    assert result.guard_triggered is False
    assert result.reverted_count == 1
    assert result.model_dump(mode="json")["termination_reason"] == "quality_met"
