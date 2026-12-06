"""命令行入口：``python -m reflexion_loop.cli --scenario copywriting``。

默认走离线模拟组件（无需密钥）；``REFLEXION_LLM_PROVIDER=openai_compat`` + API Key 即切换真实 LLM。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .config import load_settings
from .errors import ReflexionError
from .factory import build_engine
from .scenarios import SCENARIO_BUILDERS
from .trace import TraceRecorder, render_report

#: 示例场景的推荐阈值（示例/demo 配置，用于让演示轨迹展示完整收敛过程）
SCENARIO_OPTIONS: dict[str, dict[str, Any]] = {
    "copywriting": {"quality_threshold": 0.90},
    "sql_repair": {"quality_threshold": 0.95, "max_iterations": 8},
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reflexion-loop",
        description="Reflexion 自我反思迭代循环：可配置阈值/预算/耐心，离线可跑，也可切换真实 LLM",
    )
    parser.add_argument(
        "--scenario",
        choices=[*SCENARIO_BUILDERS, "all"],
        default="copywriting",
        help="演示场景（默认 copywriting；all 依次运行全部场景）",
    )
    parser.add_argument("--threshold", type=float, default=None, help="覆盖质量阈值（0~1）")
    parser.add_argument("--max-iterations", type=int, default=None, help="覆盖最大评估次数（含初始候选）")
    parser.add_argument("--patience", type=int, default=None, help="覆盖连续无改进容忍轮数")
    parser.add_argument("--budget", type=int, default=None, help="覆盖 token 预算")
    parser.add_argument("--timeout", type=float, default=None, help="覆盖单任务超时（秒）")
    parser.add_argument("--json-out", type=Path, default=None, help="把 LoopResult 列表导出为 JSON 文件")
    parser.add_argument("--trace-dir", type=Path, default=None, help="把每个场景的 Trace 事件导出到该目录")
    return parser


def _cli_overrides(args: argparse.Namespace) -> dict[str, Any]:
    mapping = {
        "quality_threshold": args.threshold,
        "max_iterations": args.max_iterations,
        "patience": args.patience,
        "token_budget": args.budget,
        "run_timeout_s": args.timeout,
    }
    return {key: value for key, value in mapping.items() if value is not None}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 主函数：返回进程退出码（0 成功，1 业务/配置错误）。"""
    args = build_parser().parse_args(argv)
    scenario_names = list(SCENARIO_BUILDERS) if args.scenario == "all" else [args.scenario]
    overrides = _cli_overrides(args)
    results = []
    try:
        for name in scenario_names:
            merged: dict[str, Any] = {**SCENARIO_OPTIONS.get(name, {}), **overrides}
            settings = load_settings(**merged)
            task = SCENARIO_BUILDERS[name]()
            tracer = TraceRecorder(task.task_id, task.task_type)
            engine = build_engine(settings)
            result = engine.run(task, tracer=tracer)
            results.append(result)
            print(render_report(result))
            print()
            if args.trace_dir is not None:
                tracer.export_json(args.trace_dir / f"{result.task_id}.json")
            if settings.memory_path is not None and engine.memory is not None:
                engine.memory.save(settings.memory_path)
        if args.json_out is not None:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            payload = [result.model_dump(mode="json") for result in results]
            args.json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except ReflexionError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"错误：写入输出失败（{exc}）", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
