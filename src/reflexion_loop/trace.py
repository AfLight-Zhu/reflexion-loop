"""轨迹（Trace）：逐轮记录事件，支持 JSON 导出与终端 / Markdown 报告渲染。

Trace 回答调试中最常被追问的问题：“到底是哪一轮没改好、为什么没改好”。
每条事件都带 ``kind``（run_started / iteration / reflection / terminated / actor_error）
与结构化 ``data``，可直接接入日志或前端时间线。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from .errors import TraceExportError
from .models import EvaluationResult, IterationRecord, LoopResult, Reflection

DEFAULT_BAR_WIDTH = 20
_ACTION_COLUMN_WIDTH = 20


class TraceEvent(BaseModel):
    """一条轨迹事件。"""

    seq: int = Field(ge=1)
    kind: str
    iteration: int | None = None
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    at: str = ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class TraceRecorder:
    """单次运行的轨迹记录器：引擎在关键节点调用 ``add / record_iteration / record_reflection / finish``。"""

    def __init__(self, task_id: str, task_type: str) -> None:
        self.task_id = task_id
        self.task_type = task_type
        self.events: list[TraceEvent] = []

    def __len__(self) -> int:
        return len(self.events)

    def add(self, kind: str, message: str, *, iteration: int | None = None, **data: Any) -> TraceEvent:
        event = TraceEvent(
            seq=len(self.events) + 1,
            kind=kind,
            iteration=iteration,
            message=message,
            data=data,
            at=_now_iso(),
        )
        self.events.append(event)
        return event

    def record_iteration(self, record: IterationRecord, evaluation: EvaluationResult) -> None:
        """记录一轮候选及其评估明细（含 rubric、问题码、是否回退）。"""
        self.add(
            "iteration",
            f"iter {record.iteration} score={record.score:.4f} delta={record.delta:+.4f}",
            iteration=record.iteration,
            score=record.score,
            delta=record.delta,
            improvement=record.improvement,
            is_best=record.is_best,
            reverted_to_best=record.reverted_to_best,
            action_applied=record.action_applied,
            issues=record.issues,
            rubric=evaluation.rubric,
            evaluator=evaluation.evaluator,
            degraded=evaluation.degraded,
            tokens_used=record.tokens_used,
            candidate=record.candidate,
        )

    def record_reflection(self, iteration: int, reflection: Reflection) -> None:
        """记录为下一轮生成的反思指令（actions、引用的经验、完整 instruction）。"""
        self.add(
            "reflection",
            f"reflect for iter {iteration}: {', '.join(reflection.actions) or 'none'}",
            iteration=iteration,
            actions=reflection.actions,
            focus_issue=reflection.focus_issue,
            lessons_applied=reflection.lessons_applied,
            source=reflection.source,
            instruction=reflection.instruction,
        )

    def finish(self, result: LoopResult) -> None:
        """记录终止信息。"""
        self.add(
            "terminated",
            f"terminated: {result.termination_reason.value}",
            termination_reason=result.termination_reason.value,
            termination_detail=result.termination_detail,
            best_iteration=result.best_iteration,
            best_score=result.best_score,
            evaluations=len(result.iterations),
            tokens_used=result.tokens_used,
            degraded=result.degraded,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "events": [event.model_dump() for event in self.events],
        }

    def export_json(self, path: str | Path) -> Path:
        """导出为 JSON 文件（自动创建父目录）；失败抛 :class:`TraceExportError`。"""
        target = Path(path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            raise TraceExportError(f"trace 导出失败：{target}（{exc}）", details={"path": str(target)}) from exc
        return target


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------


def _progress_bar(score: float, width: int) -> str:
    filled = max(0, min(width, int(round(score * width))))
    return "█" * filled + "░" * (width - filled)


def render_report(result: LoopResult, *, bar_width: int = DEFAULT_BAR_WIDTH) -> str:
    """渲染终端友好的对齐文本报告（最后一行为完整答案）。"""
    lines = [
        f"Reflexion Loop Trace ─ task={result.task_id}  type={result.task_type}",
        f"termination : {result.termination_reason.value}",
        f"detail      : {result.termination_detail}",
        f"{'it':>4}  {'score':<7} {'delta':>8}  {'tokens':>7}  {'action':<{_ACTION_COLUMN_WIDTH}}  progress",
    ]
    for record in result.iterations:
        action = record.action_applied or "initial"
        lines.append(
            f"{record.iteration:>4}  {record.score:<7.4f} {record.delta:>+8.4f}  "
            f"{record.tokens_used:>7}  {action:<{_ACTION_COLUMN_WIDTH}}  "
            f"{_progress_bar(record.score, bar_width)}"
        )
    reverted = [record.iteration for record in result.iterations if record.reverted_to_best]
    if reverted:
        lines.append(
            "notes       : "
            + "、".join(f"第 {index} 轮" for index in reverted)
            + " 劣于历史最优，已回退到最优候选继续改写"
        )
    lines.extend(
        [
            f"best        : iter {result.best_iteration}  score={result.best_score:.4f}  "
            f"(initial {result.initial_score:.4f}, {result.total_improvement:+.4f})",
            f"tokens      : {result.tokens_used} used  (memory_hits={result.memory_hits}, degraded={result.degraded})",
            f"elapsed     : {result.duration_ms:.2f} ms  (evaluations={len(result.iterations)})",
            "answer      :",
            result.answer,
        ]
    )
    return "\n".join(lines)


def render_markdown(result: LoopResult) -> str:
    """渲染 Markdown 复盘报告（表格 + 最终答案）。"""
    lines = [
        f"# Loop Trace — {result.task_id}",
        "",
        f"- **task_type**: `{result.task_type}`",
        f"- **termination**: `{result.termination_reason.value}` — {result.termination_detail}",
        f"- **best**: iter {result.best_iteration}, score **{result.best_score:.4f}** "
        f"(initial {result.initial_score:.4f}, {result.total_improvement:+.4f})",
        f"- **tokens**: {result.tokens_used} (memory_hits={result.memory_hits}, degraded={result.degraded})",
        f"- **elapsed_ms**: {result.duration_ms:.2f}",
        "",
        "| iter | score | delta | tokens | action | issues | best | reverted |",
        "| ---: | ---: | ---: | ---: | --- | --- | :---: | :---: |",
    ]
    for record in result.iterations:
        lines.append(
            f"| {record.iteration} | {record.score:.4f} | {record.delta:+.4f} | {record.tokens_used} | "
            f"{record.action_applied or 'initial'} | {', '.join(record.issues) or '-'} | "
            f"{'Y' if record.is_best else ''} | {'Y' if record.reverted_to_best else ''} |"
        )
    lines.extend(["", "## 最终答案", "", "```", result.answer, "```", ""])
    return "\n".join(lines)
