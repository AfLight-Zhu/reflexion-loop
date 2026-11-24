"""类型化异常体系。

所有业务异常都继承自 :class:`ReflexionError`，带稳定的 ``code`` 字段与 ``details``
上下文，便于 CLI / API 层统一做错误映射与日志检索。
"""

from __future__ import annotations

from typing import Any, ClassVar


class ReflexionError(Exception):
    """项目内所有可预期异常的基类。"""

    code: ClassVar[str] = "reflexion_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details or {})

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"

    def to_dict(self) -> dict[str, Any]:
        """序列化为结构化错误，便于写入日志或 HTTP 响应。"""
        return {"code": self.code, "message": self.message, "details": self.details}


class ConfigError(ReflexionError):
    """配置缺失或非法（启动时快速失败）。"""

    code = "config_error"


class TaskValidationError(ReflexionError, ValueError):
    """任务定义不合法：缺少评估规则、类型不支持等。"""

    code = "task_validation_error"


class ActorError(ReflexionError):
    """生成器（Actor）调用失败或返回了不可接受的候选。"""

    code = "actor_error"


class ProviderError(ReflexionError):
    """底层 LLM Provider 调用失败（网络、鉴权、响应格式）。"""

    code = "provider_error"


class EvaluatorError(ReflexionError):
    """评估器不可用或输出非法。"""

    code = "evaluator_error"


class ReflectionError(ReflexionError):
    """反思器无法产出可用反思。"""

    code = "reflection_error"


class MemoryStoreError(ReflexionError):
    """长期记忆持久化失败（路径不可写、内容损坏等）。"""

    code = "memory_store_error"


class TraceExportError(ReflexionError):
    """轨迹导出失败（路径不可写等）。"""

    code = "trace_export_error"
