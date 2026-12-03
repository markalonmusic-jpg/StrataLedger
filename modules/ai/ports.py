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
PROVIDER_CODES = ("claude", "gemini", "openai", "claude_code_local", "codex_local")   # the Admin picks one; no default
# Build prompts 11 and 13: a coding agent installed on this computer, using the person's own sign-in. The choice is
# stored with the company, but whether it can be used is this computer's (the local_agents port): on a computer
# without it the gate refuses with "not found". Claude Code runs with every tool off; Codex is locked down as far as
# it goes and can still read files (owner 12/02 12:55 PM: "Offer it anyway, with a warning"), so choosing it needs
# the Admin's tick on the warning (choose_provider; providers.choice_warnings).
LOCAL_PROVIDERS = ("claude_code_local", "codex_local")
# The API whose price rows and token figures a provider uses: a local agent is priced at its maker's API price, so the
# company and per-person caps work the same way (the person's own plan is what really pays).
API_PROVIDER = {"claude_code_local": "claude", "codex_local": "openai"}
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
    # The Admin's tick on the Codex warning (build prompt 13): who (user id) and when (UTC ISO 8601). Stand-in only:
    # the real columns go to the schema lane.
    codex_risk_accepted_by: Optional[int] = None
    codex_risk_accepted_at: Optional[str] = None
    # The tools still on that the Admin saw in the warning when ticking (build prompt 15, Part B). When this
    # computer's Codex reports a different list, the gate clears the tick and refuses until an Admin ticks again.
    codex_risk_still_on: Optional[tuple] = None
    # The Codex version and full install path the Admin approved (build prompt 18). Before every Codex read the gate
    # runs `codex --version`; a different version or path re-reads the tool list. Same list: these are updated to the
    # new ones. Stand-in only, like the two above.
    codex_risk_version: Optional[str] = None
    codex_risk_path: Optional[str] = None


# The read model and the fallback model per provider (build prompt 10, Part C; owner 12/02: "Haiku, Sonnet on failure").
# A refused read is tried ONCE more on the fallback model of the SAME provider, never on another provider.
MODEL_CHOICES = {
    "claude": ("claude-haiku-5-5", "claude-sonnet-5-5"),
    "gemini": ("gemini-3.1-flash-lite", "gemini-3.8-flash"),   # 3.8 Flash: "the current Flash" (build prompt 14)
    "openai": ("gpt-6-luna", "gpt-6.1-sol"),
    "claude_code_local": ("claude-haiku-5-5", "claude-sonnet-5-5"),     # Claude Code's own --model flag (prompt 11)
    "codex_local": ("gpt-6-luna", "gpt-6.1-sol"),                        # Codex's own -m flag (prompt 13)
}
assert set(MODEL_CHOICES) == set(PROVIDER_CODES)


class CodexRiskNotAccepted(ValueError):
    """Codex was chosen without the Admin's tick on its warning (build prompt 13): the choice is not saved."""


class CodexToolsUnknown(CodexRiskNotAccepted):
    """The tick was given while the list of Codex tools still on could not be read (build prompt 16, Part A)."""


CODEX_TOOLS_UNKNOWN = ("Melara could not check which Codex tools are on, so Codex can't be approved. Check that Codex "
                       "is installed and signed in, then refresh.")
NO_CODEX_TICK = {"codex_risk_accepted_by": None, "codex_risk_accepted_at": None, "codex_risk_still_on": None,
                 "codex_risk_version": None, "codex_risk_path": None}


@dataclass(frozen=True)
class CodexInstall:
    """What `codex --version` answered just now (build prompt 18): the full path that was run and the version."""
    path: str
    version: str


def tools_unread(names):
    """True when a list of tools still on could not be read: none, one naming "unknown" (codex_agent._still_on), or
    an empty one (build prompt 17: Codex always has at least one tool on, so an empty list was not read properly;
    the warning shows it as "unknown" too, providers.choice_warnings)."""
    return not names or "unknown" in names


def choose_provider(settings, provider, *, accepted_by=None, accepted_at=None, still_on_seen=None, version_seen=None,
                    path_seen=None):
    """The settings with this provider and its two models. The key is not touched: each provider keeps its own
    credential entry (providers.key_store). An unknown provider is a ValueError. Codex on this computer is saved only
    with the Admin's tick on its warning, recorded with who (`accepted_by`), when (`accepted_at`) and the tools still
    on that the warning showed (`still_on_seen`, build prompt 15); without who and when, CodexRiskNotAccepted; with a
    list that could not be read, CodexToolsUnknown with its fixed sentence (build prompt 16, Part A). The version and
    full install path the warning was read from (`version_seen`, `path_seen`: the Detection's) are stored with the
    tick (build prompt 18); without them, the first read finds them different and re-reads the list. Choosing any
    other provider clears the tick, so changing back to Codex asks again."""
    if provider not in MODEL_CHOICES:
        raise ValueError("Unknown AI provider")
    read, fallback = MODEL_CHOICES[provider]
    if provider == "codex_local":
        if accepted_by is None or not accepted_at:
            raise CodexRiskNotAccepted("Tick \"I understand\" on the Codex warning to choose Codex.")
        if tools_unread(still_on_seen):
            raise CodexToolsUnknown(CODEX_TOOLS_UNKNOWN)
        tick = {"codex_risk_accepted_by": accepted_by, "codex_risk_accepted_at": accepted_at,
                "codex_risk_still_on": tuple(still_on_seen), "codex_risk_version": version_seen or None,
                "codex_risk_path": path_seen or None}
    else:
        tick = NO_CODEX_TICK
    return replace(settings, provider=provider, model=read, fallback_model=fallback, **tick)


def codex_changed(still_on_seen, still_on_now):
    """True when the tools still on now differ from the list the Admin saw (build prompt 15, Part B). Order does not
    matter. A list that can't be read (None, empty, or one naming "unknown") on either side counts as changed."""
    if tools_unread(still_on_seen) or tools_unread(still_on_now):
        return True
    return set(still_on_seen) != set(still_on_now)


@dataclass(frozen=True)
class Price:
    input_cents_per_million: int
    output_cents_per_million: int
    web_search_cents_per_thousand: Optional[int] = None   # Claude's web search fee; None: no price, so no search
    # Prices by prompt length (build prompt 12, Part A). All None: one rate, as before. A call whose input tokens are
    # OVER long_prompt_over_tokens has every one of its tokens, input and output, priced at the long rates. With a
    # threshold but no long rates, such a call has no price, so the gate refuses it ("price not set").
    long_prompt_over_tokens: Optional[int] = None
    long_input_cents_per_million: Optional[int] = None
    long_output_cents_per_million: Optional[int] = None

    def __post_init__(self):
        long_rates = (self.long_input_cents_per_million, self.long_output_cents_per_million)
        if self.long_prompt_over_tokens is None and any(r is not None for r in long_rates):
            raise ValueError("Long-prompt rates need the prompt length they start over")
        if self.long_prompt_over_tokens is not None and (isinstance(self.long_prompt_over_tokens, bool)
                                                         or not isinstance(self.long_prompt_over_tokens, int)
                                                         or self.long_prompt_over_tokens < 1):
            raise ValueError("The long-prompt threshold is a positive number of tokens")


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
    local_agents: object = None   # .status(provider) -> FOUND_SIGNED_IN / FOUND_NOT_SIGNED_IN / NOT_FOUND (prompt 11);
    #                               .still_on(provider) -> the tools still on, or None when unread (prompt 15);
    #                               .check_install(provider) -> CodexInstall or None, run before every Codex read,
    #                               .read_still_on(provider, path) -> that path's tool list, and
    #                               .checked_path(provider) -> the path last checked, for the read (prompt 18)


class UnpricedCall(ValueError):
    """A call over its price's long-prompt threshold, and the price has no long rates: it has no price."""


def rates_for(price, input_tokens):
    """(input, output) cents per million for one call, or None when it has no price (build prompt 12, Part A). Over
    the threshold EVERY token of the call is at the long rates, as Anthropic bills Haiku 5.5 ("a request whose prompt
    is over 100,000 tokens pays higher prices"); OpenAI's page gives its long rates and the threshold (">272K input
    tokens") but not how it bills a long call, so the same whole-call rule is used: it errs high."""
    over = price.long_prompt_over_tokens
    if over is None or input_tokens <= over:
        return price.input_cents_per_million, price.output_cents_per_million
    if price.long_input_cents_per_million is None or price.long_output_cents_per_million is None:
        return None
    return price.long_input_cents_per_million, price.long_output_cents_per_million


def estimate_millicents(price, input_tokens, output_tokens, web_searches=0):
    """The gate's estimate before a call: None when there is no price (no row, or a call over the long-prompt
    threshold with no long rates), so the gate refuses with "price not set" and nothing is sent."""
    if price is None or rates_for(price, input_tokens) is None:
        return None
    return cost_millicents(price, input_tokens, output_tokens, web_searches)


def usage_millicents(price, input_tokens, output_tokens, web_searches=0):
    """The usage row's cost after a call that was made. A call that came back longer than its price covers (its
    estimate was under the threshold, its real prompt over it, and no long rates) is recorded at the short rates,
    the only figure there is, rather than at nothing. That can err low; accepted by the architect chat (build prompt
    14, item 4: prompt 12's answer 3), and no seed row today has a threshold without long rates."""
    try:
        return cost_millicents(price, input_tokens, output_tokens, web_searches)
    except UnpricedCall:
        short = replace(price, long_prompt_over_tokens=None, long_input_cents_per_million=None,
                        long_output_cents_per_million=None)
        return cost_millicents(short, input_tokens, output_tokens, web_searches)


def cost_millicents(price, input_tokens, output_tokens, web_searches=0):
    """Estimated cost, rounded up to the next millicent (an estimate errs high, so the cap errs safe). A web search
    adds its fee: cents per thousand searches is millicents per search. A call over the long-prompt threshold with
    no long rates raises UnpricedCall."""
    rates = rates_for(price, input_tokens)
    if rates is None:
        raise UnpricedCall("No price is set for a prompt this long")
    total = input_tokens * rates[0] + output_tokens * rates[1]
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

    def clear_codex_tick(self, company_id):
        """Forget the Admin's tick on the Codex warning (build prompt 15, Part B): Codex changed since it was given.
        Stand-in only: the real write goes through the AI settings service, audit-logged, with the schema lane."""
        self.by_company[company_id] = replace(self.get(company_id), **NO_CODEX_TICK)

    def update_codex_install(self, company_id, version, path):
        """Codex was updated or moved and its tool list is the one the Admin approved (build prompt 18): keep the tick
        and store the new version and path, so the next read does not re-read the list. Stand-in only: the real write
        goes through the AI settings service with the schema lane."""
        self.by_company[company_id] = replace(self.get(company_id), codex_risk_version=version, codex_risk_path=path)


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

# The price table's seed rows (build prompts 10 and 12): cents per million tokens, standard tier, with the long-prompt
# tier where a page lists one. PLANNING FIGURES, read 2026-12-02 from each provider's pricing page; Admin-editable
# later. Note for the real price table (Area 20 / 18): it needs the same three long-prompt columns.
#   Anthropic  https://platform.claude.com/docs/en/about-claude/pricing  (Haiku 5.5: prompts up to 100,000 tokens)
#   Google     https://aistudio.google.com/docs/pricing                   (ai.google.dev/pricing redirects here)
#   OpenAI     https://developers.openai.com/api/docs/pricing              (short context, up to 272K input tokens)
SEED_PRICES = {
    # $0.10 / $0.50 up to 100,000 tokens; "for prompts over 100,000 tokens" $0.50 / $2.50. Planning figure, read 2026-12-02
    ("claude", "claude-haiku-5-5"): Price(10, 50, long_prompt_over_tokens=100_000,
                                          long_input_cents_per_million=50, long_output_cents_per_million=250),
    ("claude", "claude-sonnet-5-5"): Price(200, 1_000),        # $2 / $10, no long tier ("full 1M ... at standard
    #                                                            pricing"). Planning figure, read 2026-12-02
    ("gemini", "gemini-3.1-flash-lite"): Price(25, 150),       # $0.25 / $1.50, no tier. Planning figure, read 2026-12-02
    # Gemini 3.8 Flash: "$1.50 starting January 1, 2027" input, "$7.50 starting January 1, 2027" output; NOT the
    # introductory $0.75 / $3.75 "through December 31, 2026", so the estimate errs high (build prompt 14). No prompt-
    # length tier. Planning figure, read 2026-12-02
    ("gemini", "gemini-3.8-flash"): Price(150, 750),
    # Short context (<=272K input tokens) $0.10 / $0.50; long context (>272K) $0.20 / $0.75. Planning figure, read 2026-12-02
    ("openai", "gpt-6-luna"): Price(10, 50, long_prompt_over_tokens=272_000,
                                    long_input_cents_per_million=20, long_output_cents_per_million=75),
    # Short context $2.00 / $10.00; long context $4.00 / $15.00. Planning figure, read 2026-12-02
    ("openai", "gpt-6.1-sol"): Price(200, 1_000, long_prompt_over_tokens=272_000,
                                     long_input_cents_per_million=400, long_output_cents_per_million=1_500),
}
# OpenAI's threshold is read as 272,000 tokens (the page says "272K"); the lower reading errs high. That reading and
# the whole-call rule for OpenAI's long tier were accepted by the architect chat (build prompt 14, item 4).


@dataclass
class InMemoryLocalAgents:
    """provider code -> status, as this computer would answer; a provider not listed is not found. `tools_on`:
    provider code -> the tools still on (prompt 15); a provider not listed has a list that can't be read. `installs`:
    provider code -> CodexInstall, what `codex --version` answers before a read (prompt 18); not listed: not found."""
    statuses: dict = field(default_factory=dict)
    tools_on: dict = field(default_factory=dict)
    installs: dict = field(default_factory=dict)
    checked: dict = field(default_factory=dict)
    list_reads: list = field(default_factory=list)

    def status(self, provider):
        return self.statuses.get(provider, NOT_FOUND)

    def still_on(self, provider):
        return self.tools_on.get(provider)

    def check_install(self, provider):
        install = self.installs.get(provider)
        if install is None:
            self.checked.pop(provider, None)
        else:
            self.checked[provider] = install.path
        return install

    def read_still_on(self, provider, path):
        self.list_reads.append((provider, path))
        return self.tools_on.get(provider)

    def checked_path(self, provider):
        return self.checked.get(provider)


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
