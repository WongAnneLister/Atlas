"""The only place chat models are created (AGENTS.md §2).

Model names come from env (`LLM_FAST_MODEL`, `LLM_MAIN_MODEL`, `LLM_PROVIDER`) or config.
Optional per-role overrides (`LLM_<ROLE>_PROVIDER`, `LLM_<ROLE>_BASE_URL`,
`LLM_<ROLE>_API_KEY`, `LLM_<ROLE>_MODEL_KWARGS`) let one role route to a different
endpoint without affecting the others.
Tests inject fakes with `override_chat_model` so no real LLM is ever called offline.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal, cast

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from support_agent.config import LLMSettings, Settings, get_settings

Role = Literal["fast", "main"]

ENV_PROVIDER = "LLM_PROVIDER"
ENV_MODEL: dict[Role, str] = {"fast": "LLM_FAST_MODEL", "main": "LLM_MAIN_MODEL"}
ENV_ROLE_PROVIDER: dict[Role, str] = {
    "fast": "LLM_FAST_PROVIDER",
    "main": "LLM_MAIN_PROVIDER",
}
ENV_ROLE_BASE_URL: dict[Role, str] = {
    "fast": "LLM_FAST_BASE_URL",
    "main": "LLM_MAIN_BASE_URL",
}
ENV_ROLE_API_KEY: dict[Role, str] = {
    "fast": "LLM_FAST_API_KEY",
    "main": "LLM_MAIN_API_KEY",
}
ENV_ROLE_MODEL_KWARGS: dict[Role, str] = {
    "fast": "LLM_FAST_MODEL_KWARGS",
    "main": "LLM_MAIN_MODEL_KWARGS",
}

_overrides: dict[Role, BaseChatModel] = {}


class LLMConfigError(RuntimeError):
    """Raised when no model name or provider is configured for a role."""


def parse_model_kwargs_env(env_name: str) -> dict[str, Any] | None:
    """Parse an optional JSON-object env var for provider-specific model kwargs."""
    raw = os.environ.get(env_name)
    if raw is None or not raw.strip():
        return None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as error:
        raise LLMConfigError(f"{env_name} must be a valid JSON object: {error}") from error
    if not isinstance(parsed, dict):
        raise LLMConfigError(f"{env_name} must be a JSON object")
    return cast(dict[str, Any], parsed)


def resolve_model(role: Role, cfg: LLMSettings) -> tuple[str | None, str | None]:
    configured_name = cfg.fast_model if role == "fast" else cfg.main_model
    model = os.environ.get(ENV_MODEL[role]) or configured_name
    provider = (
        os.environ.get(ENV_ROLE_PROVIDER[role]) or os.environ.get(ENV_PROVIDER) or cfg.provider
    )
    return model, provider


def resolve_role_endpoint(role: Role) -> tuple[str | None, str | None]:
    """Return optional per-role `(base_url, api_key)` overrides from the environment."""
    base_url = os.environ.get(ENV_ROLE_BASE_URL[role]) or None
    api_key = os.environ.get(ENV_ROLE_API_KEY[role]) or None
    return base_url, api_key


def resolve_role_model_kwargs(
    role: Role,
    cfg: LLMSettings,
    *,
    provider: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any]:
    """Resolve provider kwargs for a role without leaking global kwargs across providers."""
    if provider is None and base_url is None:
        explicit = parse_model_kwargs_env(ENV_ROLE_MODEL_KWARGS[role])
        if explicit is not None:
            return dict(explicit)
    global_provider = os.environ.get(ENV_PROVIDER) or cfg.provider
    _, role_provider = resolve_model(role, cfg)
    effective_provider = provider or role_provider
    role_base_url, _ = resolve_role_endpoint(role)
    effective_base_url = base_url if base_url is not None else role_base_url
    if effective_provider != global_provider or effective_base_url is not None:
        return {}
    return dict(cfg.model_kwargs)


def get_chat_model(
    role: Role,
    settings: Settings | None = None,
    *,
    model_name: str | None = None,
    provider: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    model_kwargs: dict[str, Any] | None = None,
    timeout_s: float | None = None,
) -> BaseChatModel:
    """Build a configured role model or an explicitly overridden model/endpoint."""
    cfg = (settings or get_settings()).llm
    primary, resolved_provider = resolve_model(role, cfg)
    has_custom_target = (
        (model_name is not None and model_name != primary)
        or provider is not None
        or base_url is not None
    )
    if role in _overrides and not has_custom_target:
        return _overrides[role]
    model = model_name or primary
    selected_provider = provider or resolved_provider
    if not model or not selected_provider:
        raise LLMConfigError(
            f"No model configured for role '{role}'. "
            f"Set {ENV_PROVIDER} and {ENV_MODEL[role]} (see .env.example)."
        )
    if provider is not None or base_url is not None:
        selected_base_url = base_url
        selected_api_key = api_key
    else:
        role_base_url, role_api_key = resolve_role_endpoint(role)
        selected_base_url = role_base_url
        selected_api_key = api_key if api_key is not None else role_api_key
    resolved_kwargs = (
        dict(model_kwargs)
        if model_kwargs is not None
        else resolve_role_model_kwargs(role, cfg, provider=provider, base_url=base_url)
    )
    options: dict[str, Any] = {
        **resolved_kwargs,
        "temperature": cfg.temperature,
        "timeout": cfg.timeout_s if timeout_s is None else timeout_s,
        "max_retries": cfg.provider_max_retries,
    }
    if selected_base_url:
        options["base_url"] = selected_base_url
    if selected_api_key:
        options["api_key"] = selected_api_key
    return cast(BaseChatModel, init_chat_model(model, model_provider=selected_provider, **options))


def set_chat_model_override(role: Role, model: BaseChatModel | None) -> None:
    """Test hook: make `get_chat_model(role)` return `model` (None clears it)."""
    if model is None:
        _overrides.pop(role, None)
    else:
        _overrides[role] = model


@contextmanager
def override_chat_model(role: Role, model: BaseChatModel) -> Iterator[BaseChatModel]:
    """Test hook as a context manager; restores the previous state on exit."""
    previous = _overrides.get(role)
    set_chat_model_override(role, model)
    try:
        yield model
    finally:
        set_chat_model_override(role, previous)
