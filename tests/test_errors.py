"""异常体系测试：继承关系、code 字段与结构化序列化。"""

from __future__ import annotations

import pytest

from reflexion_loop.errors import (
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


def test_all_errors_share_base_and_codes() -> None:
    pairs = [
        (ConfigError, "config_error"),
        (TaskValidationError, "task_validation_error"),
        (ActorError, "actor_error"),
        (ProviderError, "provider_error"),
        (EvaluatorError, "evaluator_error"),
        (ReflectionError, "reflection_error"),
        (MemoryStoreError, "memory_store_error"),
        (TraceExportError, "trace_export_error"),
    ]
    for error_cls, expected_code in pairs:
        error = error_cls("出错了", details={"k": "v"})
        assert isinstance(error, ReflexionError)
        assert error.code == expected_code
        assert str(error) == f"[{expected_code}] 出错了"
        assert error.to_dict() == {"code": expected_code, "message": "出错了", "details": {"k": "v"}}


def test_task_validation_error_is_value_error() -> None:
    with pytest.raises(ValueError):
        raise TaskValidationError("规则缺失")


def test_details_default_is_independent_per_instance() -> None:
    first = ActorError("a")
    first.details["x"] = 1
    assert ActorError("b").details == {}
