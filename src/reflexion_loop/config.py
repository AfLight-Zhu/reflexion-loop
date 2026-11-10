"""集中配置：全部来自环境变量（前缀 ``REFLEXION_``）或 ``.env``，缺失即快速失败。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .errors import ConfigError


class Settings(BaseSettings):
    """循环引擎的全部可调参数。

    默认值面向离线演示（``llm_provider=simulated``）；切换为 ``openai_compat``
    时必须提供 ``REFLEXION_LLM_API_KEY``，否则校验失败、启动立即报错。
    """

    model_config = SettingsConfigDict(
        env_prefix="REFLEXION_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- 循环控制 ----
    max_iterations: int = Field(default=6, ge=1, le=20, description="最多评估多少个候选（含初始候选）")
    quality_threshold: float = Field(default=0.85, gt=0.0, le=1.0, description="质量达标阈值")
    patience: int = Field(default=2, ge=1, le=10, description="连续多少轮无实质改进后提前停止")
    min_improvement: float = Field(default=0.01, ge=0.0, le=1.0, description="判定为“有实质改进”的最小分差")
    token_budget: int = Field(default=12_000, ge=1, description="单次任务 token 预算上限")
    run_timeout_s: float = Field(default=60.0, gt=0.0, le=3600.0, description="单次任务墙钟超时（秒）")
    max_output_chars: int = Field(default=4_000, ge=100, le=100_000, description="单个候选文本长度上限")

    # ---- LLM 接入（可选） ----
    llm_provider: Literal["simulated", "openai_compat"] = Field(
        default="simulated", description="simulated=离线确定性演示；openai_compat=OpenAI 兼容网关"
    )
    llm_base_url: str = Field(default="https://api.openai.com/v1")
    llm_model: str = Field(default="gpt-4o-mini", min_length=1)
    llm_api_key: str | None = Field(default=None, description="仅从环境变量读取，禁止硬编码")
    llm_timeout_s: float = Field(default=30.0, gt=0.0, le=600.0)

    # ---- 持久化（可选） ----
    memory_path: Path | None = Field(default=None, description="长期记忆 JSON 文件路径")
    trace_dir: Path | None = Field(default=None, description="trace 导出目录")

    @field_validator("llm_api_key", "llm_base_url", "llm_model", mode="before")
    @classmethod
    def _strip_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("llm_api_key", mode="after")
    @classmethod
    def _empty_key_to_none(cls, value: str | None) -> str | None:
        return value if value else None

    @model_validator(mode="after")
    def _validate_provider(self) -> Settings:
        if self.llm_provider == "openai_compat":
            if not self.llm_api_key:
                raise ValueError(
                    "llm_provider=openai_compat 时必须设置 REFLEXION_LLM_API_KEY（可写入 .env，勿提交仓库）"
                )
            parsed = urlparse(self.llm_base_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError(f"REFLEXION_LLM_BASE_URL 必须是 http(s) URL，当前为 {self.llm_base_url!r}")
        return self


def load_settings(**overrides: Any) -> Settings:
    """构造配置；任何非法/缺失项都转换为 :class:`ConfigError`（fail fast）。

    ``overrides`` 优先级高于环境变量，便于示例脚本与单元测试临时覆盖。
    """
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'settings'}: {err['msg']}" for err in exc.errors()
        )
        raise ConfigError(f"配置校验失败: {problems}", details={"errors": exc.errors()}) from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程级单例配置；测试中可调用 ``get_settings.cache_clear()`` 重置。"""
    return load_settings()
