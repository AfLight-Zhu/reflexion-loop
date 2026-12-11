"""Actor 测试：离线 SimulatedActor 的动作语义、LLM Actor 的 prompt 与错误处理。"""

from __future__ import annotations

import pytest

from reflexion_loop.actor import (
    LLMActor,
    SimulatedActor,
    build_initial_prompt,
    build_revision_prompt,
)
from reflexion_loop.errors import ActorError
from reflexion_loop.models import IterationRecord, Reflection, TaskSpec
from reflexion_loop.providers import MockLLMProvider
from reflexion_loop.scenarios import build_copywriting_task, build_sql_repair_task

WEAK_DRAFT = (
    "我们公司推出了全行业最好的记账软件，功能强大，绝对能帮你轻松管理日常开销、规划每月预算、"
    "养成储蓄习惯，欢迎大家多多了解并推荐给身边的朋友们。"
)


def _reflection(*actions: str) -> Reflection:
    return Reflection(diagnosis="诊断", instruction="改进指令", actions=list(actions))


# ---------------------------------------------------------------------------
# SimulatedActor · 文案场景
# ---------------------------------------------------------------------------


def test_simulated_actor_generates_weak_copy_draft() -> None:
    output = SimulatedActor().generate(build_copywriting_task())
    assert output.text == WEAK_DRAFT
    assert output.source == "simulated"
    assert output.tokens_used > 0


def test_copy_action_add_cta() -> None:
    revise = SimulatedActor().revise
    output = revise(
        build_copywriting_task(), previous=WEAK_DRAFT, reflection=_reflection("add_cta"), history=[]
    )
    assert output.text.startswith(WEAK_DRAFT)
    assert output.text.endswith("立即下载体验，轻松管理每一笔开销！")


def test_copy_action_add_keywords_uses_template() -> None:
    output = SimulatedActor().revise(
        build_copywriting_task(), previous=WEAK_DRAFT, reflection=_reflection("add_keywords"), history=[]
    )
    for keyword in ("随手记", "自动记账", "3秒"):
        assert keyword in output.text
    assert output.text.endswith("「随手记」支持自动记账，3秒完成一笔记录。")


def test_copy_action_remove_forbidden() -> None:
    output = SimulatedActor().revise(
        build_copywriting_task(), previous=WEAK_DRAFT, reflection=_reflection("remove_forbidden"), history=[]
    )
    assert "最好" not in output.text
    assert "绝对" not in output.text
    assert "全行业记账软件" in output.text


def test_copy_action_add_engagement_is_idempotent() -> None:
    actor = SimulatedActor()
    once = actor.revise(
        build_copywriting_task(), previous=WEAK_DRAFT, reflection=_reflection("add_engagement"), history=[]
    )
    twice = actor.revise(
        build_copywriting_task(), previous=once.text, reflection=_reflection("add_engagement"), history=[]
    )
    assert once.text.startswith("✨ ")
    assert twice.text == once.text


def test_copy_action_improve_readability_splits_sentences() -> None:
    output = SimulatedActor().revise(
        build_copywriting_task(), previous=WEAK_DRAFT, reflection=_reflection("improve_readability"), history=[]
    )
    assert output.text.count("。") == WEAK_DRAFT.count("。") + 1
    assert "，绝对能帮你" not in output.text  # 中间的逗号被替换为句号


def test_copy_action_expand_and_trim_length() -> None:
    actor = SimulatedActor()
    task = build_copywriting_task()
    short_text = "全新记账软件上线。"
    expanded = actor.revise(task, previous=short_text, reflection=_reflection("expand_length"), history=[])
    assert len(expanded.text) > len(short_text)
    long_text = WEAK_DRAFT * 3
    trimmed = actor.revise(task, previous=long_text, reflection=_reflection("trim_length"), history=[])
    assert 60 <= len(trimmed.text) <= 140
    assert trimmed.text.endswith("。")


def test_copy_action_unknown_falls_back_to_unchanged() -> None:
    output = SimulatedActor().revise(
        build_copywriting_task(), previous=WEAK_DRAFT, reflection=_reflection("revise_general"), history=[]
    )
    assert output.text == WEAK_DRAFT


# ---------------------------------------------------------------------------
# SimulatedActor · SQL 场景
# ---------------------------------------------------------------------------


def test_sql_draft_is_broken_query() -> None:
    output = SimulatedActor().generate(build_sql_repair_task())
    assert output.text == (
        "SELECT order_id, channel, amount FROM orders WHERE status = 'completed' "
        "AND YEAR(created_at) = 2026 ORDER BY amount"
    )


def test_sql_actions_chain_to_golden_query() -> None:
    actor = SimulatedActor()
    task = build_sql_repair_task()
    sql = actor.generate(task).text
    for action in ("add_aggregation", "fix_date_range", "fix_order_desc", "add_limit"):
        sql = actor.revise(task, previous=sql, reflection=_reflection(action), history=[]).text
    assert sql == (
        "SELECT channel, SUM(amount) AS total_amount FROM orders WHERE status = 'completed' "
        "AND created_at >= '2026-01-01' AND created_at < '2027-01-01' "
        "GROUP BY channel ORDER BY total_amount DESC LIMIT 5"
    )


def test_sql_actions_are_idempotent() -> None:
    actor = SimulatedActor()
    task = build_sql_repair_task()
    sql = actor.generate(task).text
    for action in ("fix_order_desc", "add_limit", "fix_date_range"):
        once = actor.revise(task, previous=sql, reflection=_reflection(action), history=[]).text
        twice = actor.revise(task, previous=once, reflection=_reflection(action), history=[]).text
        assert once == twice
        sql = once


def test_sql_add_status_filter_when_missing() -> None:
    actor = SimulatedActor()
    task = build_sql_repair_task()
    sql = "SELECT channel, SUM(amount) AS total_amount FROM orders GROUP BY channel"
    fixed = actor.revise(task, previous=sql, reflection=_reflection("add_status_filter"), history=[]).text
    assert "status = 'completed'" in fixed
    assert "WHERE status = 'completed'" in fixed


def test_simulated_actor_rejects_unknown_task_type() -> None:
    actor = SimulatedActor()
    task = TaskSpec(task_id="t", task_type="translation", goal="翻译")
    with pytest.raises(ActorError):
        actor.generate(task)
    with pytest.raises(ActorError):
        actor.revise(task, previous="x", reflection=_reflection("add_cta"), history=[])


# ---------------------------------------------------------------------------
# LLMActor
# ---------------------------------------------------------------------------


def test_llm_actor_generate_and_revise_use_provider() -> None:
    provider = MockLLMProvider(["第一版结果", "改进后的结果"])
    actor = LLMActor(provider)
    task = build_copywriting_task()

    first = actor.generate(task)
    assert first.text == "第一版结果"
    assert first.source.startswith("llm:")
    assert first.tokens_used > 0
    assert "任务目标" in provider.calls[0][1].content

    history = [IterationRecord(iteration=0, candidate="第一版结果", score=0.2)]
    revised = actor.revise(task, previous="第一版结果", reflection=_reflection("add_cta"), history=history)
    assert revised.text == "改进后的结果"
    prompt = provider.calls[1][1].content
    assert "第一版结果" in prompt
    assert "改进指令" in prompt
    assert "最近尝试记录" in prompt


def test_llm_actor_wraps_provider_error() -> None:
    actor = LLMActor(MockLLMProvider([]))
    with pytest.raises(ActorError) as excinfo:
        actor.generate(build_copywriting_task())
    assert excinfo.value.code == "actor_error"


def test_llm_actor_rejects_blank_response() -> None:
    actor = LLMActor(MockLLMProvider(["   \n "]))
    with pytest.raises(ActorError):
        actor.generate(build_copywriting_task())


def test_prompt_builders_render_task_fields() -> None:
    task = build_copywriting_task()
    initial = build_initial_prompt(task)
    assert task.goal in initial
    assert "约束与评估要点" in initial
    revised = build_revision_prompt(
        task,
        previous="旧版本",
        reflection=_reflection("add_cta"),
        history=[IterationRecord(iteration=0, candidate="旧版本", score=0.2)],
    )
    assert "旧版本" in revised
    assert "第 0 轮" in revised
    assert "完整的新版本" in revised
