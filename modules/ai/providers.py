"""Choosing the reader for a provider (build prompt 4, section 2 item 4).

`reader_for(provider, model, key_source, **options)` returns a GeminiReader, a ClaudeReader, an OpenAIReader (build
prompt 10), a ClaudeCodeReader (build prompt 11) or a CodexReader (build prompt 13); the two on this computer take no
key. An unknown name is a ValueError. Each provider has its own key entry per company: `key_ref(provider,
company_ref)` names it, so one provider's key never replaces another's in the credential store.

`choice_warnings(provider, detection)` is what the AI settings page shows when an Admin picks a provider (build
prompt 13): for Codex the risk warning, whose "I understand" tick must be given before the choice is saved
(ports.choose_provider), with the tools still on as its details; for both agents on this computer the plan-billing
note.
"""
from dataclasses import dataclass

from modules.ai.ai_key import AiKeyStore
from modules.ai.claude import ClaudeReader
from modules.ai.codex_agent import CodexReader, still_on_details
from modules.ai.gemini import GeminiReader
from modules.ai.local_agent import ClaudeCodeReader
from modules.ai.openai import OpenAIReader
from modules.ai.ports import LOCAL_PROVIDERS, PROVIDER_CODES

PROVIDERS = {"gemini": GeminiReader, "claude": ClaudeReader, "openai": OpenAIReader,
             "claude_code_local": ClaudeCodeReader, "codex_local": CodexReader}
assert set(PROVIDERS) == set(PROVIDER_CODES), "ports.PROVIDER_CODES and the readers must name the same providers"
DISPLAY_NAMES = {"gemini": "Google Gemini", "claude": "Anthropic Claude", "openai": "OpenAI",
                 "claude_code_local": "Claude Code on this computer", "codex_local": "Codex on this computer"}

# The architect chat's wording (build prompt 13, Part B item 3); the owner may correct it.
CODEX_WARNING = ("Codex can read files on this computer while it reads a document. A document with hidden instructions "
                 "could make it copy text from another file into what it reads back. Claude Code and the API key "
                 "options can't do this.")
# The plan-billing note, the same for Claude Code and Codex on this computer. The owner's wording (12/02 8:23 AM,
# plan 19.3: keep the warning that reads MAY be billed as extra usage; build prompt 15, Part A), with the optional
# second sentence the prompt allows.
PLAN_BILLING_NOTE = ("Reads use your own Claude or ChatGPT plan. Depending on the provider's rules, they may count "
                     "against your plan's limits or be billed as extra usage. The spending caps here are estimates at "
                     "the API price.")


@dataclass(frozen=True)
class ChoiceWarning:
    text: str
    details: str = ""
    needs_tick: bool = False       # the choice is saved only after "I understand" is ticked


def choice_warnings(provider, detection):
    """The warnings for this choice, in the order shown; () for an API provider. `detection` is this computer's
    local_agent.Detection for the agent (its `still_on` fills Codex's details)."""
    if provider not in LOCAL_PROVIDERS:
        return ()
    plan = ChoiceWarning(PLAN_BILLING_NOTE)
    if provider != "codex_local":
        return (plan,)
    still_on = detection.still_on if detection is not None and detection.still_on else ("unknown",)
    return (ChoiceWarning(CODEX_WARNING, still_on_details(still_on), needs_tick=True), plan)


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
