"""测试用可复用替身：脚本化 Actor、查表评估器、假时钟。"""

from __future__ import annotations

from collections.abc import Sequence

from reflexion_loop.actor import ActorOutput, BaseActor
from reflexion_loop.evaluators import BaseEvaluator
from reflexion_loop.models import EvaluationResult, Issue, IterationRecord, Reflection, TaskSpec
from reflexion_loop.reflector import BaseReflector


class ScriptedActor(BaseActor):
    """按脚本依次返回候选文本的假 Actor；脚本项为 Exception 时抛出该异常。

    第 1 项用于 ``generate``（初始候选），后续项用于每次 ``revise``。
    """

    name = "scripted"

    def __init__(self, outputs: Sequence[str | Exception], *, tokens_used: int = 100) -> None:
        self._outputs = list(outputs)
        self._tokens_used = tokens_used
        self._index = 0
        self.revise_calls: list[dict[str, object]] = []

    def generate(self, task: TaskSpec) -> ActorOutput:
        return self._next()

    def revise(
        self,
        task: TaskSpec,
        *,
        previous: str,
        reflection: Reflection,
        history: Sequence[IterationRecord],
    ) -> ActorOutput:
        self.revise_calls.append(
            {"previous": previous, "reflection": reflection, "history": list(history)}
        )
        return self._next()

    def _next(self) -> ActorOutput:
        if self._index >= len(self._outputs):
            raise AssertionError("ScriptedActor 脚本已用尽：引擎发起了预期之外的调用")
        item = self._outputs[self._index]
        self._index += 1
        if isinstance(item, Exception):
            raise item
        return ActorOutput(text=item, tokens_used=self._tokens_used, source=self.name)


class ScoreMapEvaluator(BaseEvaluator):
    """按候选文本查表打分的假评估器；未配置的候选直接报错，暴露意外调用。"""

    name = "fake:score_map"

    def __init__(
        self,
        scores: dict[str, float],
        *,
        issues: dict[str, list[Issue]] | None = None,
        tokens_used: int = 0,
        degraded: bool = False,
    ) -> None:
        self._scores = dict(scores)
        self._issues = dict(issues or {})
        self._tokens_used = tokens_used
        self._degraded = degraded
        self.evaluated: list[str] = []

    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        if candidate not in self._scores:
            raise AssertionError(f"ScoreMapEvaluator 未配置候选: {candidate!r}")
        self.evaluated.append(candidate)
        score = self._scores[candidate]
        return EvaluationResult(
            score=score,
            rubric={"main": score},
            issues=list(self._issues.get(candidate, [])),
            evaluator=self.name,
            degraded=self._degraded,
            tokens_used=self._tokens_used,
        )


class RaisingEvaluator(BaseEvaluator):
    """总是抛异常的主评估器，用于验证 ResilientEvaluator / LLMEvaluator 降级。"""

    name = "fake:raising"

    def evaluate(self, task: TaskSpec, candidate: str) -> EvaluationResult:
        raise self._error

    def __init__(self, error: Exception) -> None:
        self._error = error


class StubReflector(BaseReflector):
    """固定返回给定反思的假反思器，并记录每次调用参数。"""

    name = "stub"

    def __init__(self, actions: Sequence[str] = ("improve",)) -> None:
        self._actions = list(actions)
        self.calls: list[dict[str, object]] = []

    def reflect(
        self,
        task: TaskSpec,
        *,
        evaluation: EvaluationResult,
        history: Sequence[IterationRecord] = (),
        memory: object | None = None,
    ) -> Reflection:
        self.calls.append({"evaluation": evaluation, "history": list(history), "memory": memory})
        return Reflection(
            diagnosis="stub 诊断",
            instruction="stub 指令：继续改进",
            actions=list(self._actions),
            source=self.name,
        )


class FakeClock:
    """可手动推进的假时钟（替换 time.perf_counter），用于确定性测试超时。"""

    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class SlowReviseActor(ScriptedActor):
    """在 revise 时推进假时钟的 Actor，用于触发超时守卫。"""

    def __init__(self, outputs: Sequence[str | Exception], *, clock: FakeClock, advance_s: float) -> None:
        super().__init__(outputs)
        self._clock = clock
        self._advance_s = advance_s

    def revise(
        self,
        task: TaskSpec,
        *,
        previous: str,
        reflection: Reflection,
        history: Sequence[IterationRecord],
    ) -> ActorOutput:
        self._clock.advance(self._advance_s)
        return super().revise(task, previous=previous, reflection=reflection, history=history)
