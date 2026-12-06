"""引擎装配工厂：按配置选择离线模拟组件或真实 LLM 组件，业务代码只依赖 ``build_engine``。"""

from __future__ import annotations

from .actor import BaseActor, LLMActor, SimulatedActor
from .config import Settings
from .engine import ReflexionEngine
from .errors import ConfigError
from .evaluators import BaseEvaluator, LLMEvaluator, ResilientEvaluator, ScenarioRuleEvaluator
from .memory import LongTermMemory
from .providers import LLMProvider, OpenAICompatProvider
from .reflector import BaseReflector, LLMReflector, RuleReflector


def build_provider(settings: Settings) -> LLMProvider:
    """按配置构造真实 LLM Provider；缺少 API Key 时快速失败。"""
    if not settings.llm_api_key:
        raise ConfigError(
            "使用 openai_compat 时必须提供 REFLEXION_LLM_API_KEY（写入 .env 或环境变量，勿提交仓库）"
        )
    return OpenAICompatProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        timeout_s=settings.llm_timeout_s,
    )


def build_components(settings: Settings) -> tuple[BaseActor, BaseEvaluator, BaseReflector]:
    """组装 (Actor, Evaluator, Reflector)。

    - ``simulated``：SimulatedActor + 规则评估器 + 规则反思器，完全离线、确定性；
    - ``openai_compat``：LLMActor + LLMEvaluator（规则评估兜底）+ ResilientEvaluator + LLMReflector（规则兜底）。
    """
    rule_evaluator = ScenarioRuleEvaluator()
    if settings.llm_provider == "simulated":
        return SimulatedActor(), rule_evaluator, RuleReflector()
    provider = build_provider(settings)
    actor: BaseActor = LLMActor(provider)
    primary: BaseEvaluator = LLMEvaluator(provider, fallback=rule_evaluator)
    evaluator: BaseEvaluator = ResilientEvaluator(primary, fallback=rule_evaluator)
    reflector: BaseReflector = LLMReflector(provider, fallback=RuleReflector())
    return actor, evaluator, reflector


def build_memory(settings: Settings) -> LongTermMemory:
    """按 ``settings.memory_path`` 加载长期记忆；未配置或文件不存在时返回空记忆。"""
    if settings.memory_path is None:
        return LongTermMemory()
    return LongTermMemory.load(settings.memory_path)


def build_engine(settings: Settings, *, memory: LongTermMemory | None = None) -> ReflexionEngine:
    """一键装配可运行的 :class:`ReflexionEngine`。"""
    actor, evaluator, reflector = build_components(settings)
    long_memory = memory if memory is not None else build_memory(settings)
    return ReflexionEngine(settings, actor, evaluator, reflector, memory=long_memory)
