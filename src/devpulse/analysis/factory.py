from devpulse.analysis.cloudflare import CLOUDFLARE_MODEL, CloudflareProvider
from devpulse.analysis.fallback import FallbackProvider
from devpulse.analysis.gemini import DEFAULT_MODEL, GeminiProvider
from devpulse.analysis.providers import LLMProvider

AVAILABLE = ("none", "gemini", "cloudflare")


def build_provider(
    name: str,
    *,
    gemini_api_key: str | None = None,
    gemini_model: str = DEFAULT_MODEL,
    cloudflare_account_id: str | None = None,
    cloudflare_api_token: str | None = None,
    cloudflare_model: str = CLOUDFLARE_MODEL,
) -> LLMProvider | None:
    """Return the analysis provider with this name, or None when analysis is switched off."""
    if name == "none":
        return None
    if name == "gemini":
        if not gemini_api_key:
            raise ValueError("set DEVPULSE_GEMINI_API_KEY to use the gemini provider")
        return GeminiProvider(gemini_api_key, gemini_model)
    if name == "cloudflare":
        if not cloudflare_account_id or not cloudflare_api_token:
            raise ValueError(
                "set DEVPULSE_CLOUDFLARE_ACCOUNT_ID and DEVPULSE_CLOUDFLARE_API_TOKEN "
                "to use the cloudflare provider"
            )
        return CloudflareProvider(cloudflare_account_id, cloudflare_api_token, cloudflare_model)
    raise ValueError(f"unknown analysis provider {name!r}; available: {', '.join(AVAILABLE)}")


def build_analysis_provider(
    name: str,
    fallback: str = "none",
    *,
    gemini_api_key: str | None = None,
    gemini_model: str = DEFAULT_MODEL,
    cloudflare_account_id: str | None = None,
    cloudflare_api_token: str | None = None,
    cloudflare_model: str = CLOUDFLARE_MODEL,
) -> LLMProvider | None:
    """Return the provider to analyse with, backed by a fallback provider when one is named."""
    primary = build_provider(
        name,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
    )
    if primary is None or fallback == "none":
        return primary
    if fallback == name:
        raise ValueError("the fallback provider must differ from the analysis provider")
    secondary = build_provider(
        fallback,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        cloudflare_account_id=cloudflare_account_id,
        cloudflare_api_token=cloudflare_api_token,
        cloudflare_model=cloudflare_model,
    )
    if secondary is None:
        return primary
    return FallbackProvider(primary, secondary)
