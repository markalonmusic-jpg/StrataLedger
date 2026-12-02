"""The merchant look-up (build prompt 6, B3): one cleaned merchant name in, one category from the fixed list out.

    lookup_merchant(context, ports, provider, name) -> a category, or None when no look-up may be made

What is sent: the cleaned merchant name and the category list, nothing else (no amount, date, account, the rest of the
description, or the company's name). Neither adapter uses a web tool: the model answers from what it already knows,
so an unfamiliar business comes back `unknown`. A reply outside the list is `unknown`.

Order: no name, no look-up (the local kinds never reach here); the setting "Look up merchants on the web" must be on;
the cache is asked first, so each merchant is asked once per company; then the gate (form `lookup.merchant`, the same
gate as a reader call: authorize ai.use, the switches, the key, the paid plan, the model, the price and the caps); then
one call and its usage row. A failed call is recorded and gives None; it is not cached, so a later line asks again.
"""
from dataclasses import dataclass, field

from modules.ai import gate
from modules.ai.banklines import category_or_unknown, merchant_name
from modules.ai.ports import cost_millicents
from modules.ai.provider import ProviderError

FORM_CODE = "lookup.merchant"
SETTING_LABEL = "Look up merchants on the web"
INPUT_TOKENS = 600                # planning figures: the fixed text, the list and one name; one short JSON reply
OUTPUT_TOKENS = 100


# --- The ports -------------------------------------------------------------------------------------------------------

@dataclass
class InMemoryMerchantCache:
    """(company id, merchant) -> category. The database-backed one comes with the bank tables."""
    entries: dict = field(default_factory=dict)

    def get(self, company_id, merchant):
        return self.entries.get((company_id, merchant.casefold()))

    def put(self, company_id, merchant, category):
        self.entries[(company_id, merchant.casefold())] = category


class FakeMerchantProvider:
    """Answers from a dict (merchant -> raw category text), records each name asked, touches no network."""

    def __init__(self, answers=None, error=None):
        self._answers, self._error = dict(answers or {}), error
        self.asked = []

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
    estimate = cost_millicents(price, INPUT_TOKENS, OUTPUT_TOKENS) if price else None
    if not gate.check_before_read(context, ports, estimate).ok:
        return None
    try:
        category, tokens_in, tokens_out = provider.categorize_merchant(name)
    except ProviderError as error:
        word = "failed: provider" + (f" {error.status}" if error.status is not None else "")
        _record(context, ports, settings, price, 0, 0, word)
        return None
    category = category_or_unknown(category)
    _record(context, ports, settings, price, tokens_in, tokens_out, "read")
    cache.put(context.company_id, name, category)
    return category


def _record(context, ports, settings, price, tokens_in, tokens_out, outcome):
    gate.record_usage(context, ports, provider=settings.provider, model=settings.model, form_code=FORM_CODE,
                      input_tokens=tokens_in, output_tokens=tokens_out,
                      cost_millicents=cost_millicents(price, tokens_in, tokens_out), outcome=outcome)
