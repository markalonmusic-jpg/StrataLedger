"""Ports for the AI settings, the usage log and the price table, with in-memory fakes (build prompt 2, B4).

No tables exist yet (Area 20 plans `ai_setting`, `ai_usage` and a price table). Each port is the small interface the
gate needs; the database-backed versions come with the 2.9 baseline and must keep the same methods.

Costs are estimates in integer **millicents** (1/1000 of a cent): one reader call costs a fraction of a cent, so whole
cents would overstate it several times. Caps are set in cents (Area 20: `monthly_cap_cents`, default 2500) and compared
in millicents. Prices are cents per million tokens, from the price table, never written into code; the one exception is the stand-in default for Claude's web search fee
(SEARCH_PRICE_DEFAULTS, build prompt 9 item 5), which the real table seeds and an Admin may edit.

One month for usage (build prompt 8, A4): a row's `month` is the company's local month ("YYYY-MM" of the context's
`today`), and the caps sum by it; `used_at` stays the UTC time. Note for the real `ai_usage` table (Area 20): store
the same local month on each row (or the company's local date) and sum by it, never by the UTC month of `used_at`,
so a call late on the last evening of a month counts in the month the company sees.
"""
from dataclasses import dataclass, field, replace
from typing import Optional

MILLICENTS_PER_CENT = 1000
PROVIDER_CODES = ("claude", "gemini", "openai", "claude_code_local")   # the Admin picks one; no default (prompts 10, 11)
# Build prompt 11: a coding agent installed on this computer, using the person's own sign-in. The choice is stored
# with the company, but whether it can be used is this computer's (the local_agents port): on a computer without
# it the gate refuses with "not found". Codex is not offered (local_agent.py: its tools cannot all be turned off).
LOCAL_PROVIDERS = ("claude_code_local",)
# The API whose price rows and token figures a provider uses: a local agent is priced at its maker's API price, so the
# company and per-person caps work the same way (the person's own plan is what really pays).
API_PROVIDER = {"claude_code_local": "claude"}
# What the local_agents port answers for a local provider (shown on the AI settings page later).
FOUND_SIGNED_IN, FOUND_NOT_SIGNED_IN, NOT_FOUND = "Found, signed in", "Found, not signed in", "Not found"


def api_provider(provider):
    return API_PROVIDER.get(provider, provider)


@dataclass(frozen=True)
class AiSettings:
    assistant_on: bool = False                     # AG3: off until an Admin or the Master turns it on
    paid_plan_confirmed: bool = False
    read_company_records: bool = False             # the records switch (owner 11/30); not needed to read a file
    company_cap_cents: int = 2500
    person_cap_cents: Optional[int] = None         # optional per-person cap (owner O14)
    provider: Optional[str] = None                 # claude, gemini or openai; none until the Admin chooses (prompt 10)
    model: Optional[str] = None
    fallback_model: Optional[str] = None           # the same provider's stronger model, once on a refusal (prompt 10)
    secret_ref: Optional[str] = None
    date_order: str = "MDY"
    lookup_merchants: bool = False                 # "Look up merchants on the web" (build prompt 6, B3); off


# The read model and the fallback model per provider (build prompt 10, Part C; owner 12/02: "Haiku, Sonnet on failure").
# A refused read is tried ONCE more on the fallback model of the SAME provider, never on another provider.
MODEL_CHOICES = {
    "claude": ("claude-haiku-5-5", "claude-sonnet-5-5"),
    "gemini": ("gemini-3.1-flash-lite", "gemini-3.5-flash"),
    "openai": ("gpt-6-luna", "gpt-6.1-sol"),
    "claude_code_local": ("claude-haiku-5-5", "claude-sonnet-5-5"),     # Claude Code's own --model flag (prompt 11)
}
assert set(MODEL_CHOICES) == set(PROVIDER_CODES)


def choose_provider(settings, provider):
    """The settings with this provider and its two models. The key is not touched: each provider keeps its own
    credential entry (providers.key_store). An unknown provider is a ValueError."""
    if provider not in MODEL_CHOICES:
        raise ValueError("Unknown AI provider")
    read, fallback = MODEL_CHOICES[provider]
    return replace(settings, provider=provider, model=read, fallback_model=fallback)


@dataclass(frozen=True)
class Price:
    input_cents_per_million: int
    output_cents_per_million: int
    web_search_cents_per_thousand: Optional[int] = None   # Claude's web search fee; None: no price, so no search


@dataclass(frozen=True)
class UsageRow:
    """One row per provider call (AG8): who, when, provider, model, form, tokens, estimated cost, outcome.
    Never the file, the fields or the key."""
    used_at: str
    company_id: int
    user_id: int
    provider: str
    model: str
    form_code: str
    input_tokens: int
    output_tokens: int
    cost_millicents: int
    outcome: str
    month: str                # the company's local month, "YYYY-MM" (A4); the caps sum by it
    web_searches: int = 0     # web searches the call made (build prompt 8, Part D); each has its own fee


@dataclass(frozen=True)
class AiPorts:
    settings: object          # .get(company_id) -> AiSettings
    usage: object             # .month_to_date(company_id, month, user_id=None) -> millicents; .append(UsageRow)
    prices: object            # .get(provider, model) -> Price or None
    key: object               # .has_key() -> bool (an AiKeyStore for the company)
    local_agents: object = None   # .status(provider) -> FOUND_SIGNED_IN / FOUND_NOT_SIGNED_IN / NOT_FOUND (prompt 11)


def cost_millicents(price, input_tokens, output_tokens, web_searches=0):
    """Estimated cost, rounded up to the next millicent (an estimate errs high, so the cap errs safe). A web search
    adds its fee: cents per thousand searches is millicents per search."""
    total = input_tokens * price.input_cents_per_million + output_tokens * price.output_cents_per_million
    tokens = -(-total * MILLICENTS_PER_CENT // 1_000_000)
    if web_searches:
        if price.web_search_cents_per_thousand is None:
            raise ValueError("No web search price is set")
        return tokens + web_searches * price.web_search_cents_per_thousand
    return tokens


# --- In-memory fakes ---------------------------------------------------------------------------------------------

@dataclass
class InMemorySettings:
    by_company: dict = field(default_factory=dict)

    def get(self, company_id):
        return self.by_company.get(company_id, AiSettings())


@dataclass
class InMemoryUsage:
    rows: list = field(default_factory=list)

    def month_to_date(self, company_id, month, user_id=None):
        """Sum for a company (and one user when given) in the company's local month "YYYY-MM"."""
        return sum(r.cost_millicents for r in self.rows
                   if r.company_id == company_id and r.month == month
                   and (user_id is None or r.user_id == user_id))

    def append(self, row):
        if not isinstance(row, UsageRow):
            raise TypeError("A usage row is a UsageRow")
        self.rows.append(row)


SEARCH_PRICE_DEFAULTS = {"claude": 1_000}  # planning figure, Admin-editable: Anthropic's listed $10 per 1,000 web
#                                           searches (build prompt 9, item 5); Gemini and OpenAI make none

# The price table's seed rows (build prompt 10): cents per million tokens, standard tier, the shortest-prompt tier where
# a page lists tiers. PLANNING FIGURES, read 2026-12-02 from each provider's pricing page; Admin-editable later.
#   Anthropic  https://platform.claude.com/docs/en/about-claude/pricing  (Haiku 5.5: prompts up to 100,000 tokens)
#   Google     https://aistudio.google.com/docs/pricing                   (gemini-3.5-flash is not listed: no row)
#   OpenAI     https://developers.openai.com/api/docs/pricing              (short context, up to 272K input tokens)
SEED_PRICES = {
    ("claude", "claude-haiku-5-5"): Price(10, 50),             # $0.10 / $0.50, read 2026-12-02
    ("claude", "claude-sonnet-5-5"): Price(200, 1_000),        # $2 / $10, read 2026-12-02
    ("gemini", "gemini-3.1-flash-lite"): Price(25, 150),       # $0.25 / $1.50, read 2026-12-02
    ("openai", "gpt-6-luna"): Price(10, 50),                   # $0.10 / $0.50, read 2026-12-02
    ("openai", "gpt-6.1-sol"): Price(200, 1_000),              # $2.00 / $10.00, read 2026-12-02
}


@dataclass
class InMemoryLocalAgents:
    """provider code -> status, as this computer would answer; a provider not listed is not found."""
    statuses: dict = field(default_factory=dict)

    def status(self, provider):
        return self.statuses.get(provider, NOT_FOUND)


@dataclass
class InMemoryPrices:
    """(provider code, model) -> Price. A Claude price with no search fee of its own gets the default above; a price
    that names one keeps it. No price at all is still None, so no call and no search."""
    by_model: dict = field(default_factory=dict)        # (provider code, model) -> Price

    @classmethod
    def seeded(cls):
        """The stand-in table with the seed rows above."""
        return cls(dict(SEED_PRICES))

    def get(self, provider, model):
        provider = api_provider(provider)               # a local agent: its maker's API price (prompt 11)
        price = self.by_model.get((provider, model))
        default = SEARCH_PRICE_DEFAULTS.get(provider)
        if price is not None and price.web_search_cents_per_thousand is None and default is not None:
            return replace(price, web_search_cents_per_thousand=default)
        return price
