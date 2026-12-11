"""Trace 测试：事件记录、JSON 导出、终端报告与 Markdown 渲染。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from reflexion_loop.errors import TraceExportError
from reflexion_loop.models import (
    EvaluationResult,
    IterationRecord,
    LoopResult,
    Reflection,
    TerminationReason,
)
from reflexion_loop.trace import TraceRecorder, render_markdown, render_report


def _result(*, reverted: bool = True) -> LoopResult:
    records = [
        IterationRecord(
            iteration=0,
            candidate="初稿",
            score=0.2,
            delta=0.2,
            improvement=0.2,
            is_best=True,
            issues=["missing_cta"],
            tokens_used=50,
        ),
        IterationRecord(
            iteration=1,
            candidate="二稿",
            score=0.15,
            delta=-0.05,
            improvement=-0.05,
            is_best=False,
            issues=["missing_cta"],
            tokens_used=60,
            action_applied="add_cta",
            reverted_to_best=reverted,
        ),
    ]
    return LoopResult(
        task_id="demo-001",
        task_type="copywriting",
        answer="初稿",
        best_score=0.2,
        best_iteration=0,
        initial_score=0.2,
        iterations=records,
        termination_reason=TerminationReason.NO_IMPROVEMENT,
        termination_detail="连续 1 轮无实质改进",
        tokens_used=110,
        duration_ms=12.5,
        memory_hits=1,
        degraded=False,
    )


def test_render_report_contains_rows_notes_and_answer() -> None:
    report = render_report(_result())
    lines = report.splitlines()
    assert lines[0] == "Reflexion Loop Trace ─ task=demo-001  type=copywriting"
    assert "termination : no_improvement" in report
    assert "detail      : 连续 1 轮无实质改进" in report
    assert "   0  0.2000   +0.2000       50  initial               " in report
    assert "add_cta" in report
    assert "notes       : 第 1 轮 劣于历史最优，已回退到最优候选继续改写" in report
    assert "best        : iter 0  score=0.2000  (initial 0.2000, +0.0000)" in report
    assert "memory_hits=1" in report
    assert lines[-1] == "初稿"
    # 进度条：0.2 分对应 20 格中的 4 格实心
    row = next(line for line in lines if "initial" in line)
    assert row.endswith("█" * 4 + "░" * 16)


def test_render_report_omits_notes_when_no_revert() -> None:
    report = render_report(_result(reverted=False))
    assert "notes" not in report


def test_render_markdown_has_table_and_answer() -> None:
    markdown = render_markdown(_result())
    assert markdown.startswith("# Loop Trace — demo-001")
    assert "| iter | score | delta | tokens | action | issues | best | reverted |" in markdown
    assert "| 0 | 0.2000 | +0.2000 | 50 | initial | missing_cta | Y |  |" in markdown
    assert "| 1 | 0.1500 | -0.0500 | 60 | add_cta | missing_cta |  | Y |" in markdown
    assert "## 最终答案" in markdown
    assert "```\n初稿\n```" in markdown


def test_trace_recorder_records_events_and_exports_json(tmp_path: Path) -> None:
    recorder = TraceRecorder("demo-002", "copywriting")
    recorder.add("run_started", "started", quality_threshold=0.9)
    record = IterationRecord(iteration=0, candidate="初稿", score=0.2, delta=0.2, tokens_used=50)
    recorder.record_iteration(record, EvaluationResult(score=0.2, rubric={"cta": 0.0}, issues=[]))
    recorder.record_reflection(1, Reflection(diagnosis="诊断", instruction="指令", actions=["add_cta"]))
    recorder.finish(_result())

    assert len(recorder) == 4
    assert [event.seq for event in recorder.events] == [1, 2, 3, 4]
    assert all(event.at.endswith("Z") for event in recorder.events)
    iteration_event = recorder.events[1]
    assert iteration_event.iteration == 0
    assert iteration_event.data["score"] == 0.2
    assert iteration_event.data["candidate"] == "初稿"
    assert iteration_event.data["rubric"] == {"cta": 0.0}
    reflection_event = recorder.events[2]
    assert reflection_event.data["actions"] == ["add_cta"]
    assert reflection_event.data["instruction"] == "指令"
    assert recorder.events[3].data["termination_reason"] == "no_improvement"

    target = tmp_path / "nested" / "trace.json"
    assert recorder.export_json(target) == target
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["task_id"] == "demo-002"
    assert payload["task_type"] == "copywriting"
    assert [event["kind"] for event in payload["events"]] == [
        "run_started",
        "iteration",
        "reflection",
        "terminated",
    ]


def test_export_json_failure_raises_trace_export_error(tmp_path: Path) -> None:
    recorder = TraceRecorder("demo-003", "copywriting")
    with pytest.raises(TraceExportError) as excinfo:
        recorder.export_json(tmp_path)  # 目标是一个已存在的目录，写入必失败
    assert excinfo.value.code == "trace_export_error"
