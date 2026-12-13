"""批量运行内置场景并导出 Trace：JSON 事件流 + Markdown 复盘 + 结果汇总。

用法：
    python scripts/export_traces.py              # 默认写入 traces/
    python scripts/export_traces.py --out-dir traces

产物（traces/ 已在 .gitignore 中，不会污染仓库）：
    <out-dir>/copywriting-001.trace.json   # 逐轮事件（候选、评分、反思指令、终止信息）
    <out-dir>/copywriting-001.md           # Markdown 复盘表
    <out-dir>/sql-repair-001.trace.json / .md
    <out-dir>/results.json                 # 两个场景的 LoopResult 全量 JSON
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from reflexion_loop.config import load_settings  # noqa: E402
from reflexion_loop.factory import build_engine  # noqa: E402
from reflexion_loop.scenarios import build_copywriting_task, build_sql_repair_task  # noqa: E402
from reflexion_loop.trace import TraceRecorder, render_markdown  # noqa: E402

#: 各场景的推荐演示配置（示例/demo 数据）
SCENARIO_OPTIONS: dict[str, dict[str, float | int]] = {
    "copywriting": {"quality_threshold": 0.90},
    "sql_repair": {"quality_threshold": 0.95, "max_iterations": 8},
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="运行内置场景并导出 Trace 到指定目录")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "traces", help="导出目录（默认 traces/）")
    args = parser.parse_args(argv)

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    builders = {"copywriting": build_copywriting_task, "sql_repair": build_sql_repair_task}
    results = []

    for name, builder in builders.items():
        settings = load_settings(**SCENARIO_OPTIONS[name])
        task = builder()
        tracer = TraceRecorder(task.task_id, task.task_type)
        result = build_engine(settings).run(task, tracer=tracer)

        trace_path = tracer.export_json(out_dir / f"{result.task_id}.trace.json")
        markdown_path = out_dir / f"{result.task_id}.md"
        markdown_path.write_text(render_markdown(result), encoding="utf-8")
        results.append(result.model_dump(mode="json"))
        print(
            f"[export] {name:<12} termination={result.termination_reason.value:<14} "
            f"evaluations={len(result.iterations)}  best={result.best_score:.4f}  "
            f"-> {trace_path.name}, {markdown_path.name}"
        )

    results_path = out_dir / "results.json"
    results_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[export] 汇总结果已写入 {results_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
