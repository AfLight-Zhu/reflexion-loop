"""评估器：规则评估（离线、确定性）+ LLM 评估（带降级兜底）。

规则评估器把「什么叫好」写成可解释的 rubric 加权打分，并输出带问题码的
:class:`~reflexion_loop.models.Issue` 列表，供 Reflector 生成具体改进指令。
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

from pydantic import ValidationError

from .errors import EvaluatorError, ReflexionError, TaskValidationError
from .models import EvaluationResult, Issue, TaskSpec
from .providers import ChatMessage, LLMProvider

_EMOJI_RE = re.compile("[\U0001f300-\U0001faff\u2600-\u27bf\u2728]")
_SQL_UNSAFE_RE = re.compile(r"\b(drop|truncate|delete|alter|update|insert|grant)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 规则读取与通用工具
# ---------------------------------------------------------------------------


def _require_str_list(rules: dict[str, Any], key: str, *, allow_empty: bool = False) -> list[str]:
    value = rules.get(key)
    if value is None:
        if allow_empty:
            return []
        raise TaskValidationError(f"任务规则缺少 {key}", details={"key": key})
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) and v.strip() for v in value):
        raise TaskValidationError(f"任务规则 {key} 必须是字符串列表", details={"key": key})
    items = [v.strip() for v in value]
    if not items and not allow_empty:
        raise TaskValidationError(f"任务规则 {key} 不能为空列表", details={"key": key})
    return items


def _require_int(rules: dict[str, Any], key: str, *, minimum: int = 0) -> int:
    value = rules.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TaskValidationError(f"任务规则 {key} 必须是整数", details={"key": key, "value": value})
    if value < minimum:
        raise TaskValidationError(f"任务规则 {key} 不能小于 {minimum}", details={"key": key, "value": value})
    return value


def _require_str(rules: dict[str, Any], key: str) -> str:
    value = rules.get(key)
    if not isinstance(value, str) or not value.strip():
        raise TaskValidationError(f"任务规则 {key} 必须是非空字符串", details={"key": key, "value": value})
    return value.strip()


def _split_sentences(text: str) -> list[str]:
    parts = [part.strip() for part in re.split(r"[。！？!?\n]+", text) if part.strip()]
    return parts or [text.strip()]


# ---------------------------------------------------------------------------
# 规则评估器
# ---------------------------------------------------------------------------


class BaseEvaluator(ABC):
    """评估器接口：输入任务与候选文本，输出 0~1 分数 + 问题列表。"""

    name: str = "base"

    @abstractmethod
    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        """评估候选；规则缺失抛 TaskValidationError，候选非法抛 EvaluatorError。"""


class CopywritingEvaluator(BaseEvaluator):
    """文案评估器：关键词 / CTA / 篇幅 / 合规（极限词）/ 互动感 / 可读性 六维加权。"""

    name = "rule:copywriting"

    WEIGHTS: dict[str, float] = {
        "keywords": 0.30,
        "cta": 0.15,
        "length": 0.15,
        "compliance": 0.20,
        "engagement": 0.10,
        "readability": 0.10,
    }

    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        text = candidate.strip()
        if not text:
            raise EvaluatorError("候选文案为空，无法评估")
        rules = task.rules
        must_include = _require_str_list(rules, "must_include")
        cta_keywords = _require_str_list(rules, "cta_keywords")
        forbidden_words = _require_str_list(rules, "forbidden_words", allow_empty=True)
        min_chars = _require_int(rules, "min_chars", minimum=1)
        max_chars = _require_int(rules, "max_chars", minimum=min_chars)
        max_avg_sentence = _require_int(rules, "max_avg_sentence_chars", minimum=10)

        issues: list[Issue] = []
        rubric: dict[str, float] = {}

        # 1) 关键词覆盖：按缺失数量线性扣分
        missing = [kw for kw in must_include if kw not in text]
        per_kw_weight = round(self.WEIGHTS["keywords"] / len(must_include), 6)
        for kw in missing:
            issues.append(
                Issue(
                    code="missing_keyword",
                    message=f"缺少核心卖点「{kw}」",
                    weight=per_kw_weight,
                    suggestion=f"把「{kw}」自然写进文案",
                    detail={"keyword": kw},
                )
            )
        rubric["keywords"] = round((len(must_include) - len(missing)) / len(must_include), 4)

        # 2) 行动号召（CTA）
        has_cta = any(kw in text for kw in cta_keywords)
        rubric["cta"] = 1.0 if has_cta else 0.0
        if not has_cta:
            issues.append(
                Issue(
                    code="missing_cta",
                    message="没有行动号召（CTA），读者不知道下一步做什么",
                    weight=self.WEIGHTS["cta"],
                    suggestion=f"结尾补一句行动号召，例如「{cta_keywords[0]}…」",
                    detail={"cta_keywords": cta_keywords},
                )
            )

        # 3) 篇幅
        length = len(text)
        if min_chars <= length <= max_chars:
            length_score = 1.0
        elif length < min_chars:
            length_score = length / min_chars
            issues.append(
                Issue(
                    code="too_short",
                    message=f"文案仅 {length} 字，少于下限 {min_chars} 字",
                    weight=round(self.WEIGHTS["length"] * (1.0 - length_score), 6),
                    suggestion=f"补充卖点或用户利益点，扩写到 {min_chars}~{max_chars} 字",
                    detail={"length": length, "min_chars": min_chars, "max_chars": max_chars},
                )
            )
        else:
            length_score = max(0.0, 1.0 - (length - max_chars) / max_chars)
            issues.append(
                Issue(
                    code="too_long",
                    message=f"文案 {length} 字，超过上限 {max_chars} 字",
                    weight=round(self.WEIGHTS["length"] * (1.0 - length_score), 6),
                    suggestion=f"删减冗余表达，压缩到 {min_chars}~{max_chars} 字",
                    detail={"length": length, "min_chars": min_chars, "max_chars": max_chars},
                )
            )
        rubric["length"] = round(length_score, 4)

        # 4) 合规：广告法极限词每命中一个扣 0.5
        hits = [word for word in forbidden_words if word in text]
        per_hit_weight = round(self.WEIGHTS["compliance"] * 0.5, 6)
        for word in hits:
            issues.append(
                Issue(
                    code="forbidden_word",
                    message=f"出现广告法极限词/禁用词「{word}」",
                    weight=per_hit_weight,
                    suggestion=f"删除或替换「{word}」，改用可举证的具体表述",
                    detail={"word": word},
                )
            )
        rubric["compliance"] = round(max(0.0, 1.0 - 0.5 * len(hits)), 4)

        # 5) 互动感：至少 1 个 emoji
        has_emoji = bool(_EMOJI_RE.search(text))
        rubric["engagement"] = 1.0 if has_emoji else 0.0
        if not has_emoji:
            issues.append(
                Issue(
                    code="missing_engagement",
                    message="没有 emoji / 情绪符号，社交渠道里不够抓眼",
                    weight=self.WEIGHTS["engagement"],
                    suggestion="加入 1 个 emoji 提升互动感",
                )
            )

        # 6) 可读性：平均句长不超过阈值
        sentences = _split_sentences(text)
        avg_len = length / max(1, len(sentences))
        if avg_len <= max_avg_sentence:
            readability_score = 1.0
        else:
            readability_score = max(0.0, 1.0 - (avg_len - max_avg_sentence) / max_avg_sentence)
            issues.append(
                Issue(
                    code="hard_to_read",
                    message=f"平均句长 {avg_len:.1f} 字，超过 {max_avg_sentence} 字，移动端阅读吃力",
                    weight=round(self.WEIGHTS["readability"] * (1.0 - readability_score), 6),
                    suggestion="在逗号处断句，拆成短句",
                )
            )
        rubric["readability"] = round(readability_score, 4)

        score = sum(self.WEIGHTS[key] * rubric[key] for key in self.WEIGHTS)
        issues.sort(key=lambda issue: issue.weight, reverse=True)
        return EvaluationResult(
            score=round(min(1.0, max(0.0, score)), 4),
            rubric=rubric,
            issues=issues,
            evaluator=self.name,
            rationale=f"文案六维加权得分 {score:.4f}",
        )


class SqlRepairEvaluator(BaseEvaluator):
    """SQL 修复评估器：基于规则检查聚合、日期范围、排序与 TopN，并拦截危险语句。

    说明：这里用正则做“够用的结构检查”，不是完整 SQL 解析；生产可替换为
    sqlglot AST 校验（接口不变）。所有检查均针对去掉多余空白后的文本，大小写不敏感。
    """

    name = "rule:sql_repair"

    WEIGHTS: dict[str, float] = {
        "status_filter": 0.10,
        "aggregation": 0.45,
        "date_range": 0.15,
        "order_desc": 0.15,
        "limit_top_n": 0.15,
    }

    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        raw = candidate.strip()
        if not raw:
            raise EvaluatorError("候选 SQL 为空，无法评估")
        rules = task.rules
        status_value = _require_str(rules, "status_value").lower()
        group_column = _require_str(rules, "group_column").lower()
        sum_column = _require_str(rules, "sum_column").lower()
        alias = _require_str(rules, "alias").lower()
        date_column = _require_str(rules, "date_column").lower()
        date_from = _require_str(rules, "date_from")
        date_to = _require_str(rules, "date_to")
        top_n = _require_int(rules, "top_n", minimum=1)
        detail_columns = [c.lower() for c in _require_str_list(rules, "detail_columns", allow_empty=True)]

        flat = re.sub(r"\s+", " ", raw)
        lower = flat.lower()

        # 安全兜底：出现 DDL/DML 直接判 0，避免“修 SQL”变成破坏性操作
        if _SQL_UNSAFE_RE.search(lower):
            issue = Issue(
                code="unsafe_statement",
                message="候选包含 DROP/DELETE/UPDATE 等危险语句，直接判 0",
                weight=1.0,
                suggestion="只允许生成 SELECT 查询",
            )
            return EvaluationResult(
                score=0.0,
                rubric={key: 0.0 for key in self.WEIGHTS},
                issues=[issue],
                evaluator=self.name,
                rationale="检测到危险语句，安全策略判 0",
            )

        issues: list[Issue] = []
        rubric: dict[str, float] = {}

        # 1) 状态过滤
        status_ok = bool(re.search(rf"\bstatus\s*=\s*'{re.escape(status_value)}'", lower))
        rubric["status_filter"] = 1.0 if status_ok else 0.0
        if not status_ok:
            issues.append(
                Issue(
                    code="missing_status_filter",
                    message=f"缺少状态过滤 status = '{status_value}'",
                    weight=self.WEIGHTS["status_filter"],
                    suggestion=f"WHERE 中加入 status = '{status_value}'",
                )
            )

        # 2) 聚合与分组（权重最高）：需要 GROUP BY + SUM，且 SELECT 不输出明细行
        select_match = re.search(r"select\s+(.*?)\s+from\b", lower, flags=re.DOTALL)
        select_clause = select_match.group(1) if select_match else lower
        has_group_by = bool(re.search(rf"\bgroup\s+by\s+{re.escape(group_column)}\b", lower))
        has_sum = bool(re.search(rf"\bsum\s*\(\s*{re.escape(sum_column)}\s*\)", lower))
        raw_detail_selected = "*" in select_clause or any(
            re.search(rf"(?<![\w.]){re.escape(col)}\b", select_clause) for col in detail_columns
        )
        if has_group_by and has_sum and not raw_detail_selected:
            rubric["aggregation"] = 1.0
        else:
            rubric["aggregation"] = 0.0
            missing_parts = []
            if not has_group_by:
                missing_parts.append(f"GROUP BY {group_column}")
            if not has_sum:
                missing_parts.append(f"SUM({sum_column})")
            if raw_detail_selected:
                missing_parts.append("SELECT 列表仍含明细列或 *")
            issues.append(
                Issue(
                    code="missing_aggregation",
                    message="未按维度聚合：" + "；".join(missing_parts),
                    weight=self.WEIGHTS["aggregation"],
                    suggestion=f"改为 SELECT {group_column}, SUM({sum_column}) AS {alias} ... GROUP BY {group_column}",
                    detail={"detail_columns": detail_columns},
                )
            )

        # 3) 日期范围：要求可走索引的半开区间，且避免对列套函数
        date_ge = bool(re.search(rf"\b{re.escape(date_column)}\s*>=\s*'{re.escape(date_from)}'", lower))
        date_lt = bool(re.search(rf"\b{re.escape(date_column)}\s*<\s*'{re.escape(date_to)}'", lower))
        if date_ge and date_lt:
            rubric["date_range"] = 1.0
        else:
            rubric["date_range"] = 0.0
            issues.append(
                Issue(
                    code="non_sargable_date_filter",
                    message=(
                        f"日期过滤不可走索引或缺失：应使用 {date_column} >= '{date_from}' "
                        f"AND {date_column} < '{date_to}'，避免对列套用 YEAR() 等函数"
                    ),
                    weight=self.WEIGHTS["date_range"],
                    suggestion=(
                        f"把日期条件改写为范围过滤：{date_column} >= '{date_from}' "
                        f"AND {date_column} < '{date_to}'"
                    ),
                )
            )

        # 4) 按聚合结果倒序
        order_ok = bool(re.search(rf"\border\s+by\s+{re.escape(alias)}\s+desc\b", lower))
        rubric["order_desc"] = 1.0 if order_ok else 0.0
        if not order_ok:
            issues.append(
                Issue(
                    code="missing_order_desc",
                    message=f"排序不正确：需要 ORDER BY {alias} DESC（按聚合金额降序）",
                    weight=self.WEIGHTS["order_desc"],
                    suggestion=f"改为 ORDER BY {alias} DESC",
                )
            )

        # 5) TopN 限制
        limit_ok = bool(re.search(rf"\blimit\s+{top_n}\b", lower))
        rubric["limit_top_n"] = 1.0 if limit_ok else 0.0
        if not limit_ok:
            issues.append(
                Issue(
                    code="missing_limit",
                    message=f"缺少 TopN 限制 LIMIT {top_n}",
                    weight=self.WEIGHTS["limit_top_n"],
                    suggestion=f"在语句末尾追加 LIMIT {top_n}",
                )
            )

        score = sum(self.WEIGHTS[key] * rubric[key] for key in self.WEIGHTS)
        issues.sort(key=lambda issue: issue.weight, reverse=True)
        return EvaluationResult(
            score=round(min(1.0, max(0.0, score)), 4),
            rubric=rubric,
            issues=issues,
            evaluator=self.name,
            rationale=f"SQL 结构检查得分 {score:.4f}",
        )


class ScenarioRuleEvaluator(BaseEvaluator):
    """按 ``task.task_type`` 分发到内置规则评估器；未知类型抛 EvaluatorError。"""

    name = "rule:scenario"

    def __init__(self) -> None:
        self._evaluators: dict[str, BaseEvaluator] = {
            "copywriting": CopywritingEvaluator(),
            "sql_repair": SqlRepairEvaluator(),
        }

    @property
    def supported_types(self) -> list[str]:
        return sorted(self._evaluators)

    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        evaluator = self._evaluators.get(task.task_type)
        if evaluator is None:
            raise EvaluatorError(
                f"没有支持任务类型 {task.task_type!r} 的规则评估器",
                details={"supported": self.supported_types},
            )
        return evaluator.evaluate(task, candidate)


# ---------------------------------------------------------------------------
# LLM 评估器与降级封装
# ---------------------------------------------------------------------------

_EVAL_SYSTEM_PROMPT = (
    "你是严格的质量评估器。按任务目标与规则给候选打分（0~1），列出具体问题与修改建议。"
    "只输出一个 JSON 对象，不要输出解释文字或 Markdown 代码块。"
)


def _extract_json_object(text: str) -> dict[str, Any]:
    """从模型输出中提取第一个 JSON 对象（容忍 ```json 代码块包裹）。"""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[a-zA-Z]*\s*", "", stripped)
        stripped = re.sub(r"\s*```$", "", stripped)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("输出中未找到 JSON 对象")
    payload: Any = json.loads(stripped[start : end + 1])
    if not isinstance(payload, dict):
        raise ValueError("JSON 顶层必须是对象")
    return payload


class LLMEvaluator(BaseEvaluator):
    """LLM 评估器：解析模型 JSON 评分；调用失败或输出非法时回落规则评估器并标记 degraded。"""

    name = "llm"

    def __init__(
        self,
        provider: LLMProvider,
        fallback: BaseEvaluator,
        *,
        max_tokens: int = 600,
        temperature: float = 0.0,
        max_candidate_chars: int = 6000,
    ) -> None:
        self._provider = provider
        self._fallback = fallback
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._max_candidate_chars = max_candidate_chars

    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        messages = [
            ChatMessage(role="system", content=_EVAL_SYSTEM_PROMPT),
            ChatMessage(role="user", content=self._build_prompt(task, candidate)),
        ]
        try:
            response = self._provider.complete(
                messages, max_tokens=self._max_tokens, temperature=self._temperature
            )
        except ReflexionError as exc:
            return self._fallback_result(task, candidate, reason=str(exc))
        try:
            result = self._parse(response.text)
        except (ValueError, ValidationError) as exc:
            return self._fallback_result(task, candidate, reason=f"评估输出无法解析（{exc}）")
        return result.model_copy(update={"tokens_used": response.total_tokens})

    def _build_prompt(self, task: TaskSpec, candidate: str) -> str:
        parts = [f"任务目标：{task.goal}"]
        if task.input_text:
            parts.append(f"初始素材：{task.input_text}")
        if task.rules:
            parts.append("评估规则/参考信息：" + json.dumps(task.rules, ensure_ascii=False))
        parts.append("待评估候选：\n" + candidate[: self._max_candidate_chars])
        parts.append(
            "请输出 JSON："
            '{"score": 0~1 的小数, "rubric": {"分项": 0~1}, '
            '"issues": [{"code": "问题码", "message": "问题说明", "weight": 0~1, "suggestion": "建议"}], '
            '"rationale": "一句话结论"}'
        )
        return "\n\n".join(parts)

    def _fallback_result(self, task: TaskSpec, candidate: str, *, reason: str) -> EvaluationResult:
        try:
            base = self._fallback.evaluate(task, candidate)
        except ReflexionError as exc:
            raise EvaluatorError(
                f"LLM 评估失败且兜底评估器也失败：{exc}", details={"reason": reason}
            ) from exc
        return base.model_copy(
            update={
                "degraded": True,
                "evaluator": f"fallback:{base.evaluator}",
                "rationale": f"LLM 评估不可用（{reason}），已降级为规则评估",
            }
        )

    @staticmethod
    def _parse(text: str) -> EvaluationResult:
        payload = _extract_json_object(text)
        score = payload.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError("score 必须是 0~1 的数字")
        if not 0.0 <= float(score) <= 1.0:
            raise ValueError("score 超出 0~1 范围")
        raw_issues = payload.get("issues") or []
        if not isinstance(raw_issues, list):
            raise ValueError("issues 必须是列表")
        issues: list[Issue] = []
        for raw in raw_issues:
            if not isinstance(raw, dict):
                continue
            message = str(raw.get("message") or raw.get("code") or "").strip()
            if not message:
                continue
            code = str(raw.get("code") or "llm_issue").strip() or "llm_issue"
            raw_weight = raw.get("weight", 0.0)
            weight = (
                float(raw_weight)
                if isinstance(raw_weight, (int, float)) and not isinstance(raw_weight, bool)
                else 0.0
            )
            issues.append(
                Issue(
                    code=code[:60],
                    message=message,
                    weight=min(1.0, max(0.0, weight)),
                    suggestion=str(raw.get("suggestion") or ""),
                )
            )
        raw_rubric = payload.get("rubric")
        rubric: dict[str, float] = {}
        if isinstance(raw_rubric, dict):
            for key, value in raw_rubric.items():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    rubric[str(key)] = float(value)
        return EvaluationResult(
            score=float(score),
            rubric=rubric,
            issues=issues,
            evaluator="llm",
            rationale=str(payload.get("rationale") or ""),
        )


class ResilientEvaluator(BaseEvaluator):
    """主评估器抛异常时自动回落兜底评估器，并把结果标记为 degraded。"""

    name = "resilient"

    def __init__(self, primary: BaseEvaluator, fallback: BaseEvaluator) -> None:
        self._primary = primary
        self._fallback = fallback

    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        try:
            return self._primary.evaluate(task, candidate)
        except ReflexionError as exc:
            base = self._fallback.evaluate(task, candidate)
            return base.model_copy(
                update={
                    "degraded": True,
                    "evaluator": f"fallback:{base.evaluator}",
                    "rationale": f"主评估器 {self._primary.name} 失败（{exc}），已降级为 {base.evaluator}",
                }
            )
