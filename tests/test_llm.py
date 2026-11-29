from __future__ import annotations

import pytest
from langchain_core.language_models import FakeListChatModel

from support_agent import llm
from support_agent.llm import LLMConfigError, get_chat_model, override_chat_model


@pytest.fixture(autouse=True)
def _no_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "LLM_PROVIDER",
        "LLM_FAST_MODEL",
        "LLM_MAIN_MODEL",
        "LLM_FAST_PROVIDER",
        "LLM_MAIN_PROVIDER",
        "LLM_FAST_BASE_URL",
        "LLM_MAIN_BASE_URL",
        "LLM_FAST_API_KEY",
        "LLM_MAIN_API_KEY",
        "LLM_FAST_MODEL_KWARGS",
        "LLM_MAIN_MODEL_KWARGS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_override_returns_fake() -> None:
    fake = FakeListChatModel(responses=["hi"])
    with override_chat_model("fast", fake):
        assert get_chat_model("fast") is fake
        assert get_chat_model("fast").invoke("hello").content == "hi"
    assert "fast" not in llm._overrides


def test_missing_env_raises_clear_error() -> None:
    with pytest.raises(LLMConfigError, match="LLM_MAIN_MODEL"):
        get_chat_model("main")


def test_model_without_provider_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_FAST_MODEL", "some-model")
    with pytest.raises(LLMConfigError, match="LLM_PROVIDER"):
        get_chat_model("fast")


def test_factory_passes_configured_provider_options(monkeypatch: pytest.MonkeyPatch) -> None:
    from support_agent.config import get_settings

    settings = get_settings().model_copy(deep=True)
    settings.llm.provider = "deepseek"
    settings.llm.fast_model = "configured-model"
    settings.llm.model_kwargs = {"extra_body": {"thinking": {"type": "disabled"}}}
    calls = []
    fake = FakeListChatModel(responses=["unused"])

    def capture(model, **kwargs):
        calls.append((model, kwargs))
        return fake

    monkeypatch.setattr(llm, "init_chat_model", capture)
    assert get_chat_model("fast", settings) is fake
    assert calls[0][0] == "configured-model"
    assert calls[0][1]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert calls[0][1]["max_retries"] == 0


def test_role_endpoint_override_routes_independently_without_leaking_global_kwargs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from support_agent.config import get_settings

    settings = get_settings().model_copy(deep=True)
    settings.llm.provider = "deepseek"
    settings.llm.fast_model = "deepseek-flash"
    settings.llm.main_model = "deepseek-flash"
    settings.llm.model_kwargs = {"extra_body": {"thinking": {"type": "disabled"}}}
    monkeypatch.setenv("LLM_FAST_PROVIDER", "openai")
    monkeypatch.setenv("LLM_FAST_MODEL", "qwen3-30b-a3b")
    monkeypatch.setenv("LLM_FAST_BASE_URL", "http://127.0.0.1:18080/v1")
    monkeypatch.setenv("LLM_FAST_API_KEY", "local")
    calls = []
    fake = FakeListChatModel(responses=["unused"])

    def capture(model, **kwargs):
        calls.append((model, kwargs))
        return fake

    monkeypatch.setattr(llm, "init_chat_model", capture)
    assert get_chat_model("fast", settings) is fake
    assert get_chat_model("main", settings) is fake

    fast_model, fast_kwargs = calls[0]
    assert fast_model == "qwen3-30b-a3b"
    assert fast_kwargs["model_provider"] == "openai"
    assert fast_kwargs["base_url"] == "http://127.0.0.1:18080/v1"
    assert fast_kwargs["api_key"] == "local"
    assert "extra_body" not in fast_kwargs

    main_model, main_kwargs = calls[1]
    assert main_model == "deepseek-flash"
    assert main_kwargs["model_provider"] == "deepseek"
    assert main_kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
    assert "base_url" not in main_kwargs
    assert "api_key" not in main_kwargs


def test_role_model_kwargs_env_overrides_and_validates_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from support_agent.config import get_settings

    settings = get_settings().model_copy(deep=True)
    settings.llm.provider = "deepseek"
    settings.llm.fast_model = "qwen3-30b-a3b"
    monkeypatch.setenv("LLM_FAST_PROVIDER", "openai")
    monkeypatch.setenv("LLM_FAST_MODEL_KWARGS", '{"seed": 7}')
    calls = []
    fake = FakeListChatModel(responses=["unused"])
    monkeypatch.setattr(
        llm, "init_chat_model", lambda model, **kwargs: (calls.append((model, kwargs)), fake)[1]
    )
    assert get_chat_model("fast", settings) is fake
    assert calls[0][1]["seed"] == 7

    monkeypatch.setenv("LLM_FAST_MODEL_KWARGS", "not-json")
    with pytest.raises(LLMConfigError, match="LLM_FAST_MODEL_KWARGS"):
        get_chat_model("fast", settings)
