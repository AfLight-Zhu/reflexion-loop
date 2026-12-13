"""Demo 1 · 文案迭代优化：生成 → 评估 → 反思 → 改进，观察分数逐轮提升并达标。

运行：
    python examples/demo_copywriting_loop.py
    python examples/demo_copywriting_loop.py --threshold 0.95 --export traces

说明：离线模式下使用 SimulatedActor（模拟“每轮只修一个最高优先级问题”的不完美 LLM）
+ 规则评估器，所有分数均为示例/demo 数据，不代表真实线上指标。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from reflexion_loop.config import load_settings  # noqa: E402
from reflexion_loop.factory import build_engine  # noqa: E402
from reflexion_loop.scenarios import build_copywriting_task  # noqa: E402
from reflexion_loop.trace import TraceRecorder, render_markdown, render_report  # noqa: E402


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reflexion Loop Demo 1：文案迭代优化（离线可跑）")
    parser.add_argument("--threshold", type=float, default=0.90, help="质量达标阈值（默认 0.90）")
    parser.add_argument("--max-iterations", type=int, default=6, help="最大评估次数（含初始候选）")
    parser.add_argument("--export", type=Path, default=None, help="可选：把 trace JSON 与 Markdown 报告导出到该目录")
    args = parser.parse_args(argv)

    settings = load_settings(quality_threshold=args.threshold, max_iterations=args.max_iterations)
    task = build_copywriting_task()
    tracer = TraceRecorder(task.task_id, task.task_type)
    engine = build_engine(settings)

    print("=" * 78)
    print("Demo 1 · 文案迭代优化（离线模拟 Actor + 六维规则评估器，示例/demo 数据）")
    print("=" * 78)
    result = engine.run(task, tracer=tracer)
    print(render_report(result))

    if args.export is not None:
        trace_path = tracer.export_json(args.export / "copywriting-trace.json")
        markdown_path = args.export / "copywriting-report.md"
        markdown_path.write_text(render_markdown(result), encoding="utf-8")
        print(f"\n已导出：{trace_path} / {markdown_path}")

    print(
        f"\n[ok] termination={result.termination_reason.value}  evaluations={len(result.iterations)}  "
        f"score {result.initial_score:.4f} -> {result.best_score:.4f}  tokens={result.tokens_used}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
