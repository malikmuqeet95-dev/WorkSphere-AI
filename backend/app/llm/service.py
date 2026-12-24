"""The application depends on this service rather than a particular vendor."""

from app.llm.config import LLMSettings, get_llm_settings
from app.llm.errors import LLMError
from app.llm.providers import GroqProvider, LLMProvider, OllamaProvider
from app.llm.types import GenerationRequest, GenerationResult


def build_provider(settings: LLMSettings, transport=None) -> LLMProvider:
    if settings.llm_provider == "groq":
        return GroqProvider(settings, transport)
    if settings.llm_provider == "ollama":
        return OllamaProvider(settings, transport)
    raise LLMError("LLM_DISABLED")


class LLMService:
    def __init__(self, provider: LLMProvider):
        self.provider = provider

    def generate(self, request: GenerationRequest) -> GenerationResult:
        # Deliberately one provider call; steps 4–6 add validation and retry policy.
        return self.provider.complete(request)


def get_llm_service() -> LLMService:
    return LLMService(build_provider(get_llm_settings()))
