"""Schema pass 2.9, area 12 (bank and reconciliation): tables, columns, checks, indexes, guard and audit triggers.

Schema only (docs/replan_2.9/area_12_bank_and_reconciliation.md plus the owner's 2026-12-01 01:05 amendments:
rules-based posting and statement files). The services that use these objects come later. Every guard trigger shows
an allowed and a refused case.
"""
import json
import sqlite3

import pytest

import modules.database as database
from tests.ledger_helpers import atomic, ensure_period, make_account, post, rejects, seal_columns
from tests.test_schema_replan import ALL, columns, insert, insert_sql, missing_audit, table_sql

AT = "2026-04-01T09:00:00+00:00"


@pytest.fixture
def conn(fresh_company):
    connection = database.get_connection(fresh_company)
    yield connection
    connection.close()


def bank(conn, code="1010", **values):
    account = make_account(conn, code)
    return insert(conn, "bank_account", account_id=account, **values), account


def recon(conn, bank_id, date="2026-03-31", **values):
    row = {"bank_account_id": bank_id, "beginning_balance_cents": 0, "statement_date": date,
           "statement_balance_cents": 0}
    row.update(values)
    return insert(conn, "bank_reconciliation", **row)


def finish(conn, recon_id):
    conn.execute("UPDATE bank_reconciliation SET state = 'Finished', finished_by = 1, finished_at = ? "
                 "WHERE recon_id = ?", (AT, recon_id))


def posted_line(conn, account=None):
    """A posted two-line entry; returns (entry_id, line_id on `account` or the first line)."""
    from tests.ledger_helpers import make_entry
    entry = make_entry(conn, [(1000, 0), (0, 1000)])
    if account is not None:
        conn.execute("UPDATE journal_line SET account_id = ? WHERE entry_id = ? AND debit_cents > 0", (account, entry))
    post(conn, entry)
    return entry, conn.execute("SELECT line_id FROM journal_line WHERE entry_id = ? ORDER BY line_id",
                               (entry,)).fetchone()[0]


# --- bank_account -----------------------------------------------------------------------------------------------

def test_bank_account_kind_flags_and_rules_posting_defaults(conn):
    bank_id, _ = bank(conn)
    row = conn.execute("SELECT kind, is_active, feed_provider, statement_format, rules_posting_enabled, "
                       "rules_posting_limit_cents, row_version FROM bank_account WHERE bank_account_id = ?",
                       (bank_id,)).fetchone()
    assert tuple(row) == ("Checking", 1, "File", None, 0, 50000, 1)  # $500.00, switch off


@pytest.mark.parametrize("column, value, ok", [
    ("kind", "Credit card", True), ("kind", "Cash", True), ("kind", "Savings", True), ("kind", "Brokerage", False),
    ("kind", None, False), ("is_active", 2, False), ("feed_provider", "Ramp", False),
    ("statement_format", "OFX", True), ("statement_format", "PDF", False), ("statement_format", "QBO", True),
    ("rules_posting_enabled", 2, False), ("rules_posting_limit_cents", -1, False),
    ("rules_posting_limit_cents", 100.5, False), ("rules_posting_limit_cents", 0, True), ("row_version", 0, False)])
def test_bank_account_checks(conn, column, value, ok):
    account = make_account(conn, "2040")
    assert rejects(conn, *insert_sql("bank_account", account_id=account, **{column: value})) is (not ok)


def test_the_bank_account_audit_row_never_holds_the_full_numbers(conn):
    conn.execute("UPDATE audit_context SET user_id = 1, terminal_id = 'test' WHERE id = 1")
    bank_id, _ = bank(conn, routing_number="123456789", account_number="987654321", account_last4="4321",
                      kind="Savings")
    rows = conn.execute("SELECT new_value FROM audit_log WHERE table_name = 'bank_account' AND record_id = ?",
                        (bank_id,)).fetchall()
    value = json.loads(rows[0][0])
    assert value["kind"] == "Savings" and value["account_last4"] == "4321" and value["rules_posting_limit_cents"] == 50000
    assert "987654321" not in rows[0][0] and "123456789" not in rows[0][0]


# --- bank_statement_line ----------------------------------------------------------------------------------------

def line(bank_id, **values):
    row = {"bank_account_id": bank_id, "source": "File", "posted_date": "2026-03-03", "amount_cents": 1000,
           "fingerprint": "fp-1"}
    row.update(values)
    return insert_sql("bank_statement_line", **row)


def test_statement_line_states_exclusion_and_posting_fields(conn):
    bank_id, _ = bank(conn)
    assert not rejects(conn, *line(bank_id))
    assert conn.execute("SELECT status, origin, row_version FROM bank_statement_line").fetchone()[:] == \
        ("For review", "Import", 1)
    assert rejects(conn, *line(bank_id, status="Unmatched"))  # the old values are gone
    assert rejects(conn, *line(bank_id, fingerprint=None))
    assert rejects(conn, *line(bank_id, fingerprint=""))
    assert rejects(conn, *line(bank_id, origin="Robot"))
    # Excluded needs the whole trio and a reason; a reason without Excluded is refused
    excluded = dict(status="Excluded", excluded_by=1, excluded_at=AT, exclude_reason="Duplicate of a bank fee")
    assert not rejects(conn, *line(bank_id, **excluded))
    assert rejects(conn, *line(bank_id, status="Excluded"))
    assert rejects(conn, *line(bank_id, **{**excluded, "exclude_reason": "   "}))
    assert rejects(conn, *line(bank_id, **{**excluded, "excluded_by": None}))
    assert rejects(conn, *line(bank_id, exclude_reason="Not excluded", excluded_by=1, excluded_at=AT))
    # Posted needs posted_at and posted_by
    assert not rejects(conn, *line(bank_id, status="Posted", posted_by=1, posted_at=AT))
    assert rejects(conn, *line(bank_id, status="Posted"))
    assert rejects(conn, *line(bank_id, posted_by=1, posted_at=AT))
    assert rejects(conn, *line(bank_id, status="Posted", posted_at=AT))


def test_a_repeated_fingerprint_is_allowed_and_indexed(conn):
    bank_id, _ = bank(conn)
    insert(conn, "bank_statement_line", bank_account_id=bank_id, source="File", posted_date="2026-03-03",
           amount_cents=5, fingerprint="same")
    assert not rejects(conn, *line(bank_id, fingerprint="same"))
    assert table_sql(conn, "idx_bank_statement_line_fingerprint") is not None


# --- bank_statement_match ---------------------------------------------------------------------------------------

def test_a_match_names_its_record_and_a_book_line_clears_once(conn):
    bank_id, account = bank(conn)
    entry, journal_line = posted_line(conn, account)
    stmt = insert(conn, "bank_statement_line", bank_account_id=bank_id, source="File", posted_date="2026-03-03",
                  amount_cents=1000, fingerprint="m1")
    base = dict(statement_line_id=stmt, journal_line_id=journal_line, record_type="Deposit", record_id=1,
                match_kind="Match", amount_cents=1000, matched_by=1, matched_at=AT)
    for column, value in (("record_type", "Cheque"), ("match_kind", "Guess"), ("record_id", None),
                          ("journal_line_id", None), ("journal_line_id", 99999)):
        assert rejects(conn, *insert_sql("bank_statement_match", **{**base, column: value})), column
    assert "payment_id" not in columns(conn, "bank_statement_match")
    first = insert(conn, "bank_statement_match", **base)
    assert rejects(conn, *insert_sql("bank_statement_match", **base))  # one live match per book line
    conn.execute("UPDATE bank_statement_match SET released_at = ?, released_by = 1, release_reason = 'Wrong line' "
                 "WHERE match_id = ?", (AT, first))
    assert not rejects(conn, *insert_sql("bank_statement_match", **base))  # a released line can match again


# --- bank_reconciliation, events, clearing ----------------------------------------------------------------------

def test_a_reconciliation_has_a_state_one_open_per_account_and_one_per_date(conn):
    bank_id, _ = bank(conn)
    other, _ = bank(conn, "1020")
    first = recon(conn, bank_id)
    assert conn.execute("SELECT state, row_version FROM bank_reconciliation WHERE recon_id = ?",
                        (first,)).fetchone()[:] == ("In progress", 1)
    assert rejects(conn, *insert_sql("bank_reconciliation", bank_account_id=bank_id, beginning_balance_cents=0,
                                     statement_date="2026-04-30", statement_balance_cents=0))  # one open
    assert not rejects(conn, *insert_sql("bank_reconciliation", bank_account_id=other, beginning_balance_cents=0,
                                         statement_date="2026-03-31", statement_balance_cents=0))
    finish(conn, first)
    assert rejects(conn, *insert_sql("bank_reconciliation", bank_account_id=bank_id, beginning_balance_cents=0,
                                     statement_date="2026-03-31", statement_balance_cents=0, state="Reopened"))
    conn.execute("UPDATE bank_reconciliation SET state = 'Undone' WHERE recon_id = ?", (first,))
    assert not rejects(conn, *insert_sql("bank_reconciliation", bank_account_id=bank_id, beginning_balance_cents=0,
                                         statement_date="2026-03-31", statement_balance_cents=0))
    assert rejects(conn, *insert_sql("bank_reconciliation", bank_account_id=bank_id, beginning_balance_cents=0,
                                     statement_date="2026-05-31", statement_balance_cents=0, state="Finished"))  # no finish record
    assert "is_complete" not in columns(conn, "bank_reconciliation")


def test_a_finished_reconciliation_keeps_its_account_dates_and_balances(conn):
    bank_id, _ = bank(conn)
    recon_id = recon(conn, bank_id)
    assert not rejects(conn, "UPDATE bank_reconciliation SET statement_balance_cents = 5 WHERE recon_id = ?", (recon_id,))
    finish(conn, recon_id)
    for column, value in (("statement_balance_cents", 9), ("beginning_balance_cents", 9),
                          ("statement_date", "2026-04-30"), ("bank_account_id", bank(conn, "1030")[0])):
        assert rejects(conn, f"UPDATE bank_reconciliation SET {column} = ? WHERE recon_id = ?", (value, recon_id)), column
    assert rejects(conn, "DELETE FROM bank_reconciliation WHERE recon_id = ?", (recon_id,))
    # state moves are service rules, so they are allowed here
    assert not rejects(conn, "UPDATE bank_reconciliation SET state = 'Changed after finish', "
                             "changed_difference_cents = -500 WHERE recon_id = ?", (recon_id,))
    # an unfinished one can be deleted
    other = recon(conn, bank(conn, "1040")[0])
    assert not rejects(conn, "DELETE FROM bank_reconciliation WHERE recon_id = ?", (other,))


def test_reconciliation_events_are_insert_only(conn):
    bank_id, _ = bank(conn)
    recon_id = recon(conn, bank_id)
    event = insert(conn, "bank_reconciliation_event", recon_id=recon_id, event="Started", user_id=1, acted_at=AT)
    assert rejects(conn, "UPDATE bank_reconciliation_event SET reason = 'x' WHERE event_id = ?", (event,))
    assert rejects(conn, "DELETE FROM bank_reconciliation_event WHERE event_id = ?", (event,))
    assert rejects(conn, *insert_sql("bank_reconciliation_event", recon_id=recon_id, event="Rewound", user_id=1,
                                     acted_at=AT))
    assert rejects(conn, *insert_sql("bank_reconciliation_event", recon_id=recon_id, event="Undone", user_id=1,
                                     acted_at=AT))  # Undone needs a reason
    assert not rejects(conn, *insert_sql("bank_reconciliation_event", recon_id=recon_id, event="Undone", user_id=1,
                                         acted_at=AT, reason="Wrong statement"))
    assert rejects(conn, *insert_sql("bank_reconciliation_event", recon_id=9999, event="Started", user_id=1,
                                     acted_at=AT))


def clearing(line_id, **values):
    row = {"journal_line_id": line_id, "state": "Cleared", "cleared_date": "2026-03-31", "cleared_via": "Tick",
           "changed_by": 1, "changed_at": AT}
    row.update(values)
    return insert_sql("bank_line_clearing", **row)


def test_bank_line_clearing_states(conn):
    bank_id, account = bank(conn)
    _, line_id = posted_line(conn, account)
    recon_id = recon(conn, bank_id)
    assert rejects(conn, *clearing(line_id, state="Pending"))
    assert rejects(conn, *clearing(line_id, state="Not cleared"))  # Not cleared has no date
    assert rejects(conn, *clearing(line_id, state="Cleared", cleared_date=None))
    assert rejects(conn, *clearing(line_id, state="Reconciled"))  # Reconciled names its reconciliation
    assert rejects(conn, *clearing(line_id, cleared_via="Telepathy"))
    assert rejects(conn, *clearing(99999))
    assert not rejects(conn, *clearing(line_id, state="Reconciled", recon_id=recon_id))
    assert rejects(conn, *clearing(line_id))  # one row per journal line
    assert rejects(conn, *clearing(line_id, row_version=0))


def test_clearing_rows_of_a_finished_reconciliation_change_only_by_unmatch(conn):
    bank_id, account = bank(conn)
    _, line_id = posted_line(conn, account)
    _, other_line = posted_line(conn, account)
    recon_id = recon(conn, bank_id)
    insert(conn, "bank_line_clearing", journal_line_id=line_id, state="Reconciled", cleared_date="2026-03-31",
           cleared_via="Tick", recon_id=recon_id, changed_by=1, changed_at=AT)
    insert(conn, "bank_line_clearing", journal_line_id=other_line, state="Reconciled", cleared_date="2026-03-31",
           cleared_via="Tick", recon_id=recon_id, changed_by=1, changed_at=AT)
    # while In progress the ticks move freely
    assert not rejects(conn, "UPDATE bank_line_clearing SET cleared_date = '2026-03-30' WHERE journal_line_id = ?", (line_id,))
    finish(conn, recon_id)
    assert rejects(conn, "UPDATE bank_line_clearing SET cleared_date = '2026-03-29' WHERE journal_line_id = ?", (line_id,))
    assert rejects(conn, "UPDATE bank_line_clearing SET state = 'Cleared' WHERE journal_line_id = ?", (line_id,))
    assert rejects(conn, "DELETE FROM bank_line_clearing WHERE journal_line_id = ?", (line_id,))
    assert not rejects(conn, "UPDATE bank_line_clearing SET state = 'Not cleared', cleared_date = NULL, "
                             "cleared_via = NULL, recon_id = NULL WHERE journal_line_id = ?", (line_id,))  # unmatch
    # once the reconciliation leaves Finished (undo, reopen), its rows are free to move
    conn.execute("UPDATE bank_reconciliation SET state = 'Reopened' WHERE recon_id = ?", (recon_id,))
    assert not rejects(conn, "UPDATE bank_line_clearing SET state = 'Cleared' WHERE journal_line_id = ?", (other_line,))


def refusal(conn, sql, params=()):
    """The message the statement is refused with, or None when it is accepted."""
    try:
        conn.execute(sql, params)
    except sqlite3.IntegrityError as error:
        return str(error)
    return None


@pytest.mark.parametrize("state", ["Reconciled", "Cleared"])  # the table's CHECK lets a Cleared row name one too
def test_a_new_clearing_row_never_joins_a_finished_reconciliation(conn, state):
    bank_id, account = bank(conn)
    first, second = posted_line(conn, account)[1], posted_line(conn, account)[1]
    recon_id = recon(conn, bank_id)
    assert not rejects(conn, *clearing(first, state=state, recon_id=recon_id))  # allowed while In progress
    finish(conn, recon_id)
    row = clearing(second, state=state, recon_id=recon_id)
    assert refusal(conn, *row) == "Lines cannot be added to a finished bank reconciliation"
    conn.execute("UPDATE bank_reconciliation SET state = 'Reopened' WHERE recon_id = ?", (recon_id,))
    assert refusal(conn, *row) is None  # allowed once it has left Finished


def test_a_new_clearing_row_outside_a_finished_reconciliation_is_allowed(conn):
    bank_id, account = bank(conn)
    other_bank, other_account = bank(conn, "1050")
    finish(conn, recon(conn, bank_id))
    open_recon = recon(conn, other_bank)
    assert not rejects(conn, *clearing(posted_line(conn, account)[1]))
    assert not rejects(conn, *clearing(posted_line(conn, account)[1], state="Not cleared", cleared_date=None))
    assert not rejects(conn, *clearing(posted_line(conn, other_account)[1], state="Reconciled", recon_id=open_recon))


@pytest.mark.parametrize("start", ["Not cleared", "Cleared", "Reconciled elsewhere"])
@pytest.mark.parametrize("state", ["Reconciled", "Cleared"])
def test_a_clearing_row_never_moves_into_a_finished_reconciliation(conn, start, state):
    bank_id, account = bank(conn)
    other_bank, _ = bank(conn, "1050")
    _, line_id = posted_line(conn, account)
    finished = recon(conn, bank_id)
    finish(conn, finished)
    values = {"Not cleared": dict(state="Not cleared", cleared_date=None), "Cleared": {},
              "Reconciled elsewhere": dict(state="Reconciled", recon_id=recon(conn, other_bank))}[start]
    conn.execute(*clearing(line_id, **values))
    move = ("UPDATE bank_line_clearing SET state = ?, cleared_date = '2026-03-31', recon_id = ? "
            "WHERE journal_line_id = ?", (state, finished, line_id))
    assert refusal(conn, *move) == "Lines of a finished bank reconciliation cannot change"
    conn.execute("UPDATE bank_reconciliation SET state = 'Changed after finish' WHERE recon_id = ?", (finished,))
    assert refusal(conn, *move) is None


@pytest.mark.parametrize("state, elsewhere", [("Cleared", False), ("Cleared", True), ("Reconciled", True),
                                              ("Not cleared", True)])
def test_a_clearing_row_leaves_a_finished_reconciliation_only_by_unmatch(conn, state, elsewhere):
    bank_id, account = bank(conn)
    _, line_id = posted_line(conn, account)
    finished, target = recon(conn, bank_id), recon(conn, bank(conn, "1050")[0])
    conn.execute(*clearing(line_id, state="Reconciled", recon_id=finished))
    finish(conn, finished)
    cleared_date = None if state == "Not cleared" else "2026-03-31"
    move = ("UPDATE bank_line_clearing SET state = ?, cleared_date = ?, recon_id = ? WHERE journal_line_id = ?",
            (state, cleared_date, target if elsewhere else None, line_id))
    assert refusal(conn, *move) == "Lines of a finished bank reconciliation cannot change"
    assert not rejects(conn, "UPDATE bank_line_clearing SET state = 'Not cleared', cleared_date = NULL, "
                             "recon_id = NULL WHERE journal_line_id = ?", (line_id,))  # the unmatch


@pytest.mark.parametrize("state", ["Finished", "Changed after finish", "Reopened", "Undone"])
def test_a_finish_record_is_never_cleared(conn, state):
    bank_id, _ = bank(conn)
    recon_id = recon(conn, bank_id)
    finish(conn, recon_id)
    conn.execute("UPDATE bank_reconciliation SET state = ? WHERE recon_id = ?", (state, recon_id))
    for change in ("finished_at = NULL, finished_by = NULL", "finished_at = NULL", "finished_by = NULL",
                   "finished_at = ''", "finished_at = '  '",
                   "state = 'In progress', finished_at = NULL, finished_by = NULL",
                   "state = 'Reopened', finished_at = NULL, finished_by = NULL"):
        message = refusal(conn, f"UPDATE bank_reconciliation SET {change} WHERE recon_id = ?", (recon_id,))
        assert message == "A finished bank reconciliation cannot be changed", change
    # so the balance stays frozen and the delete guard still holds
    assert rejects(conn, "UPDATE bank_reconciliation SET statement_balance_cents = 9 WHERE recon_id = ?", (recon_id,))
    assert rejects(conn, "DELETE FROM bank_reconciliation WHERE recon_id = ?", (recon_id,))
    assert conn.execute("SELECT finished_by, finished_at, statement_balance_cents FROM bank_reconciliation "
                        "WHERE recon_id = ?", (recon_id,)).fetchone()[:] == (1, AT, 0)


def test_a_finished_reconciliation_keeps_its_id(conn):
    bank_id, account = bank(conn)
    _, line_id = posted_line(conn, account)
    recon_id = recon(conn, bank_id)
    assert not rejects(conn, "UPDATE bank_reconciliation SET recon_id = 50 WHERE recon_id = ?", (recon_id,))
    finish(conn, 50)
    conn.execute("PRAGMA defer_foreign_keys = ON")  # renumber, add a row under the old id, renumber back
    assert refusal(conn, "UPDATE bank_reconciliation SET recon_id = 99 WHERE recon_id = 50") == \
        "A finished bank reconciliation cannot be changed"
    assert rejects(conn, *clearing(line_id, state="Reconciled", recon_id=50))


def test_a_reconciliation_can_be_finished_again(conn):
    bank_id, _ = bank(conn)
    recon_id = recon(conn, bank_id)
    finish(conn, recon_id)
    conn.execute("UPDATE bank_reconciliation SET state = 'Reopened' WHERE recon_id = ?", (recon_id,))
    assert not rejects(conn, "UPDATE bank_reconciliation SET state = 'Finished', finished_by = 2, "
                             "finished_at = '2026-04-02T09:00:00+00:00' WHERE recon_id = ?", (recon_id,))


@pytest.mark.parametrize("event, needs_reason", [("Started", False), ("Finished", False), ("Adjustment posted", False),
                                                 ("Changed", True), ("Reopened", True), ("Undone", True)])
def test_a_changed_reopened_or_undone_event_needs_a_reason(conn, event, needs_reason):
    bank_id, _ = bank(conn)
    recon_id = recon(conn, bank_id)
    history = insert(conn, "period_status_history", period_id=ensure_period(conn, "2026-03-15"), action="Reopen",
                     user_id=1, acted_at=AT, reason="Late bill", via="Period close")
    base = dict(recon_id=recon_id, event=event, user_id=1, acted_at=AT)
    for link in (None, history):  # a history link does not replace the reason
        row = dict(base, period_status_history_id=link)
        assert rejects(conn, *insert_sql("bank_reconciliation_event", **row)) is needs_reason
        assert rejects(conn, *insert_sql("bank_reconciliation_event", **row, reason=""))
        assert rejects(conn, *insert_sql("bank_reconciliation_event", **row, reason="   "))
        assert not rejects(conn, *insert_sql("bank_reconciliation_event", **row, reason="Wrong line matched"))


# --- bank_rule --------------------------------------------------------------------------------------------------

def test_bank_rules(conn):
    bank_id, account = bank(conn)
    ok = dict(name="Home Depot", bank_account_id=bank_id, description_contains="HOME DEPOT", direction="Out",
              account_id=account, amount_min_cents=0, amount_max_cents=50000)
    assert not rejects(conn, *insert_sql("bank_rule", **ok))
    assert conn.execute("SELECT is_active, sort_order, row_version FROM bank_rule").fetchone()[:] == (1, 0, 1)
    for column, value in (("name", " "), ("direction", "Sideways"), ("amount_min_cents", -1),
                          ("amount_max_cents", 1.5), ("description_contains", " "), ("bank_account_id", 9999),
                          ("account_id", 9999), ("is_active", 2), ("amount_min_cents", 60000)):
        assert rejects(conn, *insert_sql("bank_rule", **{**ok, column: value})), column
    assert not rejects(conn, *insert_sql("bank_rule", name="Any account"))  # NULL account = every bank account


# --- deposits and transfers -------------------------------------------------------------------------------------

def test_deposits(conn):
    bank_id, _ = bank(conn)
    base = dict(deposit_number="DEP-1001", bank_account_id=bank_id, deposit_date="2026-03-05", total_cents=5000,
                created_by=1, created_at=AT)
    deposit_id = insert(conn, "deposit", **base)
    assert rejects(conn, *insert_sql("deposit", **base))  # the number is unique
    for column, value in (("total_cents", 0), ("total_cents", 1.5), ("deposit_date", "05/03/2026"),
                          ("bank_account_id", 9999), ("row_version", 0)):
        assert rejects(conn, *insert_sql("deposit", **{**base, "deposit_number": "DEP-1002", column: value})), column
    assert rejects(conn, *insert_sql("deposit", **{**base, "deposit_number": "DEP-1003", "voided_by": 1}))  # void trio
    assert not rejects(conn, *insert_sql("deposit", **{**base, "deposit_number": "DEP-1004", "voided_by": 1,
                                                       "voided_at": AT, "void_reason": "Entered twice"}))
    from tests.test_schema_replan import make_payment
    payment = make_payment(conn)
    insert(conn, "deposit_line", deposit_id=deposit_id, payment_id=payment, amount_cents=5000)
    assert rejects(conn, *insert_sql("deposit_line", deposit_id=deposit_id, payment_id=payment, amount_cents=5000))
    assert rejects(conn, *insert_sql("deposit_line", deposit_id=deposit_id, payment_id=make_payment(conn), amount_cents=0))
    assert rejects(conn, *insert_sql("deposit_line", deposit_id=9999, payment_id=payment, amount_cents=1))


def test_deposit_numbers_come_from_a_counter(conn):
    assert conn.execute("SELECT id, last_number FROM deposit_sequence").fetchone()[:] == (1, 1000)
    assert rejects(conn, "INSERT INTO deposit_sequence (id, last_number) VALUES (2, 1000)")
    assert rejects(conn, "UPDATE deposit_sequence SET last_number = 5")
    assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' "
                                       "AND tbl_name = 'deposit_sequence' AND name NOT LIKE '%agent_denied%'")] == []  # derived, exempt like voucher_sequence


def test_transfers(conn):
    a, _ = bank(conn)
    b, _ = bank(conn, "2040", kind="Credit card")
    base = dict(from_bank_account_id=a, to_bank_account_id=b, transfer_date="2026-03-06", amount_cents=70000,
                created_by=1, created_at=AT)
    assert not rejects(conn, *insert_sql("bank_transfer", **base))  # paying the card from checking is a transfer
    assert rejects(conn, *insert_sql("bank_transfer", **{**base, "to_bank_account_id": a}))
    assert rejects(conn, *insert_sql("bank_transfer", **{**base, "amount_cents": 0}))
    assert rejects(conn, *insert_sql("bank_transfer", **{**base, "to_bank_account_id": 9999}))
    assert rejects(conn, *insert_sql("bank_transfer", **{**base, "void_reason": "Mistake made"}))


# --- statement files, settings, sources, permissions ------------------------------------------------------------

def batch(bank_id, **values):
    row = {"batch_type": "Bank statement", "file_name": "march.csv", "bank_account_id": bank_id,
           "file_sha256": "a" * 64, "file_format": "CSV", "file_origin": "Dropped file", "line_count": 12}
    row.update(values)
    return insert_sql("import_batch", **row)


def test_a_bank_statement_import_records_the_file_and_where_it_came_from(conn):
    bank_id, _ = bank(conn)
    assert not rejects(conn, *batch(bank_id))
    assert not rejects(conn, *batch(bank_id, file_format="OFX", file_origin="Import screen", file_sha256="b" * 64))
    for column, value in (("file_format", "PDF"), ("file_origin", "Capture inbox"), ("file_sha256", "short"),
                          ("file_sha256", "G" * 64), ("line_count", -1), ("bank_account_id", None),
                          ("file_sha256", None), ("file_format", None), ("file_origin", None)):
        # a hash not used above, so the refusal is the column's own CHECK and not the duplicate-file index
        assert rejects(conn, *batch(bank_id, **{"file_sha256": "c" * 64, column: value})), column
    assert not rejects(conn, *batch(bank_id, file_sha256="c" * 64))  # the same row with nothing wrong is accepted
    assert not rejects(conn, *insert_sql("import_batch", batch_type="Bills", file_name="x.csv"))  # others unchanged


def test_the_same_statement_file_twice_for_one_account_is_refused(conn):
    bank_id, _ = bank(conn)
    conn.execute(*batch(bank_id, file_name="march_checking.csv"))
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed: import_batch.bank_account_id, "
                                                     "import_batch.file_sha256"):
        conn.execute(*batch(bank_id, file_name="march_checking.csv"))
    # the file's content decides, not its name, format or where it came from
    assert rejects(conn, *batch(bank_id, file_name="renamed.csv", file_format="OFX", file_origin="Import screen"))
    assert not rejects(conn, *batch(bank_id, file_name="march_checking.csv", file_sha256="b" * 64))
    assert rejects(conn, "UPDATE import_batch SET file_sha256 = ? WHERE file_sha256 = ?", ("a" * 64, "b" * 64))


def test_the_same_statement_file_for_a_different_account_is_allowed(conn):
    first, _ = bank(conn)
    second, _ = bank(conn, "1011")
    conn.execute(*batch(first))
    conn.execute(*batch(second))
    assert conn.execute("SELECT COUNT(*) FROM import_batch WHERE file_sha256 = ?", ("a" * 64,)).fetchone()[0] == 2


@pytest.mark.parametrize("status", [None, "Imported", "In review", "Approved", "Posted"])
def test_an_active_statement_import_blocks_its_file_and_a_voided_one_frees_it(conn, status):
    bank_id, _ = bank(conn)
    first = conn.execute(*batch(bank_id, status=status)).lastrowid
    assert rejects(conn, *batch(bank_id, status="Imported"))  # refused while the first is active, no status included
    conn.execute("UPDATE import_batch SET status = 'Voided' WHERE batch_id = ?", (first,))  # what Undo import does
    second = conn.execute(*batch(bank_id, status="Imported")).lastrowid
    # the Voided batch keeps its row and its file details
    rows = conn.execute("SELECT batch_id, status, file_name, bank_account_id, file_sha256 FROM import_batch "
                        "ORDER BY batch_id").fetchall()
    assert [tuple(r) for r in rows] == [(first, "Voided", "march.csv", bank_id, "a" * 64),
                                        (second, "Imported", "march.csv", bank_id, "a" * 64)]
    assert rejects(conn, *batch(bank_id, status="Imported"))  # the new import is active, so the file is blocked again
    assert rejects(conn, "UPDATE import_batch SET status = 'Imported' WHERE batch_id = ?", (first,))  # no un-voiding


def test_a_statement_file_can_be_voided_and_imported_more_than_once(conn):
    bank_id, _ = bank(conn)
    for _ in range(3):
        assert not rejects(conn, *batch(bank_id, status="Voided"))
    assert not rejects(conn, *batch(bank_id, status="Imported"))


def test_the_duplicate_file_index_leaves_other_batch_types_alone(conn):
    for bank_id in (None, bank(conn)[0]):
        for _ in range(2):
            assert not rejects(conn, *batch(bank_id, batch_type="Bills"))
    assert not rejects(conn, *batch(bank_id))  # a Bills batch does not block the statement import


def test_company_settings_carry_the_rules_control_and_the_discrepancies_role(conn):
    conn.execute("INSERT INTO company_settings (id, company_name, fiscal_year_start) VALUES (1, 'Co', '01-01')")
    assert conn.execute("SELECT rules_based_posting, reconciliation_discrepancies_acct_id FROM company_settings"
                        ).fetchone()[:] == (0, None)
    assert rejects(conn, "UPDATE company_settings SET rules_based_posting = 2 WHERE id = 1")
    assert rejects(conn, "UPDATE company_settings SET reconciliation_discrepancies_acct_id = 9999 WHERE id = 1")
    account = make_account(conn, "6990")
    assert not rejects(conn, "UPDATE company_settings SET rules_based_posting = 1, "
                             "reconciliation_discrepancies_acct_id = ? WHERE id = 1", (account,))


@pytest.mark.parametrize("source", ["Deposit", "Transfer", "Reconciliation adjustment"])
def test_new_journal_sources_and_the_rule_origin(conn, source):
    period = ensure_period(conn, "2026-03-15")
    base = dict(entry_date="2026-03-15", period_id=period)
    assert not rejects(conn, *insert_sql("journal_entry", **base, source=source))
    assert not rejects(conn, *insert_sql("journal_entry", **base, origin="Rule"))
    assert rejects(conn, *insert_sql("journal_entry", **base, origin="Robot"))
    assert rejects(conn, *insert_sql("journal_entry", **base, source="Wire"))


def test_the_three_bank_permissions_are_seeded(conn):
    rows = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT permission_code, module, is_sensitive FROM permission WHERE permission_code LIKE 'bank.%'")}
    assert rows == {"bank.feed": ("Banking", 0), "bank.reconcile": ("Banking", 0), "bank.unreconcile": ("Banking", 1),
                    "bank.rule_create": ("Banking", 0), "bank.import_edit": ("Banking", 0)}   # the last two: B1
    granted = {r[0] for r in conn.execute("SELECT permission_code FROM role_permission WHERE role_code = 'Admin' "
                                          "AND permission_code LIKE 'bank.%'")}
    assert granted == set(rows)


def test_a_posted_line_has_no_cleared_column_any_more(conn):
    assert "recon_id" not in columns(conn, "journal_line")
    assert table_sql(conn, "journal_line_recon_lock") is None
    assert table_sql(conn, "idx_journal_line_recon_id") is None


def test_the_posted_automatically_review_list_has_an_index(conn):
    sql = table_sql(conn, "idx_journal_entry_rule_posted")
    assert sql is not None and "origin = 'Rule'" in sql


# --- rules-based posting guards (owner 2026-12-01 01:05) --------------------------------------------------------

def rule_entry(conn, account, amount=4218, origin="Rule", date="2026-03-15"):
    """A draft entry of `origin` moving `amount` through the bank or card GL `account`, ready to post."""
    period = ensure_period(conn, date)
    other = make_account(conn, f"5100-{conn.execute('SELECT COUNT(*) FROM account').fetchone()[0]}")
    entry = conn.execute("INSERT INTO journal_entry (entry_date, period_id, created_by, origin, lock_area_code) "
                         "VALUES (?, ?, 1, ?, 'bank_and_card') RETURNING entry_id", (date, period, origin)).fetchone()[0]
    conn.execute("INSERT INTO journal_line (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, ?, 0)",
                 (entry, other, amount))
    conn.execute("INSERT INTO journal_line (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, 0, ?)",
                 (entry, account, amount))
    return entry


def post_error(conn, entry):
    try:
        post(conn, entry)
    except Exception as error:
        return str(error)
    return None


def settings(conn, on):
    conn.execute("INSERT OR IGNORE INTO company_settings (id, company_name, fiscal_year_start) VALUES (1, 'Co', '01-01')")
    conn.execute("UPDATE company_settings SET rules_based_posting = ? WHERE id = 1", (on,))


def test_a_rule_post_is_refused_while_the_company_control_is_off(conn):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 0)
    entry = rule_entry(conn, account)
    assert "turned off for the company" in post_error(conn, entry)
    assert conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (entry,)).fetchone()[0] == 0
    settings(conn, 1)
    assert post_error(conn, entry) is None  # allowed once the control is on


def test_a_rule_post_is_refused_while_the_account_switch_is_off(conn):
    bank_id, account = bank(conn)  # switch off by default
    settings(conn, 1)
    entry = rule_entry(conn, account)
    assert "not turned on for this bank or card account" in post_error(conn, entry)
    conn.execute("UPDATE bank_account SET rules_posting_enabled = 1 WHERE bank_account_id = ?", (bank_id,))
    assert post_error(conn, entry) is None


def test_a_rule_post_over_the_account_limit_is_refused(conn):
    bank_id, account = bank(conn, rules_posting_enabled=1)  # limit $500.00
    settings(conn, 1)
    over = rule_entry(conn, account, amount=61200)  # the $612.00 line waits for a person
    assert "over this account's limit" in post_error(conn, over)
    just_over = rule_entry(conn, account, amount=50001)
    assert "over this account's limit" in post_error(conn, just_over)
    at_limit = rule_entry(conn, account, amount=50000)
    assert post_error(conn, at_limit) is None  # exactly the limit is allowed
    conn.execute("UPDATE bank_account SET rules_posting_limit_cents = 100000 WHERE bank_account_id = ?", (bank_id,))
    assert post_error(conn, over) is None  # a higher limit lets it through


def rule_lines(conn, *lines, origin="Rule"):
    """A draft entry crediting each (account, amount), or debiting it when negative, against one other account."""
    period = ensure_period(conn, "2026-03-15")
    other = make_account(conn, f"5200-{conn.execute('SELECT COUNT(*) FROM account').fetchone()[0]}")
    entry = insert(conn, "journal_entry", entry_date="2026-03-15", period_id=period, created_by=1, origin=origin,
                   lock_area_code="bank_and_card")
    add = "INSERT INTO journal_line (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, ?, ?)"
    for account, amount in lines:
        conn.execute(add, (entry, account, max(-amount, 0), max(amount, 0)))
        conn.execute(add, (entry, other, max(amount, 0), max(-amount, 0)))
    return entry


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("amounts, accepted", [((30000, 30000), False), ((25000, 25000), True),
                                               ((25000, 25001), False), ((20000, 20000, 20000), False)])
def test_the_rule_limit_is_per_entry_and_account(conn, amounts, accepted, sign):
    _, account = bank(conn, rules_posting_enabled=1)  # limit $500.00
    settings(conn, 1)
    error = post_error(conn, rule_lines(conn, *[(account, sign * amount) for amount in amounts]))
    assert (error is None) if accepted else ("over this account's limit" in error)


def test_each_account_in_a_rule_entry_has_its_own_limit(conn):
    _, checking = bank(conn, rules_posting_enabled=1)  # $500.00
    _, card = bank(conn, "2040", kind="Credit card", rules_posting_enabled=1, rules_posting_limit_cents=20000)
    settings(conn, 1)
    # $500.00 and $200.00: each exactly at its own limit, although together they are over both
    fits = rule_lines(conn, (checking, 25000), (card, 10000), (checking, 25000), (card, 10000))
    assert post_error(conn, fits) is None
    for lines in ([(checking, 50000), (card, 20001)], [(checking, 50001), (card, 20000)],
                  [(checking, 100), (card, 15000), (card, 15000)]):  # checking's room is not lent to the card
        assert "over this account's limit" in post_error(conn, rule_lines(conn, *lines)), lines


def test_debits_and_credits_on_one_account_do_not_cancel_out(conn):
    _, account = bank(conn, rules_posting_enabled=1)  # limit $500.00
    settings(conn, 1)
    assert "over this account's limit" in post_error(conn, rule_lines(conn, (account, 30000), (account, -30000)))
    assert post_error(conn, rule_lines(conn, (account, 25000), (account, -25000))) is None


def test_two_rule_entries_are_not_added_together(conn):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 1)
    for _ in range(2):
        assert post_error(conn, rule_lines(conn, (account, 30000))) is None


def test_a_rule_post_to_an_inactive_bank_account_is_refused(conn):
    bank_id, account = bank(conn, rules_posting_enabled=1, is_active=0)
    _, active = bank(conn, "1050", rules_posting_enabled=1)
    settings(conn, 1)
    entry = rule_entry(conn, account)
    assert "inactive bank or card account" in post_error(conn, entry)
    assert "inactive bank or card account" in post_error(conn, rule_lines(conn, (active, 100), (account, 100)))
    assert conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (entry,)).fetchone()[0] == 0
    assert post_error(conn, rule_entry(conn, account, origin="Human")) is None  # only 'Rule' posts are refused here
    conn.execute("UPDATE bank_account SET is_active = 1 WHERE bank_account_id = ?", (bank_id,))
    assert post_error(conn, entry) is None  # allowed once the account is active


def test_a_rule_post_that_passes_all_three_is_accepted(conn):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 1)
    entry = rule_entry(conn, account, amount=4218)  # a $42.18 card line
    assert post_error(conn, entry) is None
    assert conn.execute("SELECT is_posted, origin FROM journal_entry WHERE entry_id = ?", (entry,)).fetchone()[:] == (1, "Rule")
    assert conn.execute("SELECT COUNT(*) FROM journal_entry WHERE origin = 'Rule' AND is_posted = 1").fetchone()[0] == 1


def test_a_rule_entry_with_no_bank_or_card_line_is_refused(conn):
    settings(conn, 1)
    plain = make_account(conn, "7000")  # not a bank account
    entry = rule_entry(conn, plain)
    assert "not turned on for this bank or card account" in post_error(conn, entry)


def test_the_rule_guards_leave_other_origins_alone(conn):
    _, account = bank(conn)  # switch off, control off
    settings(conn, 0)
    for origin in ("Human", "System", "Import"):
        entry = rule_entry(conn, account, amount=99999999, origin=origin)
        assert post_error(conn, entry) is None, origin


def post_as(conn, entry, origin):
    """Post `entry` as ledger_helpers.post does, setting its origin in the same update; the refusal, or None."""
    try:
        with atomic(conn, "post_as"):
            conn.execute("UPDATE entry_number_sequence SET last_number = last_number + 1 WHERE id = 1")
            number = conn.execute("SELECT last_number FROM entry_number_sequence WHERE id = 1").fetchone()[0]
            seal = seal_columns(conn, entry, number, 1, AT)
            conn.execute("UPDATE journal_entry SET is_posted = 1, origin = ?, entry_number = ?, posted_by = 1, "
                         "posted_at = ?, chain_version = ?, chain_key_id = ?, chain_prev_hash = ?, chain_hash = ? "
                         "WHERE entry_id = ?", (origin, number, AT, seal["chain_version"], seal["chain_key_id"],
                                                seal["chain_prev_hash"], seal["chain_hash"], entry))
    except sqlite3.IntegrityError as error:
        return str(error)
    return None


def entry_state(conn, entry):
    return conn.execute("SELECT is_posted, origin FROM journal_entry WHERE entry_id = ?", (entry,)).fetchone()[:]


@pytest.mark.parametrize("origin", ["Human", "System", "Import", "Agent"])
@pytest.mark.parametrize("amount", [4218, 90000])  # inside the limit, and the $900.00 line that needs a person
def test_posting_a_rule_entry_under_another_origin_is_refused(conn, origin, amount):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 1)
    entry = rule_entry(conn, account, amount=amount)
    assert post_as(conn, entry, origin) == "An entry made by a rule keeps its origin"
    assert entry_state(conn, entry) == (0, "Rule")


def test_a_valid_rule_post_that_keeps_its_origin_is_accepted(conn):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 1)
    entry = rule_entry(conn, account, amount=4218)
    assert post_as(conn, entry, "Rule") is None
    assert entry_state(conn, entry) == (1, "Rule")
    over = rule_entry(conn, account, amount=90000)
    assert "over this account's limit" in post_as(conn, over, "Rule")  # naming Rule again skips no guard


@pytest.mark.parametrize("origin", ["Human", "System", "Import"])
def test_a_draft_not_made_by_a_rule_still_posts(conn, origin):
    _, account = bank(conn)  # switch and control off
    settings(conn, 0)
    entry = rule_entry(conn, account, amount=90000, origin=origin)
    assert post_as(conn, entry, origin) is None
    assert entry_state(conn, entry) == (1, origin)


def test_the_rule_guards_run_on_a_draft_relabelled_rule_as_it_posts(conn):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 0)
    entry = rule_entry(conn, account, origin="Human")
    assert "turned off for the company" in post_as(conn, entry, "Rule")


@pytest.mark.parametrize("origin", ["Human", "System", "Import", "Agent"])
def test_a_rule_drafts_origin_never_changes(conn, origin):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 1)
    entry = rule_entry(conn, account, amount=90000)  # the $900.00 line, over the $500.00 limit
    assert refusal(conn, "UPDATE journal_entry SET origin = ? WHERE entry_id = ?", (origin, entry)) == \
        "An entry made by a rule keeps its origin"
    assert refusal(conn, "UPDATE journal_entry SET origin = ?, description = 'x' WHERE entry_id = ?", (origin, entry)) == \
        "An entry made by a rule keeps its origin"
    assert entry_state(conn, entry) == (0, "Rule")
    assert "over this account's limit" in post_error(conn, entry)  # refused at the relabel, so posting still waits


def test_a_rule_draft_is_otherwise_editable(conn):
    _, account = bank(conn, rules_posting_enabled=1)
    settings(conn, 1)
    entry = rule_entry(conn, account)
    assert refusal(conn, "UPDATE journal_entry SET description = 'Card fee', origin = 'Rule' WHERE entry_id = ?",
                   (entry,)) is None
    assert post_error(conn, entry) is None
    assert entry_state(conn, entry) == (1, "Rule")


def test_a_human_draft_can_still_be_edited(conn):
    _, account = bank(conn)
    settings(conn, 0)
    entry = rule_entry(conn, account, origin="Human")
    for sql in ("UPDATE journal_entry SET description = 'Office chairs', reference = 'R-1' WHERE entry_id = ?",
                "UPDATE journal_entry SET origin = 'System' WHERE entry_id = ?",
                "UPDATE journal_entry SET origin = 'Human' WHERE entry_id = ?"):
        assert refusal(conn, sql, (entry,)) is None, sql
    assert post_error(conn, entry) is None
    assert conn.execute("SELECT is_posted, origin, description FROM journal_entry WHERE entry_id = ?",
                        (entry,)).fetchone()[:] == (1, "Human", "Office chairs")


# --- PDF bank statements (owner 2026-12-01 16:35) ----------------------------------------------------------------

def pdf(bank_id, begin=1000000, lines=-25075, end=974925, **values):
    """A PDF statement batch: $10,000.00 at the start, $250.75 out in the lines, $9,749.25 at the end."""
    row = {"file_name": "march.pdf", "file_format": "PDF", "file_sha256": "d" * 64,
           "statement_beginning_balance_cents": begin, "statement_lines_total_cents": lines,
           "statement_ending_balance_cents": end}
    row.update(values)
    return batch(bank_id, **row)


def test_a_pdf_statement_line_has_its_own_source(conn):
    bank_id, _ = bank(conn)
    pdf_batch = conn.execute(*pdf(bank_id)).lastrowid
    assert not rejects(conn, *line(bank_id, source="PDF", import_batch_id=pdf_batch))
    for value in ("Pdf", "PDF, read by the assistant", "Agent"):
        assert rejects(conn, *line(bank_id, source=value, import_batch_id=pdf_batch)), value


# --- a statement line's source matches its batch's format (owner 2026-12-01 21:40) -------------------------------

def batches(conn, bank_id):
    """A PDF batch and a CSV batch for the same account."""
    return conn.execute(*pdf(bank_id)).lastrowid, conn.execute(*batch(bank_id)).lastrowid


def test_a_pdf_line_goes_only_in_a_pdf_batch(conn):
    bank_id, _ = bank(conn)
    pdf_batch, csv_batch = batches(conn, bank_id)
    assert refusal(conn, *line(bank_id, source="PDF", import_batch_id=pdf_batch)) is None
    assert refusal(conn, *line(bank_id, source="PDF", import_batch_id=csv_batch, fingerprint="fp-2")) == "A PDF statement line goes only in a PDF statement import, and a PDF import holds only PDF lines"
    assert refusal(conn, *line(bank_id, source="PDF", import_batch_id=None, fingerprint="fp-3")) == "A PDF statement line goes only in a PDF statement import, and a PDF import holds only PDF lines"


@pytest.mark.parametrize("source", ["File", "Feed", "Manual"])
def test_a_pdf_batch_holds_only_pdf_lines(conn, source):
    bank_id, _ = bank(conn)
    pdf_batch, csv_batch = batches(conn, bank_id)
    assert refusal(conn, *line(bank_id, source=source, import_batch_id=csv_batch)) is None
    assert refusal(conn, *line(bank_id, source=source, import_batch_id=None, fingerprint="fp-2")) is None
    assert refusal(conn, *line(bank_id, source=source, import_batch_id=pdf_batch, fingerprint="fp-3")) == "A PDF statement line goes only in a PDF statement import, and a PDF import holds only PDF lines"


def test_a_line_cannot_be_moved_or_relabelled_across_the_pdf_boundary(conn):
    bank_id, _ = bank(conn)
    pdf_batch, csv_batch = batches(conn, bank_id)
    other_pdf = conn.execute(*pdf(bank_id, file_sha256="e" * 64)).lastrowid
    pdf_line = conn.execute(*line(bank_id, source="PDF", import_batch_id=pdf_batch)).lastrowid
    csv_line = conn.execute(*line(bank_id, source="File", import_batch_id=csv_batch, fingerprint="fp-2")).lastrowid
    for sql, params in (("UPDATE bank_statement_line SET import_batch_id = ? WHERE statement_line_id = ?", (csv_batch, pdf_line)),
                        ("UPDATE bank_statement_line SET import_batch_id = NULL WHERE statement_line_id = ?", (pdf_line,)),
                        ("UPDATE bank_statement_line SET source = 'File' WHERE statement_line_id = ?", (pdf_line,)),
                        ("UPDATE bank_statement_line SET import_batch_id = ? WHERE statement_line_id = ?", (pdf_batch, csv_line)),
                        ("UPDATE bank_statement_line SET source = 'PDF' WHERE statement_line_id = ?", (csv_line,))):
        assert refusal(conn, sql, params) == "A PDF statement line goes only in a PDF statement import, and a PDF import holds only PDF lines", sql
    assert refusal(conn, "UPDATE bank_statement_line SET import_batch_id = ? WHERE statement_line_id = ?",
                   (other_pdf, pdf_line)) is None  # PDF to PDF
    assert refusal(conn, "UPDATE bank_statement_line SET source = 'Manual', description = 'x' WHERE statement_line_id = ?",
                   (csv_line,)) is None
    assert refusal(conn, "UPDATE bank_statement_line SET source = 'PDF', import_batch_id = ? WHERE statement_line_id = ?",
                   (pdf_batch, csv_line)) is None  # both at once keeps the pair


def test_a_batch_with_lines_keeps_its_side_of_the_pdf_boundary(conn):
    bank_id, _ = bank(conn)
    pdf_batch, csv_batch = batches(conn, bank_id)
    conn.execute(*line(bank_id, source="PDF", import_batch_id=pdf_batch))
    conn.execute(*line(bank_id, source="File", import_batch_id=csv_batch, fingerprint="fp-2"))
    assert refusal(conn, "UPDATE import_batch SET file_format = 'CSV' WHERE batch_id = ?", (pdf_batch,)) == "A statement import with lines cannot change to or from PDF"
    assert refusal(conn, "UPDATE import_batch SET file_format = 'PDF', statement_beginning_balance_cents = 0, "
                         "statement_lines_total_cents = 0, statement_ending_balance_cents = 0 WHERE batch_id = ?",
                   (csv_batch,)) == "A statement import with lines cannot change to or from PDF"
    assert refusal(conn, "UPDATE import_batch SET file_format = 'OFX' WHERE batch_id = ?", (csv_batch,)) is None
    empty = conn.execute(*batch(bank_id, file_sha256="f" * 64)).lastrowid
    assert refusal(conn, "UPDATE import_batch SET file_format = 'PDF', statement_beginning_balance_cents = 0, "
                         "statement_lines_total_cents = 0, statement_ending_balance_cents = 0 WHERE batch_id = ?",
                   (empty,)) is None  # no lines yet


def test_a_pdf_statement_that_ties_out_is_accepted(conn):
    bank_id, _ = bank(conn)
    batch_id = conn.execute(*pdf(bank_id)).lastrowid
    assert conn.execute("SELECT file_format, statement_beginning_balance_cents + statement_lines_total_cents, "
                        "statement_ending_balance_cents FROM import_batch WHERE batch_id = ?",
                        (batch_id,)).fetchone()[:] == ("PDF", 974925, 974925)
    assert not rejects(conn, *pdf(bank_id, 0, 0, 0, file_sha256="e" * 64))  # an empty statement ties out too
    assert not rejects(conn, *pdf(bank_id, -50000, 20000, -30000, file_sha256="f" * 64))  # a card balance owed


@pytest.mark.parametrize("change", [
    {"end": 974924}, {"end": 974926}, {"lines": 25075}, {"begin": 1000001},  # a penny out, or the sign of the lines
    {"begin": None}, {"lines": None}, {"end": None},  # a missing figure is not a tie-out
    {"begin": 10000.5, "end": -15074.5}, {"lines": -25074.5, "end": 974925.5}, {"lines": "a lot"},  # money is integer cents (10000.0 would be stored as 10000)
])
def test_a_pdf_statement_that_does_not_tie_out_is_refused(conn, change):
    bank_id, _ = bank(conn)
    assert rejects(conn, *pdf(bank_id, **change)), change
    assert not rejects(conn, *pdf(bank_id))  # the same batch, tied out, is accepted


def test_a_tied_out_pdf_batch_cannot_be_untied(conn):
    bank_id, _ = bank(conn)
    batch_id = conn.execute(*pdf(bank_id)).lastrowid
    for sql in ("UPDATE import_batch SET statement_ending_balance_cents = 974900 WHERE batch_id = ?",
                "UPDATE import_batch SET statement_lines_total_cents = NULL WHERE batch_id = ?"):
        assert rejects(conn, sql, (batch_id,)), sql
    assert not rejects(conn, "UPDATE import_batch SET status = 'Voided' WHERE batch_id = ?", (batch_id,))


@pytest.mark.parametrize("column", ["statement_beginning_balance_cents", "statement_lines_total_cents",
                                    "statement_ending_balance_cents"])
def test_statement_balances_are_integer_cents_on_any_format(conn, column):
    bank_id, _ = bank(conn)
    assert rejects(conn, *batch(bank_id, **{column: 10000.5}))  # a CSV batch, so only the column's own CHECK applies
    assert not rejects(conn, *batch(bank_id, **{column: 10000}))


@pytest.mark.parametrize("batch_type", ["Bills", "Payroll run", "Card transactions", None])
def test_only_a_bank_statement_batch_can_be_a_pdf(conn, batch_type):
    bank_id, _ = bank(conn)
    assert rejects(conn, *pdf(bank_id, batch_type=batch_type)), batch_type
    assert not rejects(conn, *pdf(bank_id))  # the same batch as a Bank statement
    assert not rejects(conn, *insert_sql("import_batch", batch_type=batch_type, file_format="CSV"))  # other formats as before


# --- completion guard (owner 2026-12-01 21:45) -------------------------------------------------------------------

def stated(conn, bank_id, *amounts, total=-25050, file_format="PDF"):
    """A statement batch at Imported stating a lines total of `total`, holding lines of `amounts`."""
    sha = format(conn.execute("SELECT COUNT(*) FROM import_batch").fetchone()[0] + 100, "064x")  # a new file each time
    if file_format == "PDF":
        batch_id = conn.execute(*pdf(bank_id, 1000000, total, 1000000 + total, status="Imported", file_sha256=sha)).lastrowid
    else:
        batch_id = conn.execute(*batch(bank_id, status="Imported", statement_lines_total_cents=total, file_sha256=sha)).lastrowid
    for n, amount in enumerate(amounts):
        conn.execute(*line(bank_id, source="PDF" if file_format == "PDF" else "File", import_batch_id=batch_id,
                           amount_cents=amount, fingerprint=f"fp-{batch_id}-{n}"))
    return batch_id


def complete(conn, batch_id, status="Approved"):
    return refusal(conn, "UPDATE import_batch SET status = ? WHERE batch_id = ?", (status, batch_id))


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_a_batch_whose_lines_do_not_add_up_cannot_be_completed(conn, status):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -1)  # a -$250.50 stated total with one -$0.01 line
    assert complete(conn, batch_id, status) == "A statement import is complete only when its lines add up to its stated lines total"
    assert conn.execute("SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == "Imported"
    assert complete(conn, stated(conn, bank_id, total=-25050, file_format="CSV"), status) == "A statement import is complete only when its lines add up to its stated lines total"  # no lines at all
    assert complete(conn, stated(conn, bank_id, 25050), status) == "A statement import is complete only when its lines add up to its stated lines total"  # money in where the statement says out


def test_a_batch_whose_lines_add_up_completes(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25000, -50)
    for status in ("In review", "Approved", "Posted"):
        assert complete(conn, batch_id, status) is None, status
    assert complete(conn, stated(conn, bank_id, total=0), "Approved") is None  # an empty statement ties out with no lines
    assert complete(conn, stated(conn, bank_id, 2500, -2500, total=0), "Approved") is None  # in and out cancel
    assert complete(conn, stated(conn, bank_id, -30000, file_format="CSV", total=-30000), "Approved") is None


def test_a_batch_that_does_not_add_up_can_still_be_undone(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -1)
    assert complete(conn, batch_id, "Voided") is None  # Undo import


def test_a_batch_that_starts_past_imported_is_checked_too(conn):
    bank_id, _ = bank(conn)
    batch_id = conn.execute(*pdf(bank_id, 1000000, -25050, 974950)).lastrowid  # no status yet
    conn.execute(*line(bank_id, source="PDF", import_batch_id=batch_id, amount_cents=-1))
    assert complete(conn, batch_id, "In review") == "A statement import is complete only when its lines add up to its stated lines total"
    conn.execute("UPDATE bank_statement_line SET amount_cents = -25050 WHERE import_batch_id = ?", (batch_id,))
    assert complete(conn, batch_id, "In review") is None
    assert rejects(conn, "UPDATE bank_statement_line SET amount_cents = -1 WHERE import_batch_id = ?", (batch_id,))  # locked (22:45)
    assert complete(conn, batch_id, "Approved") is None


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_a_batch_cannot_start_complete_unless_it_states_no_lines(conn, status):
    bank_id, _ = bank(conn)
    assert refusal(conn, *pdf(bank_id, status=status)) == "A statement import is complete only when its lines add up to its stated lines total"  # -$250.75 stated, and no lines exist yet
    assert refusal(conn, *batch(bank_id, status=status, statement_lines_total_cents=-1)) == "A statement import is complete only when its lines add up to its stated lines total"
    assert refusal(conn, *pdf(bank_id, 1000000, 0, 1000000, status=status)) is None  # an empty statement
    assert refusal(conn, *batch(bank_id, status=status, file_sha256="b" * 64)) is None  # no stated total
    assert refusal(conn, *insert_sql("import_batch", batch_type="Bills", status=status,
                                     statement_lines_total_cents=-1)) is None  # not a bank statement


def test_a_batch_cannot_drop_its_type_to_skip_the_guard(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -1, total=-25050, file_format="CSV")
    assert rejects(conn, "UPDATE import_batch SET batch_type = 'Bills', status = 'Approved' WHERE batch_id = ?",
                   (batch_id,))  # the completion guard and, since 23:45, the type lock both refuse it
    tied = stated(conn, bank_id, -25050, total=-25050, file_format="CSV")  # lines add up: only the type lock refuses
    assert refusal(conn, "UPDATE import_batch SET batch_type = 'Bills', status = 'Approved' WHERE batch_id = ?",
                   (tied,)) == "A finished statement import keeps its type and bank account"


def test_the_completion_guard_leaves_other_batches_alone(conn):
    bank_id, _ = bank(conn)
    bills = conn.execute(*insert_sql("import_batch", batch_type="Bills", status="Imported", total_cents=500)).lastrowid
    assert complete(conn, bills, "Approved") is None
    stray = conn.execute(*insert_sql("import_batch", batch_type="Bills", status="Imported",
                                     statement_lines_total_cents=-25050)).lastrowid
    assert complete(conn, stray, "Approved") is None  # only a bank statement batch is checked
    no_total = conn.execute(*batch(bank_id, status="Imported")).lastrowid  # a CSV with no stated total
    conn.execute(*line(bank_id, import_batch_id=no_total, amount_cents=-1))
    assert complete(conn, no_total, "Approved") is None
    other_lines = stated(conn, bank_id, -25050)
    conn.execute(*line(bank_id, source="PDF", import_batch_id=stated(conn, bank_id, -25050), amount_cents=-1,
                       fingerprint="fp-x"))  # a stray line in another batch is not counted here
    assert complete(conn, other_lines, "Approved") is None


def test_other_statement_formats_need_no_tie_out(conn):
    bank_id, _ = bank(conn)
    assert not rejects(conn, *batch(bank_id))  # CSV with no balances
    assert not rejects(conn, *batch(bank_id, file_format="OFX", file_sha256="b" * 64,
                                    statement_beginning_balance_cents=100, statement_ending_balance_cents=0))


def test_every_area12_table_is_audited(conn):
    audited = {"bank_account": ALL, "bank_statement_line": ALL, "bank_statement_match": ALL,
               "bank_reconciliation": ALL, "bank_reconciliation_event": ("insert",), "bank_line_clearing": ALL,
               "bank_rule": ALL, "deposit": ALL, "deposit_line": ALL, "bank_transfer": ALL, "journal_entry": ALL,
               "import_batch": ALL, "company_settings": ("insert",)}
    missing = missing_audit(conn, audited)
    missing = [m for m in missing
               if not m.startswith(("audit_bank_account", "audit_company_settings_insert"))
               or any(c in m for c in ("kind", "rules_", "feed_provider", "statement_format", "is_active", "row_version",
                                       "reconciliation_discrepancies"))]
    # bank_account audits only the last four of the numbers, by design (C4); every other column must be named
    missing = [m for m in missing if not any(n in m for n in ("routing_number", "account_number", "bank_account_id"))]
    assert missing == []
    assert missing_audit(conn, {"import_batch": ALL}) == []  # unfiltered: bank_account_id is an ordinary column here


def test_voiding_a_statement_import_is_logged(conn):
    conn.execute("UPDATE audit_context SET user_id = 7, terminal_id = 'desk' WHERE id = 1")
    bank_id, _ = bank(conn)
    batch_id = conn.execute(*batch(bank_id, status="Imported")).lastrowid
    conn.execute("UPDATE import_batch SET status = 'Voided' WHERE batch_id = ?", (batch_id,))
    assert refusal(conn, "DELETE FROM import_batch WHERE batch_id = ?", (batch_id,)) == "An import past Imported cannot be deleted; undo it instead"  # Undo keeps the row
    rows = conn.execute("SELECT action, old_value, new_value, user_id, terminal_id FROM audit_log "
                        "WHERE table_name = 'import_batch' AND record_id = ? ORDER BY log_id", (batch_id,)).fetchall()
    seen = [(r[0], r[1] and json.loads(r[1])["status"], r[2] and json.loads(r[2])["status"], r[3], r[4]) for r in rows]
    assert seen == [("Insert", None, "Imported", 7, "desk"), ("Update", "Imported", "Voided", 7, "desk")]
    assert json.loads(rows[1][2])["file_sha256"] == "a" * 64
    empty = conn.execute(*batch(bank_id, status="Imported", file_sha256="b" * 64)).lastrowid
    conn.execute("DELETE FROM import_batch WHERE batch_id = ?", (empty,))  # an Imported batch with no lines
    assert [r[0] for r in conn.execute("SELECT action FROM audit_log WHERE table_name = 'import_batch' AND record_id = ? "
                                       "ORDER BY log_id", (empty,))] == ["Insert", "Delete"]


# --- a finished statement import is locked (owner 2026-12-01 22:45) ----------------------------------------------

def finished(conn, status, file_format="PDF"):
    """A statement import stating -$250.50, holding one -$250.50 line, moved to `status`; (bank, batch, line)."""
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050, file_format=file_format)
    assert complete(conn, batch_id, status) is None
    line_id = conn.execute("SELECT statement_line_id FROM bank_statement_line WHERE import_batch_id = ?",
                           (batch_id,)).fetchone()[0]
    return bank_id, batch_id, line_id


def edit_line(conn, line_id, column, value):
    return refusal(conn, f"UPDATE bank_statement_line SET {column} = ? WHERE statement_line_id = ?", (value, line_id))


LINE_EDITS = [("amount_cents", -2505),  # the $250.50 line changed to $25.05
              ("posted_date", "2026-03-04"), ("source", "Feed")]  # on a CSV import, so the PDF pairing does not refuse


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
@pytest.mark.parametrize("column, value", LINE_EDITS)
def test_a_line_of_a_finished_import_cannot_change(conn, status, column, value):
    _, _, line_id = finished(conn, status, file_format="CSV")
    assert edit_line(conn, line_id, column, value) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"
    assert conn.execute("SELECT amount_cents, posted_date, source FROM bank_statement_line WHERE statement_line_id = ?",
                        (line_id,)).fetchone()[:] == (-25050, "2026-03-03", "File")


@pytest.mark.parametrize("column, value", LINE_EDITS)
def test_the_same_change_on_an_imported_batch_is_allowed(conn, column, value):
    _, _, line_id = finished(conn, "Imported", file_format="CSV")
    assert edit_line(conn, line_id, column, value) is None


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_a_finished_import_gains_and_loses_no_lines(conn, status):
    bank_id, batch_id, line_id = finished(conn, status)
    assert refusal(conn, *line(bank_id, source="PDF", import_batch_id=batch_id, amount_cents=0, fingerprint="fp-new")) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"
    assert refusal(conn, "DELETE FROM bank_statement_line WHERE statement_line_id = ?", (line_id,)) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"
    assert conn.execute("SELECT COUNT(*) FROM bank_statement_line WHERE import_batch_id = ?", (batch_id,)).fetchone()[0] == 1


def test_an_imported_batch_gains_and_loses_lines(conn):
    bank_id, batch_id, line_id = finished(conn, "Imported")
    assert refusal(conn, *line(bank_id, source="PDF", import_batch_id=batch_id, amount_cents=0, fingerprint="fp-new")) is None
    assert refusal(conn, "DELETE FROM bank_statement_line WHERE statement_line_id = ?", (line_id,)) is None


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_no_line_moves_into_or_out_of_a_finished_import(conn, status):
    bank_id, batch_id, line_id = finished(conn, status)
    open_batch = stated(conn, bank_id, total=0)  # another PDF import, still Imported
    loose = conn.execute(*line(bank_id, source="PDF", import_batch_id=open_batch, fingerprint="fp-loose")).lastrowid
    assert edit_line(conn, line_id, "import_batch_id", open_batch) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"  # out
    assert edit_line(conn, loose, "import_batch_id", batch_id) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"  # in
    other_open = stated(conn, bank_id, total=0)
    assert edit_line(conn, loose, "import_batch_id", other_open) is None  # between two open imports


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_matching_and_coding_a_line_stay_allowed(conn, status):
    _, _, line_id = finished(conn, status)
    for sql in ("UPDATE bank_statement_line SET status = 'Excluded', excluded_by = 1, excluded_at = '2026-04-01', "
                "exclude_reason = 'Duplicate' WHERE statement_line_id = ?",
                "UPDATE bank_statement_line SET status = 'For review', excluded_by = NULL, excluded_at = NULL, "
                "exclude_reason = NULL WHERE statement_line_id = ?",
                "UPDATE bank_statement_line SET status = 'Posted', posted_by = 1, posted_at = '2026-04-01', "
                "description = 'Card fee', payee_text = 'Bank', check_number = '1042', row_version = row_version + 1 "
                "WHERE statement_line_id = ?",
                "UPDATE bank_statement_line SET amount_cents = -25050, posted_date = '2026-03-03', source = 'PDF' "
                "WHERE statement_line_id = ?"):  # the locked columns written back unchanged
        assert refusal(conn, sql, (line_id,)) is None, sql


FIGURES = ["statement_beginning_balance_cents", "statement_lines_total_cents", "statement_ending_balance_cents"]


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
@pytest.mark.parametrize("column", FIGURES)
def test_the_balance_figures_of_a_finished_import_are_locked(conn, status, column):
    _, batch_id, _ = finished(conn, status, file_format="CSV")  # no tie-out CHECK, so only the lock can refuse
    assert refusal(conn, f"UPDATE import_batch SET {column} = 777 WHERE batch_id = ?", (batch_id,)) == "The balance figures of a finished statement import cannot be edited"
    assert refusal(conn, f"UPDATE import_batch SET {column} = {column} WHERE batch_id = ?", (batch_id,)) is None


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_a_finished_pdf_cannot_be_re_tied(conn, status):
    _, batch_id, _ = finished(conn, status)  # beginning and ending moved together still tie out
    assert refusal(conn, "UPDATE import_batch SET statement_beginning_balance_cents = 0, "
                         "statement_ending_balance_cents = -25050 WHERE batch_id = ?", (batch_id,)) == "The balance figures of a finished statement import cannot be edited"


@pytest.mark.parametrize("column", FIGURES)
def test_an_imported_batchs_figures_can_be_edited(conn, column):
    _, batch_id, _ = finished(conn, "Imported", file_format="CSV")
    assert refusal(conn, f"UPDATE import_batch SET {column} = 777 WHERE batch_id = ?", (batch_id,)) is None


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_undo_import_works_on_a_finished_import(conn, status):
    _, batch_id, line_id = finished(conn, status)
    assert refusal(conn, "UPDATE import_batch SET status = 'Voided' WHERE batch_id = ?", (batch_id,)) is None
    assert refusal(conn, "DELETE FROM bank_statement_line WHERE import_batch_id = ?", (batch_id,)) is None  # then its lines
    assert conn.execute("SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == "Voided"
    assert conn.execute("SELECT COUNT(*) FROM bank_statement_line WHERE statement_line_id = ?", (line_id,)).fetchone()[0] == 0


# --- no move back to Imported (owner 2026-12-01 23:45) -------------------------------------------------------------

@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_a_finished_import_cannot_move_back(conn, status):
    _, batch_id, line_id = finished(conn, status)
    assert complete(conn, batch_id, "Imported") == "A finished statement import cannot move back to Imported; undo the import and import it again"
    assert complete(conn, batch_id, None) == "A statement import always has a status"  # no status would lift the lock too
    assert conn.execute("SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == status
    assert edit_line(conn, line_id, "amount_cents", -2505) == \
        "A finished statement import is locked: its lines cannot be added, removed, moved or changed"


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_undo_import_is_the_way_out_of_a_finished_import(conn, status):
    _, batch_id, _ = finished(conn, status)
    assert complete(conn, batch_id, "Voided") is None
    assert refusal(conn, "DELETE FROM bank_statement_line WHERE import_batch_id = ?", (batch_id,)) is None


@pytest.mark.parametrize("start, to", [("Imported", "In review"), ("Imported", "Approved"), ("Imported", "Posted"),
                                       ("In review", "Approved"), ("Approved", "Posted"), ("In review", "Posted"),
                                       ("Imported", "Imported"), ("In review", "In review"), ("Approved", "Approved"),
                                       ("Posted", "Posted"), (None, "Imported"), (None, "Approved"),
                                       (None, None)])
def test_other_status_moves_are_unchanged(conn, start, to):
    bank_id, _ = bank(conn)
    if start is None:  # an active batch inserted with no status yet
        batch_id = conn.execute(*pdf(bank_id, 1000000, -25050, 974950)).lastrowid
        conn.execute(*line(bank_id, source="PDF", import_batch_id=batch_id, amount_cents=-25050))
    else:
        batch_id = stated(conn, bank_id, -25050, total=-25050)
        conn.execute("UPDATE import_batch SET status = ? WHERE batch_id = ?", (start, batch_id))
    assert complete(conn, batch_id, to) is None



def test_other_batch_types_may_still_move_back(conn):
    bills = conn.execute(*insert_sql("import_batch", batch_type="Bills", status="Approved")).lastrowid
    assert complete(conn, bills, "Imported") is None


# --- figures fixed in the update that finishes an import (owner 2026-12-01 23:45) --------------------------------

@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
@pytest.mark.parametrize("column, value", [("statement_lines_total_cents", None),  # a CSV approved with its total cleared
                                           ("statement_lines_total_cents", -25051),
                                           ("statement_beginning_balance_cents", 5), ("statement_ending_balance_cents", 5)])
def test_figures_cannot_change_in_the_update_that_finishes_an_import(conn, status, column, value):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050, file_format="CSV")
    assert refusal(conn, f"UPDATE import_batch SET status = ?, {column} = ? WHERE batch_id = ?",
                   (status, value, batch_id)) == "The balance figures of a finished statement import cannot be edited"
    assert conn.execute("SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == "Imported"
    assert refusal(conn, f"UPDATE import_batch SET {column} = ? WHERE batch_id = ?", (value, batch_id)) is None  # alone
    assert refusal(conn, "UPDATE import_batch SET status = 'Voided', statement_lines_total_cents = 1 "
                         "WHERE batch_id = ?", (batch_id,)) is None  # Voided is not finished


def test_a_total_changed_to_tie_as_an_import_finishes_is_refused(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25051, file_format="CSV")  # off by a cent
    assert refusal(conn, "UPDATE import_batch SET status = 'Approved', statement_lines_total_cents = -25050 "
                         "WHERE batch_id = ?", (batch_id,)) == "The balance figures of a finished statement import cannot be edited"
    assert refusal(conn, "UPDATE import_batch SET statement_lines_total_cents = -25050 WHERE batch_id = ?",
                   (batch_id,)) is None  # corrected first, while Imported
    assert complete(conn, batch_id, "Approved") is None


def test_figures_written_back_unchanged_as_an_import_finishes_are_fine(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050)
    assert refusal(conn, "UPDATE import_batch SET status = 'Approved', statement_lines_total_cents = -25050, "
                         "statement_beginning_balance_cents = 1000000 WHERE batch_id = ?", (batch_id,)) is None


# --- CSV and OFX balances are not tied out (owner 2026-12-01 23:15) ----------------------------------------------

@pytest.mark.parametrize("file_format", ["CSV", "OFX"])
def test_a_csv_or_ofx_whose_balances_do_not_add_up_is_accepted_and_completes(conn, file_format):
    bank_id, _ = bank(conn)
    batch_id = conn.execute(*batch(bank_id, file_format=file_format, status="Imported",
                                   statement_beginning_balance_cents=1000000, statement_lines_total_cents=-25050,
                                   statement_ending_balance_cents=5)).lastrowid  # 1,000,000 - 25,050 is not 5
    conn.execute(*line(bank_id, import_batch_id=batch_id, amount_cents=-25050))
    assert complete(conn, batch_id, "Approved") is None  # the app warns; bank reconciliation finds it
    assert rejects(conn, *pdf(bank_id, 1000000, -25050, 5))  # a PDF keeps its strict tie-out


# --- verifier findings on 6afa008 (owner 2026-12-01 23:45) -------------------------------------------------------

@pytest.mark.parametrize("status", ["Imported", "In review", "Approved", "Posted", "Voided"])
def test_a_statement_imports_status_is_never_emptied(conn, status):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050)
    conn.execute("UPDATE import_batch SET status = ? WHERE batch_id = ?", (status, batch_id))
    assert rejects(conn, "UPDATE import_batch SET status = NULL WHERE batch_id = ?", (batch_id,))
    bills = conn.execute(*insert_sql("import_batch", batch_type="Bills", status=status)).lastrowid
    if status == "Voided":
        assert complete(conn, bills, None) == "A voided statement import stays voided; import the file again"  # a Voided import stays Voided whatever its type (01:10)
    else:
        assert complete(conn, bills, None) is None  # other batch types as before


def test_emptying_an_imported_statement_status_names_the_rule(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, total=0)
    assert complete(conn, batch_id, None) == "A statement import always has a status"


@pytest.mark.parametrize("to", ["Imported", "In review", "Approved", "Posted"])
def test_a_voided_import_stays_voided(conn, to):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050)
    assert complete(conn, batch_id, "Voided") is None
    assert complete(conn, batch_id, to) == "A voided statement import stays voided; import the file again"
    assert complete(conn, batch_id, "Voided") is None  # written back unchanged
    bills = conn.execute(*insert_sql("import_batch", batch_type="Bills", status="Voided")).lastrowid
    assert complete(conn, bills, to) == "A voided statement import stays voided; import the file again"  # whatever its type (01:10)


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_a_locked_lines_bank_account_cannot_change(conn, status):
    _, _, line_id = finished(conn, status)
    other, _ = bank(conn, "1050")
    assert edit_line(conn, line_id, "bank_account_id", other) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"


def test_an_imported_lines_bank_account_can_change(conn):
    _, _, line_id = finished(conn, "Imported")
    other, _ = bank(conn, "1050")
    assert edit_line(conn, line_id, "bank_account_id", other) is None


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
@pytest.mark.parametrize("change", ["batch_type = 'Card transactions'", "bank_account_id = ?"])
def test_a_finished_import_keeps_its_type_and_bank_account(conn, status, change):
    bank_id, batch_id, _ = finished(conn, status, file_format="CSV")  # a PDF batch must stay a Bank statement anyway
    other, _ = bank(conn, "1050")
    params = (other, batch_id) if "?" in change else (batch_id,)
    assert refusal(conn, f"UPDATE import_batch SET {change} WHERE batch_id = ?", params) == "A finished statement import keeps its type and bank account"
    imported = stated(conn, bank_id, total=0, file_format="CSV")  # the same change while Imported is allowed
    params = (other, imported) if "?" in change else (imported,)
    assert refusal(conn, f"UPDATE import_batch SET {change} WHERE batch_id = ?", params) is None


def test_type_and_account_cannot_change_in_the_update_that_finishes_an_import(conn):
    bank_id, _ = bank(conn)
    other, _ = bank(conn, "1050")
    batch_id = stated(conn, bank_id, total=0)
    assert refusal(conn, "UPDATE import_batch SET status = 'Approved', bank_account_id = ? WHERE batch_id = ?",
                   (other, batch_id)) == "A finished statement import keeps its type and bank account"


def line_audit(conn, line_id):
    return [r[0] for r in conn.execute("SELECT action FROM audit_log WHERE table_name = 'bank_statement_line' "
                                       "AND record_id = ? ORDER BY log_id", (line_id,))]


def line_row(conn, line_id):
    return conn.execute("SELECT import_batch_id, amount_cents, external_id FROM bank_statement_line "
                        "WHERE statement_line_id = ?", (line_id,)).fetchone()


@pytest.mark.parametrize("status", ["Imported", "Approved"])  # a locked line, and an open one: neither is replaced
def test_insert_or_replace_never_removes_a_line(conn, status):
    bank_id, batch_id, line_id = finished(conn, status)
    if status == "Imported":
        conn.execute("UPDATE bank_statement_line SET external_id = 'T-1' WHERE statement_line_id = ?", (line_id,))
    open_batch = stated(conn, bank_id, total=0)
    before = (line_row(conn, line_id)[:], line_audit(conn, line_id))
    by_id = line(bank_id, source="PDF", import_batch_id=open_batch, statement_line_id=line_id, fingerprint="fp-r")
    assert refusal(conn, by_id[0].replace("INSERT INTO", "INSERT OR REPLACE INTO"), by_id[1]) == "A statement line cannot replace another line; delete it first"
    if status == "Imported":
        by_key = line(bank_id, source="PDF", import_batch_id=open_batch, external_id="T-1", fingerprint="fp-k")
        assert refusal(conn, by_key[0].replace("INSERT INTO", "INSERT OR REPLACE INTO"), by_key[1]) == "A statement line cannot replace another line; delete it first"
    assert (line_row(conn, line_id)[:], line_audit(conn, line_id)) == before


def test_insert_or_replace_through_the_external_id_of_a_locked_line_is_refused(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, total=-25050)
    line_id = conn.execute(*line(bank_id, source="PDF", import_batch_id=batch_id, amount_cents=-25050,
                                 external_id="T-1")).lastrowid
    assert complete(conn, batch_id, "Posted") is None
    open_batch = stated(conn, bank_id, total=0)
    by_key = line(bank_id, source="PDF", import_batch_id=open_batch, external_id="T-1", fingerprint="fp-k")
    assert refusal(conn, by_key[0].replace("INSERT INTO", "INSERT OR REPLACE INTO"), by_key[1]) == "A statement line cannot replace another line; delete it first"
    assert line_row(conn, line_id)[:] == (batch_id, -25050, "T-1")
    assert line_audit(conn, line_id) == ["Insert"]


def test_update_or_replace_never_moves_a_line_onto_another(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, total=-25050)
    line_id = conn.execute(*line(bank_id, source="PDF", import_batch_id=batch_id, amount_cents=-25050,
                                 external_id="T-1")).lastrowid  # its key is set while Imported (locked once finished)
    assert complete(conn, batch_id, "Posted") is None
    open_batch = stated(conn, bank_id, total=0)
    mover = conn.execute(*line(bank_id, source="PDF", import_batch_id=open_batch, fingerprint="fp-m",
                               external_id="M-1")).lastrowid
    for sql, params in (("UPDATE OR REPLACE bank_statement_line SET statement_line_id = ? WHERE statement_line_id = ?",
                         (line_id, mover)),
                        ("UPDATE OR REPLACE bank_statement_line SET external_id = 'T-1' WHERE statement_line_id = ?",
                         (mover,))):
        assert refusal(conn, sql, params) == "A statement line cannot replace another line; delete it first", sql
    assert line_row(conn, line_id)[:] == (batch_id, -25050, "T-1")
    assert refusal(conn, "UPDATE bank_statement_line SET external_id = 'M-2', description = 'x' WHERE statement_line_id = ?",
                   (mover,)) is None  # a new key that collides with nothing is fine
    assert refusal(conn, "UPDATE bank_statement_line SET external_id = 'M-2' WHERE statement_line_id = ?",
                   (mover,)) is None  # and so is writing its own key back


def test_a_plain_insert_of_a_new_line_is_unaffected(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, total=0)
    assert refusal(conn, *line(bank_id, source="PDF", import_batch_id=batch_id, external_id="N-1")) is None
    other, _ = bank(conn, "1050")
    assert refusal(conn, *line(other, external_id="N-1", fingerprint="fp-o")) is None  # same key, other account


# --- forward only (owner 2026-12-02 00:45) -----------------------------------------------------------------------

@pytest.mark.parametrize("start, to", [("Posted", "Approved"), ("Posted", "In review"), ("Approved", "In review")])
def test_a_statement_import_moves_forward_only(conn, start, to):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050)
    assert complete(conn, batch_id, start) is None
    assert complete(conn, batch_id, to) == "A statement import moves forward only; undo the import and import it again"
    assert conn.execute("SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == start
    assert complete(conn, batch_id, "Voided") is None  # Undo import from any of them
    bills = conn.execute(*insert_sql("import_batch", batch_type="Bills", status=start)).lastrowid
    assert complete(conn, bills, to) is None  # other batch types as before


def test_the_whole_forward_path_works(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050)
    for status in ("In review", "Approved", "Posted"):
        assert complete(conn, batch_id, status) is None, status


# --- import_batch replace writes (owner 2026-12-02 00:45) --------------------------------------------------------

def batch_state(conn, batch_id):
    return (conn.execute("SELECT status, file_sha256, statement_lines_total_cents FROM import_batch WHERE batch_id = ?",
                         (batch_id,)).fetchone()[:],
            [r[0] for r in conn.execute("SELECT action FROM audit_log WHERE table_name = 'import_batch' "
                                        "AND record_id = ? ORDER BY log_id", (batch_id,))],
            conn.execute("SELECT COUNT(*) FROM bank_statement_line WHERE import_batch_id = ?", (batch_id,)).fetchone()[0])


def sha_of(conn, batch_id):
    return conn.execute("SELECT file_sha256 FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0]


def replace_sql(insert):
    return insert[0].replace("INSERT INTO", "INSERT OR REPLACE INTO"), insert[1]


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_insert_or_replace_cannot_bring_a_finished_import_back(conn, status):
    bank_id, batch_id, _ = finished(conn, status)
    before = batch_state(conn, batch_id)
    again = batch(bank_id, batch_id=batch_id, status="Imported", file_sha256="9" * 64)  # same id, as Imported
    assert refusal(conn, *replace_sql(again)) == "A statement import cannot replace another import; undo it instead"
    same_file = pdf(bank_id, status="Imported", file_sha256=sha_of(conn, batch_id))  # same account and file, so the duplicate-file index would replace it
    assert refusal(conn, *replace_sql(same_file)) == "A statement import cannot replace another import; undo it instead"
    assert batch_state(conn, batch_id) == before


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_update_or_replace_cannot_move_an_import_onto_a_finished_one(conn, status):
    bank_id, batch_id, _ = finished(conn, status)
    before = batch_state(conn, batch_id)
    mover = conn.execute(*batch(bank_id, status="Imported", file_sha256="9" * 64)).lastrowid
    for sql, params, message in (
            ("UPDATE OR REPLACE import_batch SET batch_id = ? WHERE batch_id = ?", (batch_id, mover), "The id of an import never changes"),
            ("UPDATE OR REPLACE import_batch SET file_sha256 = ? WHERE batch_id = ?", (sha_of(conn, batch_id), mover),
             "A statement import cannot replace another import; undo it instead")):
        assert refusal(conn, sql, params) == message, sql
    assert batch_state(conn, batch_id) == before


def test_no_import_is_replaced_by_its_id(conn):
    bank_id, _ = bank(conn)
    open_batch = stated(conn, bank_id, total=0)  # Imported: not locked, but a replace would still lose its audit row
    assert refusal(conn, *replace_sql(batch(bank_id, batch_id=open_batch, file_sha256="9" * 64))) == "A statement import cannot replace another import; undo it instead"
    bills = conn.execute(*insert_sql("import_batch", batch_type="Bills", status="Approved")).lastrowid
    assert refusal(conn, *replace_sql(insert_sql("import_batch", batch_id=bills, batch_type="Bills"))) == "A statement import cannot replace another import; undo it instead"
    other = conn.execute(*insert_sql("import_batch", batch_type="Bills")).lastrowid
    assert refusal(conn, "UPDATE OR REPLACE import_batch SET batch_id = ? WHERE batch_id = ?", (bills, other)) == "The id of an import never changes"


def test_ordinary_import_writes_are_unaffected(conn):
    done_bank, finished_id, _ = finished(conn, "Approved")
    sha = sha_of(conn, finished_id)
    batch_id = conn.execute(*batch(done_bank, status="Imported", file_sha256="6" * 64)).lastrowid
    assert refusal(conn, "UPDATE import_batch SET batch_id = batch_id, file_sha256 = file_sha256, status = 'Imported' "
                         "WHERE batch_id = ?", (batch_id,)) is None  # its own id and file written back
    assert refusal(conn, "UPDATE import_batch SET file_sha256 = ? WHERE batch_id = ?", ("8" * 64, batch_id)) is None
    assert refusal(conn, *batch(done_bank, file_sha256="7" * 64)) is None  # a new file, beside a finished import
    other_bank, _ = bank(conn, "1060")
    assert refusal(conn, *pdf(other_bank, status="Imported", file_sha256=sha)) is None  # the same file, another account
    assert refusal(conn, *pdf(done_bank, status="Voided", file_sha256=sha)) is None  # a Voided copy collides with nothing
    assert refusal(conn, "UPDATE import_batch SET status = 'Approved' WHERE batch_id = ?", (finished_id,)) is None
    conn.execute("UPDATE import_batch SET status = 'Voided' WHERE batch_id = ?", (finished_id,))
    assert refusal(conn, *pdf(done_bank, status="Imported", file_sha256=sha)) is None  # undone, then imported again


# --- more import_batch bypasses (planning readings 2026-12-02 01:10) ---------------------------------------------

def test_an_imported_batch_with_lines_keeps_its_type(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -1, total=-25050, file_format="CSV")  # does not add up
    assert refusal(conn, "UPDATE import_batch SET batch_type = 'Payroll run' WHERE batch_id = ?", (batch_id,)) == "An import keeps its type once it has lines or has moved past Imported"
    assert refusal(conn, "UPDATE import_batch SET batch_type = 'Payroll run', status = 'Approved' WHERE batch_id = ?",
                   (batch_id,)) is not None
    assert conn.execute("SELECT batch_type, status FROM import_batch WHERE batch_id = ?",
                        (batch_id,)).fetchone()[:] == ("Bank statement", "Imported")


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted", "Voided"])
@pytest.mark.parametrize("batch_type", ["Bank statement", "Bills"])
def test_an_import_past_imported_keeps_its_type(conn, status, batch_type):
    bank_id, _ = bank(conn)
    if batch_type == "Bank statement":
        batch_id = stated(conn, bank_id, total=0, file_format="CSV")  # no lines
        conn.execute("UPDATE import_batch SET status = ? WHERE batch_id = ?", (status, batch_id))
    else:
        batch_id = conn.execute(*insert_sql("import_batch", batch_type="Bills", status=status)).lastrowid
    message = refusal(conn, "UPDATE import_batch SET batch_type = 'Payroll run' WHERE batch_id = ?", (batch_id,))
    if batch_type == "Bank statement" and status != "Voided":
        assert message is not None  # the finished-import lock (d34d311) refuses it too, so either message may come first
    else:
        assert message == "An import keeps its type once it has lines or has moved past Imported"


def test_a_voided_import_cannot_switch_type_and_come_back(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050)
    assert complete(conn, batch_id, "Voided") is None
    assert rejects(conn, "UPDATE import_batch SET batch_type = 'Bills', status = 'Approved' WHERE batch_id = ?", (batch_id,))
    assert refusal(conn, "UPDATE import_batch SET batch_type = 'Bills' WHERE batch_id = ?", (batch_id,)) == "An import keeps its type once it has lines or has moved past Imported"
    assert conn.execute("SELECT batch_type, status FROM import_batch WHERE batch_id = ?",
                        (batch_id,)).fetchone()[:] == ("Bank statement", "Voided")


@pytest.mark.parametrize("start, to", [("Imported", "Approved"), (None, "In review"),  # moving past Imported
                                       ("Posted", "Imported"), ("Approved", None)])  # or leaving a status past it
def test_a_type_change_riding_on_a_status_move_is_refused(conn, start, to):
    batch_id = conn.execute(*insert_sql("import_batch", batch_type="Bills", status=start)).lastrowid  # no lines
    assert refusal(conn, "UPDATE import_batch SET batch_type = 'Payroll run', status = ? WHERE batch_id = ?",
                   (to, batch_id)) == "An import keeps its type once it has lines or has moved past Imported"
    assert conn.execute("SELECT batch_type FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == "Bills"


@pytest.mark.parametrize("status", ["Imported", None])
def test_an_imported_batch_with_no_lines_may_change_type(conn, status):
    batch_id = conn.execute(*insert_sql("import_batch", batch_type="Bills", status=status)).lastrowid
    assert refusal(conn, "UPDATE import_batch SET batch_type = 'Payroll run' WHERE batch_id = ?", (batch_id,)) is None
    assert refusal(conn, "UPDATE import_batch SET batch_type = batch_type, status = 'Approved' WHERE batch_id = ?",
                   (batch_id,)) is None  # its own type written back as it moves on


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted", "Voided"])
@pytest.mark.parametrize("batch_type", ["Bank statement", "Bills"])
def test_an_import_past_imported_cannot_be_deleted(conn, status, batch_type):
    bank_id, _ = bank(conn)
    if batch_type == "Bank statement":
        batch_id = stated(conn, bank_id, total=0)
        conn.execute("UPDATE import_batch SET status = ? WHERE batch_id = ?", (status, batch_id))
    else:
        batch_id = conn.execute(*insert_sql("import_batch", batch_type="Bills", status=status)).lastrowid
    assert refusal(conn, "DELETE FROM import_batch WHERE batch_id = ?", (batch_id,)) == "An import past Imported cannot be deleted; undo it instead"
    assert conn.execute("SELECT COUNT(*) FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == 1


@pytest.mark.parametrize("status", ["Imported", None])
def test_an_imported_batch_with_no_lines_can_be_deleted(conn, status):
    bank_id, _ = bank(conn)
    batch_id = conn.execute(*batch(bank_id, status=status)).lastrowid
    assert refusal(conn, "DELETE FROM import_batch WHERE batch_id = ?", (batch_id,)) is None


def test_an_imported_batch_with_lines_is_still_kept_by_its_lines(conn):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, -25050, total=-25050)
    assert rejects(conn, "DELETE FROM import_batch WHERE batch_id = ?", (batch_id,))  # the lines' foreign key


@pytest.mark.parametrize("status", ["Imported", "Approved", "Voided", None])
def test_an_imports_id_never_changes(conn, status):
    batch_id = conn.execute(*insert_sql("import_batch", batch_type="Bills", status=status)).lastrowid
    assert refusal(conn, "UPDATE import_batch SET batch_id = 999 WHERE batch_id = ?", (batch_id,)) == "The id of an import never changes"
    assert refusal(conn, "UPDATE import_batch SET batch_id = batch_id WHERE batch_id = ?", (batch_id,)) is None


def test_a_replace_by_file_onto_a_finished_import_stays_refused(conn):
    """Planning reading 01:10 item 1, already closed by 4f78312: a replace through account and file hash."""
    bank_id, batch_id, _ = finished(conn, "Posted", file_format="CSV")
    again = batch(bank_id, status="Imported", file_sha256=sha_of(conn, batch_id))
    assert refusal(conn, *replace_sql(again)) == "A statement import cannot replace another import; undo it instead"
    assert conn.execute("SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()[0] == "Posted"


# --- a finished line's identity (Area 12 carry-over, planning reading 2026-12-02 02:40) ------------------------------

@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
@pytest.mark.parametrize("column, value", [("external_id", "T-NEW"), ("fingerprint", "fp-new")])
def test_a_finished_lines_identity_is_locked(conn, status, column, value):
    _, _, line_id = finished(conn, status)
    assert edit_line(conn, line_id, column, value) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"
    assert edit_line(conn, line_id, "external_id", None) is None  # unchanged (it has none), so allowed


@pytest.mark.parametrize("column, value", [("external_id", "T-NEW"), ("fingerprint", "fp-new")])
def test_an_imported_lines_identity_can_change(conn, column, value):
    _, _, line_id = finished(conn, "Imported")
    assert edit_line(conn, line_id, column, value) is None


@pytest.mark.parametrize("status", ["In review", "Approved", "Posted"])
def test_a_finished_line_with_an_external_id_keeps_it(conn, status):
    bank_id, _ = bank(conn)
    batch_id = stated(conn, bank_id, total=-25050)
    line_id = conn.execute(*line(bank_id, source="PDF", import_batch_id=batch_id, amount_cents=-25050,
                                 external_id="T-1")).lastrowid
    assert complete(conn, batch_id, status) is None
    assert edit_line(conn, line_id, "external_id", None) == "A finished statement import is locked: its lines cannot be added, removed, moved or changed"  # cleared
    assert edit_line(conn, line_id, "external_id", "T-1") is None  # written back unchanged
