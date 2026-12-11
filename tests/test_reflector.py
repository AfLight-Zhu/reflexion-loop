"""Reflector 测试：问题 → 行动映射、失败行动降级、兜底重写、长期记忆融合、LLM 回落。"""

from __future__ import annotations

import pytest

from reflexion_loop.actions import FALLBACK_ACTION
from reflexion_loop.evaluators import CopywritingEvaluator
from reflexion_loop.memory import LongTermMemory
from reflexion_loop.models import EvaluationResult, Issue, IterationRecord
from reflexion_loop.providers import MockLLMProvider
from reflexion_loop.reflector import LLMReflector, RuleReflector
from reflexion_loop.scenarios import build_copywriting_task

WEAK_DRAFT = (
    "我们公司推出了全行业最好的记账软件，功能强大，绝对能帮你轻松管理日常开销、规划每月预算、"
    "养成储蓄习惯，欢迎大家多多了解并推荐给身边的朋友们。"
)


@pytest.fixture
def copy_task():
    return build_copywriting_task()


@pytest.fixture
def weak_evaluation(copy_task):
    return CopywritingEvaluator().evaluate(copy_task, WEAK_DRAFT)


def test_rule_reflector_maps_issues_to_prioritized_actions(copy_task, weak_evaluation) -> None:
    reflection = RuleReflector().reflect(copy_task, evaluation=weak_evaluation)
    assert reflection.actions == ["add_cta", "add_keywords", "remove_forbidden", "add_engagement"]
    assert reflection.focus_issue == "missing_cta"
    assert reflection.source == "rule"
    assert "0.1500" in reflection.diagnosis
    assert "1. [add_cta]" in reflection.instruction
    assert "输出完整的新版本" in reflection.instruction
    assert reflection.lessons_applied == []


def test_rule_reflector_demotes_previously_failed_action(copy_task, weak_evaluation) -> None:
    failed = IterationRecord(
        iteration=1,
        candidate="某个没改好的版本",
        score=0.10,
        delta=-0.05,
        improvement=-0.05,
        action_applied="add_cta",
    )
    reflection = RuleReflector().reflect(copy_task, evaluation=weak_evaluation, history=[failed])
    # 还有足够多的未尝试行动时，验证无效的 add_cta 直接让位
    assert reflection.actions == [
        "add_keywords",
        "remove_forbidden",
        "add_engagement",
        "improve_readability",
    ]
    assert "add_cta" not in reflection.actions


def test_rule_reflector_keeps_failed_action_as_last_resort(copy_task) -> None:
    evaluation = EvaluationResult(
        score=0.4,
        issues=[
            Issue(code="missing_cta", message="缺少 CTA", weight=0.15),
            Issue(code="missing_engagement", message="缺少 emoji", weight=0.10),
        ],
    )
    failed = IterationRecord(
        iteration=1,
        candidate="某个没改好的版本",
        score=0.1,
        delta=-0.05,
        improvement=-0.05,
        action_applied="add_cta",
    )
    reflection = RuleReflector().reflect(copy_task, evaluation=evaluation, history=[failed])
    # 只剩一个未尝试行动时，先试新的，失败过的 add_cta 退居末尾兜底而不是被丢弃
    assert reflection.actions == ["add_engagement", "add_cta"]


def test_rule_reflector_keeps_action_order_when_history_improved(copy_task, weak_evaluation) -> None:
    improved = IterationRecord(
        iteration=1, candidate="改好一点的版本", score=0.35, delta=0.2, improvement=0.2, action_applied="add_cta"
    )
    reflection = RuleReflector().reflect(copy_task, evaluation=weak_evaluation, history=[improved])
    assert reflection.actions[0] == "add_cta"


def test_rule_reflector_unknown_issue_falls_back_to_general_rewrite(copy_task) -> None:
    evaluation = EvaluationResult(
        score=0.4,
        issues=[Issue(code="vague_style_issue", message="风格不够统一", weight=0.3)],
        rationale="整体表达不行",
    )
    reflection = RuleReflector().reflect(copy_task, evaluation=evaluation)
    assert reflection.actions == [FALLBACK_ACTION]
    assert reflection.focus_issue == "vague_style_issue"
    assert "整体表达不行" in reflection.instruction
    assert "风格不够统一" in reflection.instruction


def test_rule_reflector_without_issues_falls_back(copy_task) -> None:
    evaluation = EvaluationResult(score=0.5, issues=[], rationale="评估器未给出细节")
    reflection = RuleReflector().reflect(copy_task, evaluation=evaluation)
    assert reflection.actions == [FALLBACK_ACTION]
    assert reflection.focus_issue is None


def test_rule_reflector_fuses_long_term_memory(copy_task, weak_evaluation) -> None:
    memory = LongTermMemory()
    memory.remember("copywriting", issue_codes=["missing_keyword"], action="add_keywords", gain=0.3)
    memory.remember("copywriting", issue_codes=["missing_engagement"], action="add_engagement", gain=0.1)

    reflection = RuleReflector().reflect(copy_task, evaluation=weak_evaluation, memory=memory)

    assert reflection.actions[:2] == ["add_keywords", "add_engagement"]
    assert reflection.lessons_applied == ["copywriting:add_keywords", "copywriting:add_engagement"]
    assert "历史经验" in reflection.instruction
    assert "[add_keywords]" in reflection.instruction
    assert "历史成功率 100%" in reflection.instruction


def test_rule_reflector_ignores_lessons_that_do_not_match_candidate_actions(copy_task, weak_evaluation) -> None:
    memory = LongTermMemory()
    # 同类任务但行动码对不上（SQL 场景的行动），不应被塞进文案反思
    memory.remember("copywriting", issue_codes=["missing_cta"], action="add_limit", gain=0.2)
    # 不同任务类型的经验也不应被召回
    memory.remember("sql_repair", issue_codes=["missing_cta"], action="add_cta", gain=0.2)

    reflection = RuleReflector().reflect(copy_task, evaluation=weak_evaluation, memory=memory)

    assert reflection.lessons_applied == []
    assert reflection.actions[0] == "add_cta"


def test_llm_reflector_parses_json_and_keeps_rule_metadata(copy_task, weak_evaluation) -> None:
    llm_output = (
        '```json\n{"diagnosis": "开头太弱、缺少行动号召", '
        '"instruction": "重写开头并补充 CTA", "actions": ["add_cta"]}\n```'
    )
    provider = MockLLMProvider([llm_output])
    reflection = LLMReflector(provider, fallback=RuleReflector()).reflect(copy_task, evaluation=weak_evaluation)
    assert reflection.source == "llm"
    assert reflection.diagnosis == "开头太弱、缺少行动号召"
    assert reflection.instruction == "重写开头并补充 CTA"
    assert reflection.actions == ["add_cta"]
    assert reflection.focus_issue == "missing_cta"
    prompt = provider.calls[0][1].content
    assert "当前候选得分" in prompt
    assert "add_cta" in prompt


def test_llm_reflector_keeps_rule_actions_when_payload_has_none(copy_task, weak_evaluation) -> None:
    provider = MockLLMProvider(['{"diagnosis": "诊断", "instruction": "指令"}'])
    reflection = LLMReflector(provider, fallback=RuleReflector()).reflect(copy_task, evaluation=weak_evaluation)
    assert reflection.source == "llm"
    assert reflection.actions == ["add_cta", "add_keywords", "remove_forbidden", "add_engagement"]


@pytest.mark.parametrize(
    "bad_output", ["不是 JSON", '{"diagnosis": "只有诊断"}', '{"diagnosis": "", "instruction": "x"}']
)
def test_llm_reflector_falls_back_on_bad_output(copy_task, weak_evaluation, bad_output: str) -> None:
    provider = MockLLMProvider([bad_output])
    reflection = LLMReflector(provider, fallback=RuleReflector()).reflect(copy_task, evaluation=weak_evaluation)
    assert reflection.source == "rule_fallback"
    assert reflection.actions == ["add_cta", "add_keywords", "remove_forbidden", "add_engagement"]


def test_llm_reflector_falls_back_on_provider_error(copy_task, weak_evaluation) -> None:
    provider = MockLLMProvider([])
    reflection = LLMReflector(provider, fallback=RuleReflector()).reflect(copy_task, evaluation=weak_evaluation)
    assert reflection.source == "rule_fallback"
    assert reflection.actions[0] == "add_cta"
