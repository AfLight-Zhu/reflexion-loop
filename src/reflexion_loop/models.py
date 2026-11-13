"""领域模型：任务、评估、反思、迭代记录与最终结果。全部使用 pydantic 做边界校验。"""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------


class TaskSpec(BaseModel):
    """一次待优化任务的描述。``rules`` 由具体评估器解释，缺失时评估器抛 TaskValidationError。"""

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1, max_length=80, description="任务唯一标识")
    task_type: str = Field(min_length=1, max_length=40, description="任务类型：copywriting / sql_repair")
    goal: str = Field(min_length=1, max_length=1000, description="自然语言任务目标，用于生成与反思提示")
    input_text: str = Field(default="", max_length=20_000, description="初始素材或待修复对象")
    rules: dict[str, Any] = Field(default_factory=dict, description="评估规则参数（由评估器解释）")
    max_iterations: int | None = Field(default=None, ge=1, le=20, description="单任务覆盖最大评估次数")
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("task_id", "task_type", "goal")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空白字符串")
        return value


# ---------------------------------------------------------------------------
# 评估与反思
# ---------------------------------------------------------------------------


class Issue(BaseModel):
    """一条可定位的问题：机器可读的 code + 人类可读的说明 + 修复建议 + 权重。"""

    code: str = Field(min_length=1, max_length=60, description="问题码，如 missing_cta")
    message: str = Field(min_length=1, description="问题说明")
    weight: float = Field(default=0.0, ge=0.0, le=1.0, description="修复该问题对总分的潜在贡献")
    suggestion: str = Field(default="", description="具体的修改建议")
    detail: dict[str, Any] = Field(default_factory=dict, description="附加信息，如涉及的词")


class EvaluationResult(BaseModel):
    """一次评估的输出：0~1 分数 + 分项 rubric + 问题列表。"""

    score: float = Field(ge=0.0, le=1.0)
    rubric: dict[str, float] = Field(default_factory=dict, description="分项得分，便于定位短板")
    issues: list[Issue] = Field(default_factory=list)
    evaluator: str = Field(default="rule", description="产出该结果的评估器标识")
    degraded: bool = Field(default=False, description="是否由降级/兜底评估器产出")
    rationale: str = Field(default="", description="一句话结论或降级原因")
    tokens_used: int = Field(default=0, ge=0, description="评估消耗的 token（LLM 评估器）")


class Reflection(BaseModel):
    """反思结果：诊断 + 自然语言改进指令 + 机器可执行行动码。"""

    diagnosis: str = Field(min_length=1, description="对当前候选主要问题的诊断")
    instruction: str = Field(min_length=1, description="给生成器的改进指令（可直接拼进 LLM prompt）")
    actions: list[str] = Field(default_factory=list, description="按优先级排序的行动码，如 add_cta")
    focus_issue: str | None = Field(default=None, description="本轮聚焦的问题码")
    lessons_applied: list[str] = Field(default_factory=list, description="本次反思引用的长期记忆经验 ID")
    source: str = Field(default="rule", description="rule / llm / rule_fallback")

    @field_validator("diagnosis", "instruction")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("诊断与指令不能为空白")
        return value


# ---------------------------------------------------------------------------
# 迭代记录与终止原因
# ---------------------------------------------------------------------------


class TerminationReason(str, Enum):
    """循环终止原因。前四类是业务终止条件，后三类是防呆守卫。"""

    QUALITY_MET = "quality_met"
    MAX_ITERATIONS = "max_iterations"
    NO_IMPROVEMENT = "no_improvement"
    BUDGET_EXHAUSTED = "budget_exhausted"
    LOOP_DETECTED = "loop_detected"
    TIMEOUT = "timeout"
    ACTOR_ERROR = "actor_error"

    @property
    def is_guard(self) -> bool:
        """是否由防呆守卫触发（循环检测 / 超时 / 生成失败降级）。"""
        return self.value in {"loop_detected", "timeout", "actor_error"}


class IterationRecord(BaseModel):
    """一轮迭代的完整快照，Trace 与复盘的基本单元。"""

    iteration: int = Field(ge=0, description="轮次编号，0 为初始生成")
    candidate: str = Field(description="该轮候选文本")
    score: float = Field(ge=0.0, le=1.0)
    delta: float = Field(default=0.0, description="相对上一轮候选的分数变化")
    improvement: float = Field(default=0.0, description="相对此前历史最优分数的变化")
    is_best: bool = Field(default=False, description="是否（在实质改进意义上）刷新了历史最优")
    issues: list[str] = Field(default_factory=list, description="该候选的问题码列表")
    target_issues: list[str] = Field(default_factory=list, description="触发本轮反思的问题码（来自上一最优）")
    reflection: Reflection | None = Field(default=None, description="生成该候选所使用的反思；初始轮为空")
    action_applied: str | None = Field(default=None, description="实际执行的最高优先级行动码")
    rubric: dict[str, float] = Field(default_factory=dict)
    tokens_used: int = Field(default=0, ge=0, description="该轮生成 + 评估消耗的 token")
    duration_ms: float = Field(default=0.0, ge=0.0)
    reverted_to_best: bool = Field(default=False, description="该轮劣于历史最优，后续将以历史最优为基础继续")
    evaluator: str = Field(default="rule")
    degraded: bool = Field(default=False)


class LoopResult(BaseModel):
    """一次 loop 运行的最终结果。最终答案恒为历史最优候选（回退保护）。"""

    task_id: str
    task_type: str
    answer: str = Field(description="最终答案 = 历史最优候选")
    best_score: float = Field(ge=0.0, le=1.0)
    best_iteration: int = Field(ge=0, description="历史最优出现在第几轮")
    initial_score: float = Field(ge=0.0, le=1.0)
    iterations: list[IterationRecord] = Field(default_factory=list)
    termination_reason: TerminationReason
    termination_detail: str = ""
    tokens_used: int = Field(default=0, ge=0)
    duration_ms: float = Field(default=0.0, ge=0.0)
    memory_hits: int = Field(default=0, ge=0, description="反思过程中命中的长期记忆条数")
    degraded: bool = Field(default=False, description="运行中是否发生过评估器/生成器降级")

    @property
    def score_trace(self) -> list[float]:
        """各轮候选分数序列（含初始轮）。"""
        return [record.score for record in self.iterations]

    @property
    def best_trace(self) -> list[float]:
        """各轮结束时的历史最优分数序列（单调不降）。"""
        trace: list[float] = []
        best = 0.0
        for record in self.iterations:
            best = max(best, record.score)
            trace.append(best)
        return trace

    @property
    def total_improvement(self) -> float:
        """历史最优相对初始候选的净提升。"""
        return round(self.best_score - self.initial_score, 6)

    @property
    def guard_triggered(self) -> bool:
        """是否由防呆守卫终止。"""
        return self.termination_reason.is_guard

    @property
    def reverted_count(self) -> int:
        """被回退到历史最优的轮次数。"""
        return sum(1 for record in self.iterations if record.reverted_to_best)
