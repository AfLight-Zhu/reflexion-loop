"""生成器（Actor）：可插拔 LLM 接口（LLMActor）+ 离线确定性模拟实现（SimulatedActor）。

设计要点：
- 引擎只依赖 :class:`BaseActor` 的 ``generate`` / ``revise`` 两个方法，换模型不改引擎；
- ``SimulatedActor`` 刻意模拟“指令遵循不完整”的真实 LLM：每轮只落实反思指令中
  优先级最高的 1 条行动（``actions[0]``），因此必须多轮循环才能收敛——这正是 loop 的价值所在；
- ``LLMActor`` 把上一版最优候选 + 反思指令 + 历史教训拼进 prompt，失败统一转 :class:`ActorError`。
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Sequence

from pydantic import BaseModel, Field

from .errors import ActorError, ProviderError
from .models import IterationRecord, Reflection, TaskSpec
from .providers import ChatMessage, LLMProvider, LLMResponse, estimate_tokens

_EMOJI_RE = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf\u2728]")

_COPY_DRAFT_TEMPLATE = (
    "我们公司推出了全行业最好的记账软件，功能强大，绝对能帮你轻松管理日常开销、规划每月预算、"
    "养成储蓄习惯，欢迎大家多多了解并推荐给身边的朋友们。"
)
_DEFAULT_CTA_SENTENCE = "立即下载体验，轻松管理每一笔开销！"
_DEFAULT_EXPANSION_SENTENCE = "让每一笔开销都清清楚楚，月底不再为对账头疼。"


class ActorOutput(BaseModel):
    """一次生成/改写的输出。"""

    text: str
    tokens_used: int = Field(default=0, ge=0)
    source: str = "simulated"


class BaseActor(ABC):
    """生成器接口。"""

    name: str = "base"

    @abstractmethod
    def generate(self, task: TaskSpec) -> ActorOutput:
        """产出第一版候选。"""

    @abstractmethod
    def revise(
        self,
        task: TaskSpec,
        *,
        previous: str,
        reflection: Reflection,
        history: Sequence[IterationRecord],
    ) -> ActorOutput:
        """基于历史最优候选 ``previous`` 与反思指令产出新候选。"""


# ---------------------------------------------------------------------------
# 离线确定性模拟 Actor（演示 / 测试用）
# ---------------------------------------------------------------------------


class SimulatedActor(BaseActor):
    """离线确定性 Actor：模拟“每轮只修一个最高优先级问题”的不完美 LLM。

    仅支持内置场景 ``copywriting`` / ``sql_repair``；接入真实模型请使用 :class:`LLMActor`。
    """

    name = "simulated"

    def generate(self, task: TaskSpec) -> ActorOutput:
        if task.task_type == "copywriting":
            text = _COPY_DRAFT_TEMPLATE
        elif task.task_type == "sql_repair":
            text = self._sql_draft(task)
        else:
            raise ActorError(
                f"SimulatedActor 不支持任务类型 {task.task_type!r}，请改用 LLMActor",
                details={"task_type": task.task_type},
            )
        return ActorOutput(text=text, tokens_used=self._tokens(task, text, ""), source=self.name)

    def revise(
        self,
        task: TaskSpec,
        *,
        previous: str,
        reflection: Reflection,
        history: Sequence[IterationRecord],
    ) -> ActorOutput:
        action = reflection.actions[0] if reflection.actions else None
        if task.task_type == "copywriting":
            text = self._revise_copywriting(task, previous, action)
        elif task.task_type == "sql_repair":
            text = self._revise_sql(task, previous, action)
        else:
            raise ActorError(
                f"SimulatedActor 不支持任务类型 {task.task_type!r}，请改用 LLMActor",
                details={"task_type": task.task_type},
            )
        return ActorOutput(
            text=text,
            tokens_used=self._tokens(task, text, reflection.instruction),
            source=self.name,
        )

    # ---- token 记账（确定性，便于预算测试） ----

    @staticmethod
    def _tokens(task: TaskSpec, text: str, prompt_extra: str) -> int:
        prompt = task.goal + task.input_text + prompt_extra
        return estimate_tokens(prompt) + estimate_tokens(text) + 16

    # ---- 文案改写 ----

    def _revise_copywriting(self, task: TaskSpec, previous: str, action: str | None) -> str:
        rules = task.rules
        if action == "remove_forbidden":
            forbidden = rules.get("forbidden_words") or []
            text = previous
            for word in forbidden:
                if isinstance(word, str) and word:
                    text = re.sub(rf"{re.escape(word)}的?", "", text)
            return text
        if action == "add_keywords":
            return self._append_keyword_sentence(previous, rules)
        if action == "add_cta":
            cta = str(rules.get("cta_sentence") or _DEFAULT_CTA_SENTENCE)
            return previous + cta
        if action == "add_engagement":
            if _EMOJI_RE.search(previous):
                return previous
            return "✨ " + previous
        if action == "improve_readability":
            max_avg = rules.get("max_avg_sentence_chars")
            return self._split_long_sentences(previous, max_avg if isinstance(max_avg, int) else 30)
        if action == "expand_length":
            min_chars = rules.get("min_chars")
            min_chars = min_chars if isinstance(min_chars, int) else 60
            if len(previous) >= min_chars:
                return previous
            filler = str(rules.get("expansion_sentence") or _DEFAULT_EXPANSION_SENTENCE)
            return previous + filler
        if action == "trim_length":
            max_chars = rules.get("max_chars")
            return self._trim_to(previous, max_chars if isinstance(max_chars, int) else 140)
        return previous

    @staticmethod
    def _append_keyword_sentence(previous: str, rules: dict[str, object]) -> str:
        must_include = rules.get("must_include") or []
        missing = [kw for kw in must_include if isinstance(kw, str) and kw and kw not in previous]
        if not missing:
            return previous
        if len(missing) == 1:
            sentence = f"{missing[0]}。"
        elif len(missing) == 2:
            sentence = f"{missing[0]}，{missing[1]}。"
        else:
            template = rules.get("keyword_sentence")
            if isinstance(template, str):
                try:
                    sentence = template.format(k0=missing[0], k1=missing[1], k2=missing[2])
                except (KeyError, IndexError, ValueError):
                    sentence = "，".join(missing) + "。"
            else:
                sentence = "，".join(missing) + "。"
        return previous + sentence

    @staticmethod
    def _split_long_sentences(text: str, max_avg: int) -> str:
        sentences = re.split(r"(?<=[。！？!?])", text)
        rebuilt: list[str] = []
        for sentence in sentences:
            if len(sentence) > max_avg and "，" in sentence:
                commas = [match.start() for match in re.finditer("，", sentence)]
                middle = min(commas, key=lambda index: abs(index - len(sentence) / 2))
                sentence = sentence[:middle] + "。" + sentence[middle + 1 :]
            rebuilt.append(sentence)
        return "".join(rebuilt)

    @staticmethod
    def _trim_to(text: str, max_chars: int) -> str:
        if len(text) <= max_chars:
            return text
        cut = text[:max_chars]
        index = cut.rfind("。")
        return cut[: index + 1] if index != -1 else cut

    # ---- SQL 修复 ----

    @staticmethod
    def _sql_draft(task: TaskSpec) -> str:
        rules = task.rules
        status = str(rules.get("status_value") or "completed")
        group_col = str(rules.get("group_column") or "channel")
        sum_col = str(rules.get("sum_column") or "amount")
        date_col = str(rules.get("date_column") or "created_at")
        year = str(rules.get("date_from") or "2026-01-01")[:4]
        detail_cols = [str(c) for c in (rules.get("detail_columns") or ["order_id"])]
        columns = ", ".join([*detail_cols, group_col, sum_col])
        return (
            f"SELECT {columns} FROM orders WHERE status = '{status}' "
            f"AND YEAR({date_col}) = {year} ORDER BY {sum_col}"
        )

    def _revise_sql(self, task: TaskSpec, previous: str, action: str | None) -> str:
        rules = task.rules
        sql = previous.strip()
        status = str(rules.get("status_value") or "completed")
        group_col = str(rules.get("group_column") or "channel")
        sum_col = str(rules.get("sum_column") or "amount")
        alias = str(rules.get("alias") or "total_amount")
        date_col = str(rules.get("date_column") or "created_at")
        date_from = str(rules.get("date_from") or "2026-01-01")
        date_to = str(rules.get("date_to") or "2027-01-01")
        top_n = rules.get("top_n")
        top_n = top_n if isinstance(top_n, int) else 5

        if action == "add_status_filter":
            if re.search(r"(?i)\bstatus\s*=", sql):
                return sql
            if re.search(r"(?i)\bwhere\b", sql):
                return re.sub(r"(?i)\bwhere\b", f"WHERE status = '{status}' AND", sql, count=1)
            return re.sub(r"(?i)\bfrom\s+orders\b", f"FROM orders WHERE status = '{status}'", sql, count=1)
        if action == "add_aggregation":
            select_list = f"{group_col}, SUM({sum_col}) AS {alias}"
            sql = re.sub(r"(?i)\bselect\b.*?\bfrom\b", f"SELECT {select_list} FROM", sql, count=1, flags=re.DOTALL)
            if not re.search(r"(?i)\bgroup\s+by\b", sql):
                if re.search(r"(?i)\border\s+by\b", sql):
                    sql = re.sub(r"(?i)\border\s+by\b", f"GROUP BY {group_col} ORDER BY", sql, count=1)
                else:
                    sql = f"{sql} GROUP BY {group_col}"
            return sql
        if action == "fix_date_range":
            pattern = re.compile(rf"(?i)\b(?:year|month|date)\s*\(\s*{re.escape(date_col)}\s*\)\s*=\s*\d{{4}}\b")
            if pattern.search(sql):
                replacement = f"{date_col} >= '{date_from}' AND {date_col} < '{date_to}'"
                return pattern.sub(replacement, sql, count=1)
            if re.search(rf"(?i)\b{re.escape(date_col)}\s*>=", sql):
                return sql
            return re.sub(
                r"(?i)\bwhere\b",
                f"WHERE {date_col} >= '{date_from}' AND {date_col} < '{date_to}' AND",
                sql,
                count=1,
            )
        if action == "fix_order_desc":
            return re.sub(
                r"(?i)\border\s+by\s+[a-z_][\w.]*(?:\s+(?:asc|desc))?\b",
                f"ORDER BY {alias} DESC",
                sql,
                count=1,
            )
        if action == "add_limit":
            if re.search(r"(?i)\blimit\s+\d+", sql):
                return sql
            return sql.rstrip("; ").rstrip() + f" LIMIT {top_n}"
        return sql


# ---------------------------------------------------------------------------
# 真实 LLM Actor
# ---------------------------------------------------------------------------

_ACTOR_SYSTEM_PROMPT = (
    "你是严谨的内容/代码改写专家。收到任务或改进指令后，输出一个完整的、可直接使用的新版本；"
    "只输出最终结果本身，不要解释过程，不要用 Markdown 代码块包裹。"
)


def build_initial_prompt(task: TaskSpec) -> str:
    """第一版生成 prompt：任务目标 + 初始素材 + 约束要点。"""
    parts = [f"任务目标：{task.goal}"]
    if task.input_text:
        parts.append(f"初始素材/待处理内容：\n{task.input_text}")
    if task.rules:
        parts.append("约束与评估要点：" + json.dumps(task.rules, ensure_ascii=False))
    parts.append("请直接给出你的第一版完整结果。")
    return "\n\n".join(parts)


def build_revision_prompt(
    task: TaskSpec, *, previous: str, reflection: Reflection, history: Sequence[IterationRecord]
) -> str:
    """改写 prompt：上一版最优候选 + 诊断 + 改进指令 + 最近失败尝试。"""
    parts = [f"任务目标：{task.goal}", f"上一版候选（当前历史最优，请在此基础上修改）：\n{previous}"]
    parts.append(f"本轮诊断：{reflection.diagnosis}")
    parts.append(f"改进指令：\n{reflection.instruction}")
    if history:
        recent = list(history)[-3:]
        trail = "；".join(
            f"第 {record.iteration} 轮 得分 {record.score:.4f}，行动 {record.action_applied or 'initial'}"
            for record in recent
        )
        parts.append(f"最近尝试记录：{trail}（若无提升，请换一种改法）")
    parts.append("请输出完整的新版本（不是改动片段），保持已达标的部分不退化。")
    return "\n\n".join(parts)


class LLMActor(BaseActor):
    """真实 LLM Actor：通过 :class:`LLMProvider` 调用模型，失败统一转 ``ActorError``。"""

    name = "llm"

    def __init__(self, provider: LLMProvider, *, max_tokens: int = 800, temperature: float = 0.2) -> None:
        self._provider = provider
        self._max_tokens = max_tokens
        self._temperature = temperature

    def generate(self, task: TaskSpec) -> ActorOutput:
        messages = [
            ChatMessage(role="system", content=_ACTOR_SYSTEM_PROMPT),
            ChatMessage(role="user", content=build_initial_prompt(task)),
        ]
        return self._run(messages)

    def revise(
        self,
        task: TaskSpec,
        *,
        previous: str,
        reflection: Reflection,
        history: Sequence[IterationRecord],
    ) -> ActorOutput:
        prompt = build_revision_prompt(task, previous=previous, reflection=reflection, history=history)
        messages = [
            ChatMessage(role="system", content=_ACTOR_SYSTEM_PROMPT),
            ChatMessage(role="user", content=prompt),
        ]
        return self._run(messages)

    def _run(self, messages: list[ChatMessage]) -> ActorOutput:
        try:
            response: LLMResponse = self._provider.complete(
                messages, max_tokens=self._max_tokens, temperature=self._temperature
            )
        except ProviderError as exc:
            raise ActorError(f"LLM 生成失败：{exc}", details={"provider": self._provider.name}) from exc
        if not response.text.strip():
            raise ActorError("LLM 返回了空内容", details={"provider": self._provider.name})
        return ActorOutput(
            text=response.text, tokens_used=response.total_tokens, source=f"llm:{response.model}"
        )
