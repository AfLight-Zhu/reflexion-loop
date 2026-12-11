"""评估器测试：规则打分（文案 / SQL）、边界校验、LLM 评估与降级兜底。"""

from __future__ import annotations

import pytest

from fakes import RaisingEvaluator
from reflexion_loop.errors import EvaluatorError, TaskValidationError
from reflexion_loop.evaluators import (
    CopywritingEvaluator,
    LLMEvaluator,
    ResilientEvaluator,
    ScenarioRuleEvaluator,
)
from reflexion_loop.models import TaskSpec
from reflexion_loop.providers import MockLLMProvider
from reflexion_loop.scenarios import build_copywriting_task, build_sql_repair_task

GOLDEN_COPY = (
    "✨ 月底总不知道钱花哪了？「随手记」帮你自动记账，3秒记一笔。"
    "每月自动生成报表，超省心。立即下载体验，开启轻松记账生活！"
)
WEAK_DRAFT = (
    "我们公司推出了全行业最好的记账软件，功能强大，绝对能帮你轻松管理日常开销、规划每月预算、"
    "养成储蓄习惯，欢迎大家多多了解并推荐给身边的朋友们。"
)
BROKEN_SQL = (
    "SELECT order_id, channel, amount FROM orders WHERE status = 'completed' "
    "AND YEAR(created_at) = 2026 ORDER BY amount"
)
GOLDEN_SQL = (
    "SELECT channel, SUM(amount) AS total_amount FROM orders WHERE status = 'completed' "
    "AND created_at >= '2026-01-01' AND created_at < '2027-01-01' "
    "GROUP BY channel ORDER BY total_amount DESC LIMIT 5"
)


# ---------------------------------------------------------------------------
# 文案规则评估器
# ---------------------------------------------------------------------------


def test_copywriting_golden_copy_scores_full() -> None:
    task = build_copywriting_task()
    result = CopywritingEvaluator().evaluate(task, GOLDEN_COPY)
    assert 60 <= len(GOLDEN_COPY) <= 140
    assert result.score == pytest.approx(1.0)
    assert result.issues == []
    assert all(value == pytest.approx(1.0) for value in result.rubric.values())
    assert result.evaluator == "rule:copywriting"


def test_copywriting_weak_draft_detects_all_issue_types() -> None:
    result = CopywritingEvaluator().evaluate(build_copywriting_task(), WEAK_DRAFT)
    codes = [issue.code for issue in result.issues]
    assert result.score == pytest.approx(0.15)
    assert codes.count("missing_keyword") == 3
    assert codes.count("forbidden_word") == 2
    assert {"missing_cta", "missing_engagement", "hard_to_read"} <= set(codes)
    assert result.rubric["length"] == pytest.approx(1.0)
    assert result.rubric["compliance"] == pytest.approx(0.0)
    assert result.rubric["keywords"] == pytest.approx(0.0)


def test_copywriting_issues_sorted_by_weight_desc() -> None:
    result = CopywritingEvaluator().evaluate(build_copywriting_task(), WEAK_DRAFT)
    weights = [issue.weight for issue in result.issues]
    assert weights == sorted(weights, reverse=True)
    assert result.issues[0].code == "missing_cta"
    assert {issue.detail["keyword"] for issue in result.issues if issue.code == "missing_keyword"} == {
        "随手记",
        "自动记账",
        "3秒",
    }


def test_copywriting_too_long_reports_issue() -> None:
    bloated = GOLDEN_COPY + "。" * 100
    result = CopywritingEvaluator().evaluate(build_copywriting_task(), bloated)
    codes = [issue.code for issue in result.issues]
    assert "too_long" in codes
    assert result.rubric["length"] < 1.0
    assert result.score < 1.0


def test_copywriting_missing_rules_raise_task_validation_error() -> None:
    task = TaskSpec(task_id="bad", task_type="copywriting", goal="写文案", rules={"min_chars": 60})
    with pytest.raises(TaskValidationError) as excinfo:
        CopywritingEvaluator().evaluate(task, GOLDEN_COPY)
    assert excinfo.value.code == "task_validation_error"


def test_copywriting_invalid_rule_type_raises() -> None:
    task = build_copywriting_task()
    task.rules["min_chars"] = "60"
    with pytest.raises(TaskValidationError):
        CopywritingEvaluator().evaluate(task, GOLDEN_COPY)


@pytest.mark.parametrize("candidate", ["", "   \n  "])
def test_evaluators_reject_empty_candidate(candidate: str) -> None:
    with pytest.raises(EvaluatorError):
        CopywritingEvaluator().evaluate(build_copywriting_task(), candidate)
    with pytest.raises(EvaluatorError):
        ScenarioRuleEvaluator().evaluate(build_sql_repair_task(), candidate)


def test_scenario_evaluator_unknown_task_type_raises() -> None:
    task = TaskSpec(task_id="x", task_type="translation", goal="翻译")
    with pytest.raises(EvaluatorError) as excinfo:
        ScenarioRuleEvaluator().evaluate(task, "任意候选")
    assert "supported" in excinfo.value.details


# ---------------------------------------------------------------------------
# SQL 规则评估器
# ---------------------------------------------------------------------------


def test_sql_broken_query_scores_low_and_lists_issues() -> None:
    result = ScenarioRuleEvaluator().evaluate(build_sql_repair_task(), BROKEN_SQL)
    assert result.score == pytest.approx(0.10)
    assert [issue.code for issue in result.issues] == [
        "missing_aggregation",
        "non_sargable_date_filter",
        "missing_order_desc",
        "missing_limit",
    ]
    assert result.rubric["status_filter"] == pytest.approx(1.0)


def test_sql_aggregated_only_scores_partial() -> None:
    aggregated = (
        "SELECT channel, SUM(amount) AS total_amount FROM orders WHERE status = 'completed' "
        "AND YEAR(created_at) = 2026 GROUP BY channel ORDER BY amount"
    )
    result = ScenarioRuleEvaluator().evaluate(build_sql_repair_task(), aggregated)
    assert result.score == pytest.approx(0.55)
    assert result.rubric["aggregation"] == pytest.approx(1.0)
    assert "missing_aggregation" not in [issue.code for issue in result.issues]


def test_sql_golden_query_scores_full() -> None:
    result = ScenarioRuleEvaluator().evaluate(build_sql_repair_task(), GOLDEN_SQL)
    assert result.score == pytest.approx(1.0)
    assert result.issues == []
    assert result.evaluator == "rule:sql_repair"


@pytest.mark.parametrize(
    "sql",
    ["DROP TABLE orders", "DELETE FROM orders WHERE status = 'completed'", "SELECT 1; UPDATE orders SET amount = 0"],
)
def test_sql_unsafe_statement_scores_zero(sql: str) -> None:
    result = ScenarioRuleEvaluator().evaluate(build_sql_repair_task(), sql)
    assert result.score == 0.0
    assert [issue.code for issue in result.issues] == ["unsafe_statement"]


def test_sql_missing_rules_raise_task_validation_error() -> None:
    task = TaskSpec(task_id="bad-sql", task_type="sql_repair", goal="修 SQL", rules={})
    with pytest.raises(TaskValidationError):
        ScenarioRuleEvaluator().evaluate(task, GOLDEN_SQL)


def test_sql_select_star_counts_as_missing_aggregation() -> None:
    sql = (
        "SELECT * FROM orders WHERE status = 'completed' AND created_at >= '2026-01-01' "
        "AND created_at < '2027-01-01' GROUP BY channel ORDER BY total_amount DESC LIMIT 5"
    )
    result = ScenarioRuleEvaluator().evaluate(build_sql_repair_task(), sql)
    assert result.rubric["aggregation"] == pytest.approx(0.0)
    assert "missing_aggregation" in [issue.code for issue in result.issues]


# ---------------------------------------------------------------------------
# LLM 评估器与降级封装
# ---------------------------------------------------------------------------


def test_llm_evaluator_parses_fenced_json() -> None:
    payload = (
        "```json\n"
        '{"score": 0.8, "rubric": {"hook": 0.8}, '
        '"issues": [{"code": "weak_hook", "message": "开头不够抓人", "weight": 0.2, "suggestion": "用提问开头"}], '
        '"rationale": "整体不错"}\n```'
    )
    provider = MockLLMProvider([payload])
    result = LLMEvaluator(provider, fallback=CopywritingEvaluator()).evaluate(build_copywriting_task(), GOLDEN_COPY)
    assert result.score == pytest.approx(0.8)
    assert result.degraded is False
    assert result.evaluator == "llm"
    assert [issue.code for issue in result.issues] == ["weak_hook"]
    assert result.issues[0].weight == pytest.approx(0.2)
    assert result.tokens_used > 0
    prompt = provider.calls[0][1].content
    assert "待评估候选" in prompt
    assert task_goal_fragment(build_copywriting_task()) in prompt


def task_goal_fragment(task: TaskSpec) -> str:
    return task.goal[:12]


@pytest.mark.parametrize(
    "bad_output",
    ["我觉得还不错，大概 8 分", '{"score": 1.8}', '{"score": "high"}', '{"score": 0.5, "issues": "not-a-list"}', "{}"],
)
def test_llm_evaluator_falls_back_on_unparsable_output(bad_output: str) -> None:
    provider = MockLLMProvider([bad_output])
    result = LLMEvaluator(provider, fallback=CopywritingEvaluator()).evaluate(build_copywriting_task(), WEAK_DRAFT)
    assert result.degraded is True
    assert result.evaluator == "fallback:rule:copywriting"
    assert result.score == pytest.approx(0.15)
    assert "降级" in result.rationale


def test_llm_evaluator_falls_back_on_provider_error() -> None:
    provider = MockLLMProvider([])  # 队列为空且无默认回复 → 抛 ProviderError
    result = LLMEvaluator(provider, fallback=CopywritingEvaluator()).evaluate(build_copywriting_task(), WEAK_DRAFT)
    assert result.degraded is True
    assert result.evaluator.startswith("fallback:")
    assert result.score == pytest.approx(0.15)


def test_llm_evaluator_raises_when_fallback_also_fails() -> None:
    provider = MockLLMProvider([])
    evaluator = LLMEvaluator(provider, fallback=RaisingEvaluator(EvaluatorError("兜底也挂了")))
    with pytest.raises(EvaluatorError) as excinfo:
        evaluator.evaluate(build_copywriting_task(), WEAK_DRAFT)
    assert "兜底评估器也失败" in excinfo.value.message


def test_resilient_evaluator_uses_fallback_when_primary_raises() -> None:
    primary = RaisingEvaluator(EvaluatorError("主评估器超时"))
    result = ResilientEvaluator(primary, fallback=CopywritingEvaluator()).evaluate(
        build_copywriting_task(), WEAK_DRAFT
    )
    assert result.degraded is True
    assert result.evaluator == "fallback:rule:copywriting"
    assert result.score == pytest.approx(0.15)
    assert "主评估器" in result.rationale


def test_resilient_evaluator_passes_through_primary_result() -> None:
    provider = MockLLMProvider(['{"score": 0.66, "issues": [], "rationale": "ok"}'])
    primary = LLMEvaluator(provider, fallback=CopywritingEvaluator())
    result = ResilientEvaluator(primary, fallback=CopywritingEvaluator()).evaluate(
        build_copywriting_task(), GOLDEN_COPY
    )
    assert result.degraded is False
    assert result.evaluator == "llm"
    assert result.score == pytest.approx(0.66)
