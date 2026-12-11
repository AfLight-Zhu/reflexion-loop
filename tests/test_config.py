"""配置模块测试：默认值、环境变量覆盖、fail-fast 校验。"""

from __future__ import annotations

import pytest

from reflexion_loop.config import Settings, get_settings, load_settings
from reflexion_loop.errors import ConfigError


def test_defaults_are_offline_friendly() -> None:
    settings = load_settings(_env_file=None)
    assert settings.llm_provider == "simulated"
    assert settings.max_iterations == 6
    assert settings.quality_threshold == pytest.approx(0.85)
    assert settings.patience == 2
    assert settings.token_budget == 12_000
    assert settings.llm_api_key is None


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REFLEXION_MAX_ITERATIONS", "3")
    monkeypatch.setenv("REFLEXION_QUALITY_THRESHOLD", "0.7")
    monkeypatch.setenv("REFLEXION_PATIENCE", "4")
    monkeypatch.setenv("REFLEXION_TOKEN_BUDGET", "500")
    settings = Settings(_env_file=None)
    assert settings.max_iterations == 3
    assert settings.quality_threshold == pytest.approx(0.7)
    assert settings.patience == 4
    assert settings.token_budget == 500


def test_init_overrides_beat_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REFLEXION_MAX_ITERATIONS", "3")
    settings = load_settings(_env_file=None, max_iterations=9)
    assert settings.max_iterations == 9


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quality_threshold", 0.0),
        ("quality_threshold", 1.5),
        ("max_iterations", 0),
        ("max_iterations", 99),
        ("patience", 0),
        ("token_budget", 0),
        ("run_timeout_s", -1.0),
        ("min_improvement", -0.1),
        ("max_output_chars", 10),
    ],
)
def test_invalid_values_fail_fast(field: str, value: float) -> None:
    with pytest.raises(ConfigError) as excinfo:
        load_settings(_env_file=None, **{field: value})
    assert excinfo.value.code == "config_error"
    assert field in excinfo.value.message


def test_openai_compat_requires_api_key() -> None:
    with pytest.raises(ConfigError) as excinfo:
        load_settings(_env_file=None, llm_provider="openai_compat")
    assert "REFLEXION_LLM_API_KEY" in excinfo.value.message


def test_openai_compat_rejects_non_http_base_url() -> None:
    with pytest.raises(ConfigError) as excinfo:
        load_settings(_env_file=None, llm_provider="openai_compat", llm_api_key="sk-test", llm_base_url="ftp://gateway")
    assert "REFLEXION_LLM_BASE_URL" in excinfo.value.message


def test_openai_compat_accepts_key_and_strips_whitespace() -> None:
    settings = load_settings(
        _env_file=None,
        llm_provider="openai_compat",
        llm_api_key="  sk-placeholder  ",
        llm_base_url="https://gateway.example.com/v1",
        llm_model="demo-model",
    )
    assert settings.llm_api_key == "sk-placeholder"
    assert settings.llm_model == "demo-model"


def test_blank_api_key_is_treated_as_missing() -> None:
    settings = load_settings(_env_file=None, llm_api_key="   ")
    assert settings.llm_api_key is None


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ConfigError):
        load_settings(_env_file=None, llm_provider="unknown-cloud")


def test_get_settings_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("REFLEXION_PATIENCE", "3")
    try:
        assert get_settings().patience == 3
        assert get_settings() is get_settings()
    finally:
        get_settings.cache_clear()
