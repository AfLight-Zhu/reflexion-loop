"""reflexion-loop：生成 → 评估 → 反思 → 改进 的自我修正循环引擎（Reflexion / Self-Refine 思路）。"""

from __future__ import annotations

from .actor import BaseActor, LLMActor, SimulatedActor
from .config import Settings, get_settings, load_settings
from .engine import ReflexionEngine
from .errors import (
    ActorError,
    ConfigError,
    EvaluatorError,
    MemoryStoreError,
    ProviderError,
    ReflectionError,
    ReflexionError,
    TaskValidationError,
    TraceExportError,
)
from .evaluators import (
    BaseEvaluator,
    CopywritingEvaluator,
    LLMEvaluator,
    ResilientEvaluator,
    ScenarioRuleEvaluator,
    SqlRepairEvaluator,
)
from .factory import build_components, build_engine, build_memory, build_provider
from .memory import Lesson, LongTermMemory, ShortTermMemory
from .models import (
    EvaluationResult,
    Issue,
    IterationRecord,
    LoopResult,
    Reflection,
    TaskSpec,
    TerminationReason,
)
from .providers import ChatMessage, LLMProvider, LLMResponse, MockLLMProvider, OpenAICompatProvider
from .reflector import BaseReflector, LLMReflector, RuleReflector
from .trace import TraceEvent, TraceRecorder, render_markdown, render_report

__version__ = "0.3.0"

__all__ = [
    "__version__",
    # 配置与错误
    "Settings",
    "get_settings",
    "load_settings",
    "ActorError",
    "ConfigError",
    "EvaluatorError",
    "MemoryStoreError",
    "ProviderError",
    "ReflectionError",
    "ReflexionError",
    "TaskValidationError",
    "TraceExportError",
    # 领域模型
    "EvaluationResult",
    "Issue",
    "IterationRecord",
    "LoopResult",
    "Reflection",
    "TaskSpec",
    "TerminationReason",
    # 组件
    "BaseActor",
    "LLMActor",
    "SimulatedActor",
    "BaseEvaluator",
    "CopywritingEvaluator",
    "LLMEvaluator",
    "ResilientEvaluator",
    "ScenarioRuleEvaluator",
    "SqlRepairEvaluator",
    "BaseReflector",
    "LLMReflector",
    "RuleReflector",
    "Lesson",
    "LongTermMemory",
    "ShortTermMemory",
    "ChatMessage",
    "LLMProvider",
    "LLMResponse",
    "MockLLMProvider",
    "OpenAICompatProvider",
    # 引擎、工厂与轨迹
    "ReflexionEngine",
    "build_engine",
    "build_components",
    "build_memory",
    "build_provider",
    "TraceEvent",
    "TraceRecorder",
    "render_markdown",
    "render_report",
]
