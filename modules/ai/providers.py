"""Choosing the reader for a provider (build prompt 4, section 2 item 4).

`reader_for(provider, model, key_source, **options)` returns a GeminiReader or a ClaudeReader; an unknown name is a
ValueError. Each provider has its own key entry per company: `key_ref(provider, company_ref)` names it, so a
company's Gemini key and Claude key never replace each other in the credential store.
"""
from modules.ai.claude import ClaudeReader
from modules.ai.gemini import GeminiReader

PROVIDERS = {"gemini": GeminiReader, "claude": ClaudeReader}
DISPLAY_NAMES = {"gemini": "Google Gemini", "claude": "Anthropic Claude"}


def reader_for(provider, model, key_source, **options):
    if provider not in PROVIDERS:
        raise ValueError("Unknown AI provider")
    return PROVIDERS[provider](model, key_source, **options)


def key_ref(provider, company_ref):
    """The credential entry name for this provider's key for one company, e.g. "company-1.claude"."""
    if provider not in PROVIDERS:
        raise ValueError("Unknown AI provider")
    return f"{company_ref}.{provider}"
