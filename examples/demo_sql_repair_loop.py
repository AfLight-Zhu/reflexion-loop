"""Demo 2 · SQL 错误自修复：一条有聚合/索引/排序/TopN 问题的 SQL 被逐轮改对。

运行：
    python examples/demo_sql_repair_loop.py
    python examples/demo_sql_repair_loop.py --export traces

说明：离线模式下使用 SimulatedActor + 正则规则评估器（示例/demo 数据）；
生产环境可把评估器替换为 sqlglot AST 校验，引擎与反思逻辑无需改动。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from reflexion_loop.config import load_settings  # noqa: E402
from reflexion_loop.factory import build_engine  # noqa: E402
from reflexion_loop.scenarios import build_sql_repair_task  # noqa: E402
from reflexion_loop.trace import TraceRecorder, render_report  # noqa: E402


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reflexion Loop Demo 2：SQL 错误自修复（离线可跑）")
    parser.add_argument("--threshold", type=float, default=0.95, help="质量达标阈值（默认 0.95）")
    parser.add_argument("--max-iterations", type=int, default=8, help="最大评估次数（含初始候选）")
    parser.add_argument("--export", type=Path, default=None, help="可选：把 trace JSON 导出到该目录")
    args = parser.parse_args(argv)

    settings = load_settings(quality_threshold=args.threshold, max_iterations=args.max_iterations)
    task = build_sql_repair_task()
    tracer = TraceRecorder(task.task_id, task.task_type)
    engine = build_engine(settings)

    print("=" * 78)
    print("Demo 2 · SQL 错误自修复（离线模拟 Actor + 规则评估器，示例/demo 数据）")
    print("=" * 78)
    result = engine.run(task, tracer=tracer)
    print(render_report(result))

    if args.export is not None:
        trace_path = tracer.export_json(args.export / "sql-repair-trace.json")
        print(f"\n已导出：{trace_path}")

    print(f"\n[修复后 SQL] {result.answer}")
    print(
        f"[ok] termination={result.termination_reason.value}  evaluations={len(result.iterations)}  "
        f"score {result.initial_score:.4f} -> {result.best_score:.4f}  tokens={result.tokens_used}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
