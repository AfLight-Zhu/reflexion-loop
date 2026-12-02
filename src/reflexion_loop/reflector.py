"""反思器（Reflector）：把评估结果转成具体、可执行的改进指令，并融合长期记忆经验。

职责分离：Evaluator 只负责“打分 + 列问题”，Reflector 负责“诊断 + 决定下一步改什么”。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence

from .actions import FALLBACK_ACTION, action_for_issue, describe_action
from .errors import ReflexionError
from .memory import Lesson, LongTermMemory
from .models import EvaluationResult, IterationRecord, Reflection, TaskSpec
from .parsing import extract_json_object
from .providers import ChatMessage, LLMProvider


class BaseReflector(ABC):
    """反思器接口。"""

    name: str = "base"

    @abstractmethod
    def reflect(
        self,
        task: TaskSpec,
        *,
        evaluation: EvaluationResult,
        history: Sequence[IterationRecord] = (),
        memory: LongTermMemory | None = None,
    ) -> Reflection:
        """基于当前最优候选的评估结果与迭代历史，产出下一轮改进指令。"""


class RuleReflector(BaseReflector):
    """规则反思器：问题码 → 行动码（按权重排序、去重、跳过已验证无效的行动），可选融合长期记忆。"""

    name = "rule"

    def __init__(self, *, max_actions: int = 4, max_lessons: int = 2) -> None:
        self._max_actions = max_actions
        self._max_lessons = max_lessons

    def reflect(
        self,
        task: TaskSpec,
        *,
        evaluation: EvaluationResult,
        history: Sequence[IterationRecord] = (),
        memory: LongTermMemory | None = None,
    ) -> Reflection:
        issues = sorted(evaluation.issues, key=lambda issue: issue.weight, reverse=True)

        # 1) 问题码 → 行动码（按问题权重排序、去重）
        mapped: list[str] = []
        for issue in issues:
            action = action_for_issue(issue.code)
            if action is not None and action not in mapped:
                mapped.append(action)

        # 2) 历史验证无效的行动降级到末尾（仍保留，避免无路可走时卡死）
        failed_actions = {
            record.action_applied
            for record in history
            if record.action_applied and record.improvement <= 0
        }
        ordered = [a for a in mapped if a not in failed_actions] + [a for a in mapped if a in failed_actions]
        ordered = ordered[: self._max_actions]

        # 3) 长期记忆：召回同类任务、相同问题上的成功经验（只保留对本轮候选行动有效的经验）
        lessons: list[Lesson] = []
        if memory is not None and ordered:
            candidates = memory.recall(
                task.task_type, [issue.code for issue in issues], limit=max(self._max_lessons * 4, 8)
            )
            lessons = [lesson for lesson in candidates if lesson.action in ordered][: self._max_lessons]
            if lessons:
                learned = [lesson.action for lesson in lessons]
                ordered.sort(key=lambda a: learned.index(a) if a in learned else len(learned))

        issue_lines: list[str] = []
        for issue in issues[:4]:
            line = issue.message
            if issue.suggestion:
                line += f"（建议：{issue.suggestion}）"
            issue_lines.append(line)

        if issues:
            diagnosis = f"当前得分 {evaluation.score:.4f}；主要问题：" + "；".join(i.message for i in issues[:3])
        else:
            diagnosis = f"当前得分 {evaluation.score:.4f}；评估未给出结构化问题，需围绕目标整体重写"

        focus_issue = issues[0].code if issues else None
        lessons_applied = [lesson.id for lesson in lessons]

        if not ordered:
            parts = ["当前没有可映射到具体行动的问题码，请围绕任务目标整体重写候选："]
            if evaluation.rationale:
                parts.append(f"- 评估结论：{evaluation.rationale}")
            parts.extend(f"- {line}" for line in issue_lines)
            parts.extend(self._lesson_lines(lessons))
            return Reflection(
                diagnosis=diagnosis,
                instruction="\n".join(parts),
                actions=[FALLBACK_ACTION],
                focus_issue=focus_issue,
                lessons_applied=lessons_applied,
                source=self.name,
            )

        action_lines = [
            f"{index + 1}. [{action}] {describe_action(action)}" for index, action in enumerate(ordered)
        ]
        parts = [
            "请在保持已达标部分不退化的前提下，按优先级完成以下改进：",
            "\n".join(action_lines),
            "本轮具体问题：\n" + "\n".join(f"- {line}" for line in issue_lines),
        ]
        parts.extend(self._lesson_lines(lessons))
        parts.append("要求：输出完整的新版本，而不是改动片段。")
        return Reflection(
            diagnosis=diagnosis,
            instruction="\n\n".join(parts),
            actions=ordered,
            focus_issue=focus_issue,
            lessons_applied=lessons_applied,
            source=self.name,
        )

    @staticmethod
    def _lesson_lines(lessons: Sequence[Lesson]) -> list[str]:
        if not lessons:
            return []
        lines = [
            f"- [{lesson.action}] {lesson.guidance}"
            f"（历史成功率 {lesson.success_rate:.0%}，平均增益 {lesson.avg_gain:+.4f}）"
            for lesson in lessons
        ]
        return ["历史经验（同类任务中验证有效，优先采用）：\n" + "\n".join(lines)]


_REFLECTOR_SYSTEM_PROMPT = (
    "你是严格的改稿教练。根据评估结果给出对当前候选的诊断，以及 1~3 条具体、可执行的改进指令。"
    '只输出一个 JSON 对象：{"diagnosis": "...", "instruction": "...", "actions": ["..."]}'
)


class LLMReflector(BaseReflector):
    """LLM 反思器：让模型产出诊断与指令；调用失败或输出非法时回落规则反思器。"""

    name = "llm"

    def __init__(
        self,
        provider: LLMProvider,
        fallback: BaseReflector | None = None,
        *,
        max_tokens: int = 400,
        temperature: float = 0.2,
    ) -> None:
        self._provider = provider
        self._fallback = fallback or RuleReflector()
        self._max_tokens = max_tokens
        self._temperature = temperature

    def reflect(
        self,
        task: TaskSpec,
        *,
        evaluation: EvaluationResult,
        history: Sequence[IterationRecord] = (),
        memory: LongTermMemory | None = None,
    ) -> Reflection:
        # 先跑一次规则反思：既作为兜底结果，也提供 actions / lessons 的结构化信息
        rule_based = self._fallback.reflect(task, evaluation=evaluation, history=history, memory=memory)
        messages = [
            ChatMessage(role="system", content=_REFLECTOR_SYSTEM_PROMPT),
            ChatMessage(role="user", content=self._build_prompt(task, evaluation, rule_based)),
        ]
        try:
            response = self._provider.complete(
                messages, max_tokens=self._max_tokens, temperature=self._temperature
            )
            payload = extract_json_object(response.text)
            diagnosis = str(payload.get("diagnosis") or "").strip()
            instruction = str(payload.get("instruction") or "").strip()
            if not diagnosis or not instruction:
                raise ValueError("diagnosis / instruction 为空")
            raw_actions = payload.get("actions")
            actions: list[str] = []
            if isinstance(raw_actions, list):
                actions = [item.strip() for item in raw_actions if isinstance(item, str) and item.strip()]
            if not actions:
                actions = list(rule_based.actions)
            reflection = Reflection(
                diagnosis=diagnosis[:1000],
                instruction=instruction[:4000],
                actions=actions[:4],
                focus_issue=rule_based.focus_issue,
                lessons_applied=list(rule_based.lessons_applied),
                source=self.name,
            )
        except (ReflexionError, ValueError):
            return rule_based.model_copy(update={"source": "rule_fallback"})
        return reflection

    @staticmethod
    def _build_prompt(task: TaskSpec, evaluation: EvaluationResult, rule_based: Reflection) -> str:
        issue_lines = [
            f"- [{issue.code}] {issue.message}" + (f"（建议：{issue.suggestion}）" if issue.suggestion else "")
            for issue in evaluation.issues[:6]
        ]
        parts = [
            f"任务目标：{task.goal}",
            f"当前候选得分：{evaluation.score:.4f}",
            "评估发现的问题：\n" + ("\n".join(issue_lines) if issue_lines else "- 无结构化问题"),
            "参考行动码（可从中挑选，也可自定义）：\n" + "\n".join(
                f"- [{action}] {describe_action(action)}" for action in rule_based.actions
            ),
        ]
        return "\n\n".join(parts)
