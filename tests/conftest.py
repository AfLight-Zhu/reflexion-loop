"""pytest 公共 fixture：隔离的配置、任务与引擎工厂。"""

from __future__ import annotations

from typing import Any

import pytest

from fakes import ScoreMapEvaluator, ScriptedActor, StubReflector
from reflexion_loop.config import Settings, load_settings
from reflexion_loop.engine import ReflexionEngine
from reflexion_loop.evaluators import BaseEvaluator
from reflexion_loop.models import TaskSpec
from reflexion_loop.reflector import BaseReflector


@pytest.fixture
def settings() -> Settings:
    """默认离线配置（显式忽略 .env，避免本机环境干扰测试）。"""
    return load_settings(_env_file=None)


@pytest.fixture
def make_settings():
    """按需覆盖配置项的工厂。"""
    base: dict[str, Any] = {"_env_file": None, "run_timeout_s": 60.0, "token_budget": 12_000}

    def _make(**overrides: Any) -> Settings:
        return load_settings(**{**base, **overrides})

    return _make


@pytest.fixture
def generic_task() -> TaskSpec:
    """通用任务（不依赖内置场景规则，配合假评估器使用）。"""
    return TaskSpec(task_id="generic-001", task_type="generic", goal="把答案改得更好")


@pytest.fixture
def make_engine():
    """构造引擎的工厂：可传入脚本化 Actor、查表评估器、自定义设置与假反思器。"""

    def _make(
        outputs: list[str | Exception],
        scores: dict[str, float],
        *,
        settings: Settings,
        reflector: BaseReflector | None = None,
        evaluator: BaseEvaluator | None = None,
        tokens_used: int = 100,
        memory: object | None = None,
        clock: object | None = None,
    ) -> ReflexionEngine:
        actor = ScriptedActor(outputs, tokens_used=tokens_used)
        score_evaluator = evaluator or ScoreMapEvaluator(scores)
        kwargs: dict[str, Any] = {"memory": memory}
        if clock is not None:
            kwargs["clock"] = clock
        return ReflexionEngine(
            settings,
            actor,
            score_evaluator,
            reflector or StubReflector(),
            **kwargs,
        )

    return _make
