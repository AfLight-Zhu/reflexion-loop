"""循环控制器（ReflexionEngine）：生成 → 评估 → 反思 → 改进 的闭环 + 多重终止守卫。

终止判定优先级（先命中先返回）：
    质量达标 → 预算耗尽 → 循环检测 → 连续无改进 → 超时 → 最大轮次；改写失败（ActorError）则降级返回历史最优。

三条核心保护：
1. **永远返回历史最优**：任何一轮劣于历史最优都会被标记 ``reverted_to_best``，下一轮反思与改写
   都基于历史最优候选进行，避免“评估器不稳定 → 反思带偏 → 越改越差”；
2. **多重终止**：阈值 / 预算 / patience / 超时 / 轮次上限 / 循环指纹，任何一条都能把循环停住；
3. **降级不丢结果**：评估器由 ``ResilientEvaluator`` 兜底，改写失败则带着当前最优答案优雅退出。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from .actor import BaseActor
from .config import Settings
from .errors import ActorError
from .evaluators import BaseEvaluator
from .memory import LongTermMemory, ShortTermMemory
from .models import (
    EvaluationResult,
    IterationRecord,
    LoopResult,
    TaskSpec,
    TerminationReason,
)
from .reflector import BaseReflector
from .trace import TraceRecorder


@dataclass
class _Step:
    """内部步骤：候选记录 + 对应评估结果（供反思定位问题）。"""

    record: IterationRecord
    evaluation: EvaluationResult


class ReflexionEngine:
    """Reflexion 循环引擎。依赖五个可替换组件：actor / evaluator / reflector / memory / trace。"""

    def __init__(
        self,
        settings: Settings,
        actor: BaseActor,
        evaluator: BaseEvaluator,
        reflector: BaseReflector,
        *,
        memory: LongTermMemory | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._settings = settings
        self._actor = actor
        self._evaluator = evaluator
        self._reflector = reflector
        self._memory = memory
        self._clock = clock or time.perf_counter

    @property
    def memory(self) -> LongTermMemory | None:
        """长期记忆（可为空）；跨任务复用时由调用方持有并传入同一个实例。"""
        return self._memory

    # ------------------------------------------------------------------
    # 主流程
    # ------------------------------------------------------------------

    def run(self, task: TaskSpec, *, tracer: TraceRecorder | None = None) -> LoopResult:
        """执行一次完整循环并返回历史最优结果；不修改 ``task``。"""
        settings = self._settings
        max_iterations = task.max_iterations or settings.max_iterations
        trace = tracer if tracer is not None else TraceRecorder(task.task_id, task.task_type)
        start = self._clock()
        short = ShortTermMemory(min_improvement=settings.min_improvement)
        steps: list[_Step] = []
        tokens_used = 0
        memory_hits = 0
        degraded = False

        trace.add(
            "run_started",
            f"task={task.task_id} type={task.task_type} max_iterations={max_iterations}",
            max_iterations=max_iterations,
            quality_threshold=settings.quality_threshold,
            token_budget=settings.token_budget,
            patience=settings.patience,
        )

        # ---------- 第 0 轮：初始生成 ----------
        iter_start = self._clock()
        output = self._actor.generate(task)
        candidate = self._accept_candidate(output.text)
        evaluation = self._evaluator.evaluate(task, candidate)
        tokens_used += output.tokens_used + evaluation.tokens_used
        degraded = degraded or evaluation.degraded
        duration_ms = (self._clock() - iter_start) * 1000
        record = IterationRecord(
            iteration=0,
            candidate=candidate,
            score=evaluation.score,
            delta=evaluation.score,
            improvement=evaluation.score,
            is_best=True,
            issues=[issue.code for issue in evaluation.issues],
            rubric=evaluation.rubric,
            tokens_used=output.tokens_used + evaluation.tokens_used,
            duration_ms=round(duration_ms, 3),
            evaluator=evaluation.evaluator,
            degraded=evaluation.degraded,
        )
        short.append(record)
        steps.append(_Step(record=record, evaluation=evaluation))
        trace.record_iteration(record, evaluation)

        termination, detail = self._check_termination(
            evaluation=evaluation,
            iteration=0,
            short=short,
            tokens_used=tokens_used,
            elapsed=self._clock() - start,
            max_iterations=max_iterations,
            repeated_iteration=None,
        )

        # ---------- 第 1..N 轮：反思 → 改写 → 评估 ----------
        iteration = 1
        while termination is None:
            best_step = self._step_of_best(steps, short)
            best_before = best_step.record.score
            estimated = self._estimate_iteration_tokens(steps)
            if tokens_used + estimated > settings.token_budget:
                termination = TerminationReason.BUDGET_EXHAUSTED
                detail = (
                    f"下一轮预计消耗 {estimated} tokens，累计 {tokens_used} 将超出预算 "
                    f"{settings.token_budget}，提前停止并返回历史最优（第 {best_step.record.iteration} 轮）"
                )
                break
            elapsed = self._clock() - start
            if elapsed >= settings.run_timeout_s:
                termination = TerminationReason.TIMEOUT
                detail = f"运行耗时 {elapsed:.2f}s 已超过上限 {settings.run_timeout_s}s，返回历史最优"
                break

            # 1) 始终针对历史最优做反思（回退保护）
            reflection = self._reflector.reflect(
                task,
                evaluation=best_step.evaluation,
                history=tuple(step.record for step in steps),
                memory=self._memory,
            )
            memory_hits += len(reflection.lessons_applied)
            trace.record_reflection(iteration, reflection)

            # 2) 基于历史最优候选改写
            iter_start = self._clock()
            try:
                output = self._actor.revise(
                    task,
                    previous=best_step.record.candidate,
                    reflection=reflection,
                    history=tuple(step.record for step in steps),
                )
            except ActorError as exc:
                degraded = True
                termination = TerminationReason.ACTOR_ERROR
                detail = (
                    f"第 {iteration} 轮改写失败（{exc.message}），降级返回历史最优"
                    f"（第 {best_step.record.iteration} 轮，得分 {best_before:.4f}）"
                )
                trace.add("actor_error", detail, iteration=iteration, error=exc.to_dict())
                break
            candidate = self._accept_candidate(output.text)

            # 3) 评估新候选
            repeated_iteration = short.seen_iteration(candidate)
            evaluation = self._evaluator.evaluate(task, candidate)
            tokens_used += output.tokens_used + evaluation.tokens_used
            degraded = degraded or evaluation.degraded
            duration_ms = (self._clock() - iter_start) * 1000
            improvement = round(evaluation.score - best_before, 6)

            record = IterationRecord(
                iteration=iteration,
                candidate=candidate,
                score=evaluation.score,
                delta=round(evaluation.score - steps[-1].record.score, 6),
                improvement=improvement,
                issues=[issue.code for issue in evaluation.issues],
                target_issues=list(best_step.record.issues),
                reflection=reflection,
                action_applied=reflection.actions[0] if reflection.actions else None,
                rubric=evaluation.rubric,
                tokens_used=output.tokens_used + evaluation.tokens_used,
                duration_ms=round(duration_ms, 3),
                reverted_to_best=evaluation.score < best_before - 1e-9,
                evaluator=evaluation.evaluator,
                degraded=evaluation.degraded,
            )
            record.is_best = short.append(record)
            steps.append(_Step(record=record, evaluation=evaluation))
            trace.record_iteration(record, evaluation)

            # 4) 长期记忆：记录“用这个行动解决这类问题”是否带来提升
            if self._memory is not None and record.action_applied:
                self._memory.remember(
                    task.task_type,
                    issue_codes=best_step.record.issues,
                    action=record.action_applied,
                    gain=improvement,
                )

            termination, detail = self._check_termination(
                evaluation=evaluation,
                iteration=iteration,
                short=short,
                tokens_used=tokens_used,
                elapsed=self._clock() - start,
                max_iterations=max_iterations,
                repeated_iteration=repeated_iteration,
            )
            iteration += 1

        best = short.best
        if best is None:  # pragma: no cover - 初始轮必然写入 short，此分支仅作防御
            raise ActorError("循环结束但没有任何候选，无法返回结果")
        result = LoopResult(
            task_id=task.task_id,
            task_type=task.task_type,
            answer=best.candidate,
            best_score=best.score,
            best_iteration=best.iteration,
            initial_score=steps[0].record.score,
            iterations=[step.record for step in steps],
            termination_reason=termination,
            termination_detail=detail,
            tokens_used=tokens_used,
            duration_ms=round((self._clock() - start) * 1000, 3),
            memory_hits=memory_hits,
            degraded=degraded,
        )
        trace.finish(result)
        return result

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    def _accept_candidate(self, text: str) -> str:
        """候选边界校验：不能为空、不能超过长度上限，否则抛 ActorError。"""
        candidate = (text or "").strip()
        if not candidate:
            raise ActorError("Actor 返回空候选", details={"reason": "empty_candidate"})
        limit = self._settings.max_output_chars
        if len(candidate) > limit:
            raise ActorError(
                f"候选长度 {len(candidate)} 超过上限 {limit}",
                details={"reason": "candidate_too_long", "length": len(candidate), "limit": limit},
            )
        return candidate

    @staticmethod
    def _step_of_best(steps: list[_Step], short: ShortTermMemory) -> _Step:
        best = short.best
        for step in steps:
            if step.record is best:
                return step
        return steps[-1]  # pragma: no cover - 防御：best 必在 steps 中

    @staticmethod
    def _estimate_iteration_tokens(steps: list[_Step]) -> int:
        """用历史单轮最大 token 消耗估计下一轮成本，用于预算预检。"""
        return max(1, max((step.record.tokens_used for step in steps), default=0))

    def _check_termination(
        self,
        *,
        evaluation: EvaluationResult,
        iteration: int,
        short: ShortTermMemory,
        tokens_used: int,
        elapsed: float,
        max_iterations: int,
        repeated_iteration: int | None,
    ) -> tuple[TerminationReason | None, str]:
        """按优先级判定是否终止；不终止返回 ``(None, "")``。"""
        settings = self._settings
        best = short.best
        assert best is not None  # 调用前必然已写入至少一轮记录

        if evaluation.score >= settings.quality_threshold:
            return (
                TerminationReason.QUALITY_MET,
                f"得分 {evaluation.score:.4f} 达到质量阈值 {settings.quality_threshold:.4f}",
            )
        if tokens_used >= settings.token_budget:
            return (
                TerminationReason.BUDGET_EXHAUSTED,
                f"token 预算 {settings.token_budget} 已耗尽（已用 {tokens_used}），"
                f"返回历史最优（第 {best.iteration} 轮）",
            )
        if repeated_iteration is not None:
            return (
                TerminationReason.LOOP_DETECTED,
                f"第 {iteration} 轮候选与第 {repeated_iteration} 轮完全重复，判定陷入循环，"
                f"回退至历史最优（第 {best.iteration} 轮，得分 {best.score:.4f}）",
            )
        if short.non_improving_streak >= settings.patience:
            return (
                TerminationReason.NO_IMPROVEMENT,
                f"连续 {short.non_improving_streak} 轮无实质改进（最小改进增量 {settings.min_improvement}），"
                f"提前停止并返回历史最优（第 {best.iteration} 轮，得分 {best.score:.4f}）",
            )
        if elapsed >= settings.run_timeout_s:
            return (
                TerminationReason.TIMEOUT,
                f"运行耗时 {elapsed:.2f}s 超过上限 {settings.run_timeout_s}s，返回历史最优",
            )
        if iteration + 1 >= max_iterations:
            return (
                TerminationReason.MAX_ITERATIONS,
                f"已达最大迭代上限 {max_iterations} 次评估，历史最优得分 {best.score:.4f} "
                f"未达阈值 {settings.quality_threshold:.4f}",
            )
        return None, ""
