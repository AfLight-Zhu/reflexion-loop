"""守卫行为基准：在不同阈值 / 预算 / 耐心 / 轮次配置下跑内置场景，核对终止原因与成本。

用法：
    python scripts/benchmark_guards.py

作用：用一张表证明“多重终止条件真的会生效”——每种配置都能落到预期终止原因，
并顺带检查循环检测（固执 Actor 无视反思指令时会立刻被判 loop_detected）。

说明：数值来自离线模拟组件（SimulatedActor + 规则评估器），全部是示例/demo 数据，
仅用于验证守卫逻辑，不代表真实线上成本或质量。
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from reflexion_loop.actor import ActorOutput, SimulatedActor  # noqa: E402
from reflexion_loop.config import load_settings  # noqa: E402
from reflexion_loop.engine import ReflexionEngine  # noqa: E402
from reflexion_loop.evaluators import ScenarioRuleEvaluator  # noqa: E402
from reflexion_loop.models import IterationRecord, Reflection, TaskSpec  # noqa: E402
from reflexion_loop.reflector import RuleReflector  # noqa: E402
from reflexion_loop.scenarios import build_copywriting_task, build_sql_repair_task  # noqa: E402


class StubbornActor(SimulatedActor):
    """无视反思指令的“固执” Actor：每轮都原样返回初稿，用于演示循环检测守卫。"""

    name = "stubborn"

    def revise(
        self,
        task: TaskSpec,
        *,
        previous: str,
        reflection: Reflection,
        history: list[IterationRecord] | tuple[IterationRecord, ...],
    ) -> ActorOutput:
        output = self.generate(task)
        return output.model_copy(update={"source": self.name})


@dataclass(frozen=True)
class Case:
    scenario: str
    label: str
    overrides: dict[str, Any] = field(default_factory=dict)
    stubborn: bool = False
    expected: str = "quality_met"


SCENARIOS: dict[str, tuple[Callable[[], TaskSpec], dict[str, Any]]] = {
    "copywriting": (build_copywriting_task, {"quality_threshold": 0.90}),
    "sql_repair": (build_sql_repair_task, {"quality_threshold": 0.95, "max_iterations": 8}),
}

CASES: list[Case] = [
    Case("copywriting", "recommended", expected="quality_met"),
    Case(
        "copywriting",
        "threshold=0.99, max_iter=3",
        {"quality_threshold": 0.99, "max_iterations": 3},
        expected="max_iterations",
    ),
    Case(
        "copywriting",
        "threshold=0.99, max_iter=8",
        {"quality_threshold": 0.99, "max_iterations": 8},
        expected="quality_met",
    ),
    Case("copywriting", "budget=300", {"token_budget": 300}, expected="budget_exhausted"),
    Case("copywriting", "stubborn actor", stubborn=True, expected="loop_detected"),
    Case("sql_repair", "recommended", expected="quality_met"),
    Case(
        "sql_repair",
        "max_iter=2, threshold=0.99",
        {"quality_threshold": 0.99, "max_iterations": 2},
        expected="max_iterations",
    ),
    Case("sql_repair", "budget=600", {"token_budget": 600}, expected="budget_exhausted"),
    Case("sql_repair", "stubborn actor", stubborn=True, expected="loop_detected"),
]


def main() -> int:
    header = f"{'scenario':<12} {'case':<28} {'termination':<17} {'evals':>5} {'best':>7} {'tokens':>7}"
    print(header)
    print("-" * len(header))
    mismatches = 0
    for case in CASES:
        builder, base = SCENARIOS[case.scenario]
        settings = load_settings(**{**base, **case.overrides})
        actor = StubbornActor() if case.stubborn else SimulatedActor()
        engine = ReflexionEngine(settings, actor, ScenarioRuleEvaluator(), RuleReflector())
        result = engine.run(builder())
        actual = result.termination_reason.value
        flag = "OK" if actual == case.expected else f"MISMATCH(expected={case.expected})"
        if actual != case.expected:
            mismatches += 1
        print(
            f"{case.scenario:<12} {case.label:<28} {actual:<17} {len(result.iterations):>5} "
            f"{result.best_score:>7.4f} {result.tokens_used:>7}  {flag}"
        )
    print("-" * len(header))
    print(f"共 {len(CASES)} 组配置，{len(CASES) - mismatches} 组终止原因符合预期（示例/demo 数据）。")
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
