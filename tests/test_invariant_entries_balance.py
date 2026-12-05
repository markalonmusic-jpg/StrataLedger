"""Owner invariant INV-GL1. The posted ledger balances and a one-cent manual difference writes nothing."""

import pytest

from modules.services import ledger
from modules.services.errors import PostingError
from tests.authz_world import world  # noqa: F401
from tests.test_ledger_posting import A, ctx, draft, env, keyed, snapshot  # noqa: F401


def test_invariant_entries_balance(env, ctx):
    entries = [
        draft(env, entry_lines=[
            {"account_id": A(env, "cash"), "debit_cents": amount},
            {"account_id": A(env, "sales"), "credit_cents": amount},
        ])
        for amount in (125_000, 133_333)
    ]
    for entry_id in entries:
        ledger.post_journal_entry(ctx, entry_id, confirm=True)

    result = env.rows("PARENT", """
        SELECT entry.entry_id, SUM(line.debit_cents) AS debits, SUM(line.credit_cents) AS credits
        FROM journal_entry AS entry JOIN journal_line AS line ON line.entry_id = entry.entry_id
        WHERE entry.is_posted = 1
        GROUP BY entry.entry_id
        ORDER BY entry.entry_id
    """)
    assert result == [
        {"entry_id": entries[0], "debits": 125_000, "credits": 125_000},
        {"entry_id": entries[1], "debits": 133_333, "credits": 133_333},
    ]

    invalid = draft(env, entry_lines=[
        {"account_id": A(env, "cash"), "debit_cents": 125_000},
        {"account_id": A(env, "sales"), "credit_cents": 124_999},
    ])
    before = snapshot(env)
    with pytest.raises(PostingError, match="does not balance"):
        ledger.post_journal_entry(ctx, invalid, confirm=True)
    assert snapshot(env) == before
