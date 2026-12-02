"""The merchant look-up (build prompt 6, B3): one cleaned merchant name in, one category from the fixed list out.

    lookup_merchant(context, ports, provider, name) -> a category, or None when no look-up may be made

What is sent: the cleaned merchant name and the category list, nothing else (no amount, date, account, the rest of the
description, or the company's name). A reply outside the list is `unknown`.

Search only when unsure (owner 12/02 1:22 AM, build prompt 8, Part D): the model answers from what it already knows
first. Only when that answer is `unknown`, and only on a provider that can search (Claude's web search tool; Gemini
makes no search call, so its `unknown` stays "Not sure"), one more call searches the web once for the cleaned name.
The gate runs again before it, its estimate including the search fee; its usage row records the searches made.

Order: no name, no look-up (the local kinds never reach here); the setting "Look up merchants on the web" must be on;
the cache is asked first, so each merchant is asked once per company; then the gate (form `lookup.merchant`, the same
gate as a reader call: authorize ai.use, the switches, the key, the paid plan, the model, the price and the caps); then
one call and its usage row, and the search call when it applies (form `lookup.merchant_search`). A failed call is
recorded and gives None; a search that fails or is not allowed by the gate gives `unknown` and is not cached, so a
later line asks again. The knowledge step's own `unknown` is cached on its own (build prompt 9, item 4), so that later
line retries only the search, not the knowledge call.
"""
from dataclasses import dataclass, field

from modules.ai import gate
from modules.ai.banklines import UNKNOWN, category_or_unknown, merchant_name
from modules.ai.ports import estimate_millicents, usage_millicents
from modules.ai.provider import ProviderError

FORM_CODE = "lookup.merchant"
SEARCH_FORM_CODE = "lookup.merchant_search"
SETTING_LABEL = "Look up merchants on the web"
INPUT_TOKENS = 600                # planning figures: the fixed text, the list and one name; one short JSON reply
OUTPUT_TOKENS = 100
SEARCH_INPUT_TOKENS = 10_000      # planning figures: the search results enter the context; one short reply
SEARCH_OUTPUT_TOKENS = 1_024


# --- The ports -------------------------------------------------------------------------------------------------------

@dataclass
class InMemoryMerchantCache:
    """(company id, merchant) -> category. The database-backed one comes with the bank tables. `model_unknown` holds,
    on its own, the merchants the knowledge step could not place (build prompt 9, item 4): a later line for one of
    them retries only the search, never the knowledge call."""
    entries: dict = field(default_factory=dict)
    model_unknown: set = field(default_factory=set)

    def get(self, company_id, merchant):
        return self.entries.get((company_id, merchant.casefold()))

    def put(self, company_id, merchant, category):
        self.entries[(company_id, merchant.casefold())] = category

    def model_knew_nothing(self, company_id, merchant):
        return (company_id, merchant.casefold()) in self.model_unknown

    def put_model_unknown(self, company_id, merchant):
        self.model_unknown.add((company_id, merchant.casefold()))


class FakeMerchantProvider:
    """Answers from a dict (merchant -> raw category text), records each name asked, touches no network. With
    `search` (a dict, merchant -> raw category text) it can also search, as Claude can; without it, it cannot, as
    Gemini cannot."""

    def __init__(self, answers=None, error=None, search=None, search_error=None):
        self._answers, self._error = dict(answers or {}), error
        self.asked, self.searched = [], []
        if search is not None:
            self._search, self._search_error = dict(search), search_error
            self.search_merchant = self._search_merchant

    def _search_merchant(self, name):
        self.searched.append(name)
        if self._search_error is not None:
            raise self._search_error
        return category_or_unknown(self._search.get(name)), 9_000, 30, 1

    def categorize_merchant(self, name):
        self.asked.append(name)
        if self._error is not None:
            raise self._error
        return category_or_unknown(self._answers.get(name)), 400, 20


# --- The look-up -----------------------------------------------------------------------------------------------------

def lookup_merchant(context, ports, provider, name, *, cache):
    """`ports` is AiPorts; `provider.categorize_merchant(name)` returns (category, tokens in, tokens out)."""
    if not name:
        return None
    settings = ports.settings.get(context.company_id)
    if not settings.lookup_merchants:
        return None
    name = merchant_name(name)
    cached = cache.get(context.company_id, name)
    if cached is not None:
        return cached
    price = ports.prices.get(settings.provider, settings.model) if settings.model else None
    search = getattr(provider, "search_merchant", None)
    if cache.model_knew_nothing(context.company_id, name):
        category = UNKNOWN                             # asked before: only the search is retried (prompt 9, item 4)
    else:
        category = _ask_model(context, ports, settings, price, provider, name)
        if category is None:
            return None
        if category == UNKNOWN and callable(search):
            cache.put_model_unknown(context.company_id, name)
    if category == UNKNOWN and callable(search):
        category = _search(context, ports, settings, price, search, name)
        if category is None:
            return UNKNOWN                             # the search did not happen or failed: not cached
    cache.put(context.company_id, name, category)
    return category


def _ask_model(context, ports, settings, price, provider, name):
    """The knowledge call: a category, or None when the gate refuses it or it fails."""
    estimate = estimate_millicents(price, INPUT_TOKENS, OUTPUT_TOKENS)
    if not gate.check_before_read(context, ports, estimate).ok:
        return None
    try:
        category, tokens_in, tokens_out = provider.categorize_merchant(name)
    except ProviderError as error:
        word = "failed: provider" + (f" {error.status}" if error.status is not None else "")
        _record(context, ports, settings, price, 0, 0, word)
        return None
    _record(context, ports, settings, price, tokens_in, tokens_out, "read")
    return category_or_unknown(category)


def _search(context, ports, settings, price, search, name):
    """The one search call, or None when the gate refuses it, there is no search price, or it fails."""
    if price is None or price.web_search_cents_per_thousand is None:
        return None
    estimate = estimate_millicents(price, SEARCH_INPUT_TOKENS, SEARCH_OUTPUT_TOKENS, web_searches=1)
    if not gate.check_before_read(context, ports, estimate).ok:
        return None
    try:
        category, tokens_in, tokens_out, searches = search(name)
    except ProviderError as error:
        word = "failed: provider" + (f" {error.status}" if error.status is not None else "")
        _record(context, ports, settings, price, 0, 0, word, SEARCH_FORM_CODE)
        return None
    _record(context, ports, settings, price, tokens_in, tokens_out, "read", SEARCH_FORM_CODE, searches)
    return category_or_unknown(category)


def _record(context, ports, settings, price, tokens_in, tokens_out, outcome, form_code=FORM_CODE, searches=0):
    gate.record_usage(context, ports, provider=settings.provider, model=settings.model, form_code=form_code,
                      input_tokens=tokens_in, output_tokens=tokens_out,
                      cost_millicents=usage_millicents(price, tokens_in, tokens_out, web_searches=searches),
                      outcome=outcome, web_searches=searches)
