"""引擎测试：内置场景收敛、四类业务终止 + 三类防呆守卫、回退保护、降级与长期记忆复用。"""

from __future__ import annotations

import pytest

from fakes import (
    FakeClock,
    RaisingEvaluator,
    ScoreMapEvaluator,
    ScriptedActor,
    SlowReviseActor,
    StubReflector,
)
from reflexion_loop.actor import SimulatedActor
from reflexion_loop.engine import ReflexionEngine
from reflexion_loop.errors import ActorError, EvaluatorError
from reflexion_loop.evaluators import ResilientEvaluator, ScenarioRuleEvaluator
from reflexion_loop.factory import build_engine
from reflexion_loop.memory import LongTermMemory
from reflexion_loop.models import TaskSpec, TerminationReason
from reflexion_loop.reflector import RuleReflector
from reflexion_loop.scenarios import (
    build_copywriting_task,
    build_second_copywriting_task,
    build_sql_repair_task,
)
from reflexion_loop.trace import TraceRecorder

GOLDEN_SQL = (
    "SELECT channel, SUM(amount) AS total_amount FROM orders WHERE status = 'completed' "
    "AND created_at >= '2026-01-01' AND created_at < '2027-01-01' "
    "GROUP BY channel ORDER BY total_amount DESC LIMIT 5"
)


# ---------------------------------------------------------------------------
# 内置场景：分数逐轮提升并达标
# ---------------------------------------------------------------------------


def test_copywriting_demo_converges_with_score_staircase(make_settings) -> None:
    settings = make_settings(quality_threshold=0.90)
    result = build_engine(settings).run(build_copywriting_task())

    assert result.termination_reason is TerminationReason.QUALITY_MET
    assert result.guard_triggered is False
    assert [round(score, 4) for score in result.score_trace] == [0.15, 0.355, 0.68, 0.8856, 0.9833]
    assert all(later > earlier for earlier, later in zip(result.score_trace, result.score_trace[1:], strict=False))
    assert [record.action_applied for record in result.iterations[1:]] == [
        "add_cta",
        "add_keywords",
        "remove_forbidden",
        "add_engagement",
    ]
    assert result.best_iteration == 4
    assert result.best_score == pytest.approx(0.9833)
    assert result.total_improvement == pytest.approx(0.9833 - 0.15)
    assert result.reverted_count == 0
    for keyword in ("随手记", "自动记账", "3秒", "立即下载体验"):
        assert keyword in result.answer
    assert "最好" not in result.answer and "绝对" not in result.answer
    assert result.answer.startswith("✨ ")
    # 第 0 轮的 delta 即其分数；之后 delta = 与上一轮之差
    assert result.iterations[0].delta == pytest.approx(0.15)
    assert result.iterations[1].improvement == pytest.approx(0.205)
    assert result.iterations[-1].is_best is True
    assert result.tokens_used == sum(record.tokens_used for record in result.iterations)


def test_sql_repair_demo_converges_to_golden_query(make_settings) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=8)
    result = build_engine(settings).run(build_sql_repair_task())

    assert result.termination_reason is TerminationReason.QUALITY_MET
    assert [round(score, 4) for score in result.score_trace] == [0.1, 0.55, 0.7, 0.85, 1.0]
    assert [record.action_applied for record in result.iterations[1:]] == [
        "add_aggregation",
        "fix_date_range",
        "fix_order_desc",
        "add_limit",
    ]
    assert result.answer == GOLDEN_SQL
    assert result.iterations[-1].issues == []


# ---------------------------------------------------------------------------
# 业务终止条件
# ---------------------------------------------------------------------------


def test_quality_met_at_initial_candidate(make_engine, make_settings, generic_task: TaskSpec) -> None:
    engine = make_engine(["好答案"], {"好答案": 0.9}, settings=make_settings(quality_threshold=0.8))
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.QUALITY_MET
    assert len(result.iterations) == 1
    assert result.answer == "好答案"
    assert result.best_iteration == 0
    assert "达到质量阈值" in result.termination_detail


def test_max_iterations_reached_returns_best(make_engine, make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=3, patience=5)
    engine = make_engine(
        ["v0", "v1", "v2", "v3"], {"v0": 0.2, "v1": 0.5, "v2": 0.55, "v3": 0.99}, settings=settings
    )
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.MAX_ITERATIONS
    assert len(result.iterations) == 3
    assert result.answer == "v2"
    assert result.best_score == pytest.approx(0.55)
    assert "最大迭代上限" in result.termination_detail


def test_task_level_max_iterations_overrides_settings(make_engine, make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=8, patience=5)
    engine = make_engine(["v0", "v1", "v2"], {"v0": 0.1, "v1": 0.2, "v2": 0.3}, settings=settings)
    task = generic_task.model_copy(update={"max_iterations": 2})
    result = engine.run(task)
    assert result.termination_reason is TerminationReason.MAX_ITERATIONS
    assert len(result.iterations) == 2


def test_no_improvement_patience_stops_early(make_engine, make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=8, patience=2)
    engine = make_engine(
        ["v0", "v1", "v2", "v3"], {"v0": 0.30, "v1": 0.20, "v2": 0.25, "v3": 0.99}, settings=settings
    )
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.NO_IMPROVEMENT
    assert len(result.iterations) == 3  # 初始 + 连续 2 轮无改进
    assert result.answer == "v0"
    assert result.best_iteration == 0
    assert [record.reverted_to_best for record in result.iterations] == [False, True, True]
    assert result.reverted_count == 2
    assert "连续 2 轮无实质改进" in result.termination_detail


def test_budget_precheck_stops_before_exceeding(make_engine, make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=6, patience=5, token_budget=250)
    engine = make_engine(["v0", "v1", "v2"], {"v0": 0.2, "v1": 0.5, "v2": 0.8}, settings=settings, tokens_used=100)
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.BUDGET_EXHAUSTED
    assert len(result.iterations) == 2
    assert result.tokens_used == 200
    assert result.answer == "v1"
    assert "超出预算" in result.termination_detail


def test_single_oversized_call_triggers_budget_termination(
    make_engine, make_settings, generic_task: TaskSpec
) -> None:
    settings = make_settings(quality_threshold=0.95, token_budget=250)
    engine = make_engine(["v0", "v1"], {"v0": 0.2, "v1": 0.9}, settings=settings, tokens_used=300)
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.BUDGET_EXHAUSTED
    assert len(result.iterations) == 1
    assert result.tokens_used == 300


# ---------------------------------------------------------------------------
# 防呆守卫：循环检测 / 超时 / 生成失败降级
# ---------------------------------------------------------------------------


def test_loop_detected_when_actor_revisits_old_candidate(make_engine, make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=8, patience=5)
    engine = make_engine(["v0", "v1", "v0"], {"v0": 0.2, "v1": 0.5}, settings=settings)
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.LOOP_DETECTED
    assert result.guard_triggered is True
    assert len(result.iterations) == 3
    assert result.answer == "v1"
    assert "第 0 轮完全重复" in result.termination_detail


def test_loop_detected_when_actor_returns_identical_text(make_engine, make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=8, patience=5)
    engine = make_engine(["v0", "v0"], {"v0": 0.2}, settings=settings)
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.LOOP_DETECTED
    assert len(result.iterations) == 2
    assert result.answer == "v0"


def test_timeout_guard_with_fake_clock(make_settings, generic_task: TaskSpec) -> None:
    clock = FakeClock()
    settings = make_settings(quality_threshold=0.95, max_iterations=8, patience=5, run_timeout_s=5.0)
    actor = SlowReviseActor(["v0", "v1", "v2"], clock=clock, advance_s=10.0)
    engine = ReflexionEngine(
        settings,
        actor,
        ScoreMapEvaluator({"v0": 0.2, "v1": 0.4, "v2": 0.9}),
        StubReflector(),
        clock=clock,
    )
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.TIMEOUT
    assert result.guard_triggered is True
    assert len(result.iterations) == 2
    assert result.answer == "v1"
    assert result.duration_ms == pytest.approx(10_000.0)


def test_actor_error_during_revision_degrades_to_best(make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, patience=5)
    actor = ScriptedActor(["v0", ActorError("模拟网关 502")])
    engine = ReflexionEngine(settings, actor, ScoreMapEvaluator({"v0": 0.4}), StubReflector())
    result = engine.run(generic_task)
    assert result.termination_reason is TerminationReason.ACTOR_ERROR
    assert result.degraded is True
    assert result.guard_triggered is True
    assert result.answer == "v0"
    assert len(result.iterations) == 1
    assert "502" in result.termination_detail


def test_initial_actor_error_is_not_swallowed(make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings()
    actor = ScriptedActor([ActorError("初始生成失败")])
    engine = ReflexionEngine(settings, actor, ScoreMapEvaluator({}), StubReflector())
    with pytest.raises(ActorError) as excinfo:
        engine.run(generic_task)
    assert "初始生成失败" in excinfo.value.message


@pytest.mark.parametrize("candidate", ["   ", "x" * 150])
def test_blank_or_oversized_candidate_raises_actor_error(
    make_engine, make_settings, generic_task: TaskSpec, candidate: str
) -> None:
    engine = make_engine([candidate], {}, settings=make_settings(max_output_chars=100))
    with pytest.raises(ActorError):
        engine.run(generic_task)


# ---------------------------------------------------------------------------
# 回退保护、降级传播、记忆复用与 Trace
# ---------------------------------------------------------------------------


def test_engine_always_revises_from_historical_best(make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=4, patience=5)
    actor = ScriptedActor(["v0", "v1", "v2", "v3"])
    evaluator = ScoreMapEvaluator({"v0": 0.5, "v1": 0.3, "v2": 0.6, "v3": 0.4})
    engine = ReflexionEngine(settings, actor, evaluator, StubReflector())
    result = engine.run(generic_task)

    # v1 劣于 v0 → 回退；因此第 2 次改写仍以 v0 为基础；v2 刷新最优后第 3 次改写才基于 v2
    assert [call["previous"] for call in actor.revise_calls] == ["v0", "v0", "v2"]
    assert [record.reverted_to_best for record in result.iterations] == [False, True, False, True]
    assert result.termination_reason is TerminationReason.MAX_ITERATIONS
    assert result.answer == "v2"
    assert result.best_iteration == 2


def test_degraded_evaluator_is_propagated_to_result(make_settings, generic_task: TaskSpec) -> None:
    settings = make_settings(quality_threshold=0.95, max_iterations=2, patience=5)
    evaluator = ResilientEvaluator(
        RaisingEvaluator(EvaluatorError("主评估器不可用")),
        fallback=ScoreMapEvaluator({"v0": 0.2, "v1": 0.6}),
    )
    engine = ReflexionEngine(settings, ScriptedActor(["v0", "v1"]), evaluator, StubReflector())
    result = engine.run(generic_task)
    assert result.degraded is True
    assert all(record.degraded for record in result.iterations)
    assert all(record.evaluator == "fallback:fake:score_map" for record in result.iterations)
    assert result.termination_reason is TerminationReason.MAX_ITERATIONS
    assert result.answer == "v1"


def test_long_term_memory_is_reused_across_tasks(make_settings) -> None:
    memory = LongTermMemory()
    settings = make_settings(quality_threshold=0.90)
    engine = ReflexionEngine(
        settings, SimulatedActor(), ScenarioRuleEvaluator(), RuleReflector(), memory=memory
    )

    first = engine.run(build_copywriting_task())
    assert first.memory_hits == 0
    lesson = memory.get("copywriting", "add_keywords")
    assert lesson is not None
    assert lesson.trials == 1 and lesson.successes == 1

    second = engine.run(build_second_copywriting_task())
    assert second.memory_hits > 0
    assert second.termination_reason is TerminationReason.QUALITY_MET
    assert second.answer != first.answer
    first_plan = second.iterations[1].reflection
    assert first_plan is not None
    assert first_plan.lessons_applied
    assert first_plan.actions[0] == "add_keywords"  # 历史成功率最高的行动被提前
    assert "历史经验" in first_plan.instruction


def test_trace_recorder_captures_full_run(make_settings) -> None:
    settings = make_settings(quality_threshold=0.90)
    task = build_copywriting_task()
    tracer = TraceRecorder(task.task_id, task.task_type)
    result = build_engine(settings).run(task, tracer=tracer)

    kinds = [event.kind for event in tracer.events]
    assert kinds[0] == "run_started"
    assert kinds[-1] == "terminated"
    assert kinds.count("iteration") == len(result.iterations) == 5
    assert kinds.count("reflection") == 4
    assert len(tracer.events) == 11
    assert [event.seq for event in tracer.events] == list(range(1, 12))

    first_reflection = next(event for event in tracer.events if event.kind == "reflection")
    assert first_reflection.data["actions"][0] == "add_cta"
    assert first_reflection.data["instruction"]

    terminated = tracer.events[-1]
    assert terminated.data["termination_reason"] == "quality_met"
    assert terminated.data["best_score"] == pytest.approx(0.9833)
    assert terminated.data["evaluations"] == 5
