"""Demo 3 · 长期记忆跨任务复用：第一次任务沉淀的经验，第二次同类任务直接用上。

运行：
    python examples/demo_memory_reuse.py

观察点：
1. 第一次跑 copywriting-001 时记忆库为空（memory_hits=0），跑完后沉淀每个行动的成功率与平均增益；
2. 第二次跑 copywriting-002（不同产品、同类问题）时，Reflector 召回历史经验，
   把历史上成功率最高的行动排到最前面（actions[0]），并在指令里附带“历史经验”段落。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from reflexion_loop.actor import SimulatedActor  # noqa: E402
from reflexion_loop.config import load_settings  # noqa: E402
from reflexion_loop.engine import ReflexionEngine  # noqa: E402
from reflexion_loop.evaluators import ScenarioRuleEvaluator  # noqa: E402
from reflexion_loop.memory import LongTermMemory  # noqa: E402
from reflexion_loop.reflector import RuleReflector  # noqa: E402
from reflexion_loop.scenarios import build_copywriting_task, build_second_copywriting_task  # noqa: E402


def main() -> int:
    settings = load_settings(quality_threshold=0.90)
    memory = LongTermMemory()
    engine = ReflexionEngine(
        settings, SimulatedActor(), ScenarioRuleEvaluator(), RuleReflector(), memory=memory
    )

    print("=" * 78)
    print("Demo 3 · 长期记忆跨任务复用（离线模拟组件，示例/demo 数据）")
    print("=" * 78)
    for task in (build_copywriting_task(), build_second_copywriting_task()):
        result = engine.run(task)
        print(
            f"\ntask={result.task_id}  termination={result.termination_reason.value}  "
            f"evaluations={len(result.iterations)}  best={result.best_score:.4f}  "
            f"memory_hits={result.memory_hits}"
        )
        print("  分数轨迹：", " -> ".join(f"{score:.4f}" for score in result.score_trace))
        first_revision = result.iterations[1]
        if first_revision.reflection is not None:
            print("  首轮反思行动顺序：", first_revision.reflection.actions)
            print("  引用的长期经验：", first_revision.reflection.lessons_applied or "（无，记忆库为空）")
        print("  最终文案：", result.answer)

    print("\n长期记忆库（按 task_type, action 聚合）：")
    for lesson in memory.lessons():
        print(
            f"  {lesson.id:<30} trials={lesson.trials} successes={lesson.successes} "
            f"success_rate={lesson.success_rate:.0%} avg_gain={lesson.avg_gain:+.4f}  {lesson.guidance}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
