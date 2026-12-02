"""Choosing the reader for a provider (build prompt 4, section 2 item 4).

`reader_for(provider, model, key_source, **options)` returns a GeminiReader, a ClaudeReader, an OpenAIReader (build
prompt 10) or a ClaudeCodeReader (build prompt 11; it takes no key); an unknown name is a ValueError. Each provider has its own key entry per company: `key_ref(provider,
company_ref)` names it, so one provider's key never replaces another's in the credential store.
"""
from modules.ai.ai_key import AiKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.gemini import GeminiReader
from modules.ai.local_agent import ClaudeCodeReader
from modules.ai.openai import OpenAIReader
from modules.ai.ports import LOCAL_PROVIDERS, PROVIDER_CODES

PROVIDERS = {"gemini": GeminiReader, "claude": ClaudeReader, "openai": OpenAIReader,
             "claude_code_local": ClaudeCodeReader}
assert set(PROVIDERS) == set(PROVIDER_CODES), "ports.PROVIDER_CODES and the readers must name the same providers"
DISPLAY_NAMES = {"gemini": "Google Gemini", "claude": "Anthropic Claude", "openai": "OpenAI",
                 "claude_code_local": "Claude Code on this computer"}


def reader_for(provider, model, key_source, **options):
    if provider not in PROVIDERS:
        raise ValueError("Unknown AI provider")
    return PROVIDERS[provider](model, key_source, **options)


def key_ref(provider, company_ref):
    """The credential entry name for this provider's key for one company, e.g. "company-1.claude"."""
    if provider not in PROVIDERS:
        raise ValueError("Unknown AI provider")
    if provider in LOCAL_PROVIDERS:
        raise ValueError("A provider on this computer uses the person's own sign-in and has no key")
    return f"{company_ref}.{provider}"


def key_store(credentials, settings):
    """The key store for the provider the Admin chose (build prompt 10, Part B): only that provider's entry, so
    changing the provider never reads or deletes another provider's key. No provider chosen is a ValueError."""
    return AiKeyStore(credentials, key_ref(settings.provider, settings.secret_ref))
