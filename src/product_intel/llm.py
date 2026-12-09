"""Chat model factory (spec 01 §5). The only place that builds a chat model."""

from typing import Any

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from product_intel import PROJECT_ROOT
from product_intel.config import get_settings


def model_kwargs(model: str, temperature: float | None, effort: str | None) -> dict[str, Any]:
    """Only send options that were set: reasoning models reject a custom temperature."""
    kwargs: dict[str, Any] = {}
    if temperature is not None:
        kwargs["temperature"] = temperature
    if effort and model.startswith("openai:"):
        kwargs["reasoning_effort"] = effort
    return kwargs


def get_chat_model(*, temperature: float | None = None) -> BaseChatModel:
    """`temperature` overrides LLM_TEMPERATURE; both are optional."""
    # Provider SDKs read their key (OPENAI_API_KEY, ...) from the environment (D-08).
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    settings = get_settings()
    chosen = temperature if temperature is not None else settings.llm_temperature
    return init_chat_model(
        settings.llm_model,
        **model_kwargs(settings.llm_model, chosen, settings.llm_reasoning_effort),
    )
