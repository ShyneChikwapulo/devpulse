from devpulse.analysis.gemini import DEFAULT_MODEL, GeminiProvider
from devpulse.analysis.providers import LLMProvider

AVAILABLE = ("none", "gemini")


def build_provider(
    name: str, *, gemini_api_key: str | None = None, gemini_model: str = DEFAULT_MODEL
) -> LLMProvider | None:
    """Return the analysis provider with this name, or None when analysis is switched off."""
    if name == "none":
        return None
    if name == "gemini":
        if not gemini_api_key:
            raise ValueError("set DEVPULSE_GEMINI_API_KEY to use the gemini provider")
        return GeminiProvider(gemini_api_key, gemini_model)
    raise ValueError(f"unknown analysis provider {name!r}; available: {', '.join(AVAILABLE)}")
