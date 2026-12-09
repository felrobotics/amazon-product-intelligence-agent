"""Chat model factory (spec 01 §5). The only place that builds a chat model."""

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from product_intel.config import get_settings


def get_chat_model(*, temperature: float | None = None) -> BaseChatModel:
    settings = get_settings()
    return init_chat_model(
        settings.llm_model,
        temperature=settings.llm_temperature if temperature is None else temperature,
    )
