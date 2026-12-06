from devpulse.analysis.providers import LLMProvider

AVAILABLE = ("none",)


def build_provider(name: str) -> LLMProvider | None:
    """Return the analysis provider with this name, or None when analysis is switched off."""
    if name == "none":
        return None
    raise ValueError(f"unknown analysis provider {name!r}; available: {', '.join(AVAILABLE)}")
