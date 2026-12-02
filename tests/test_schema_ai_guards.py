"""Schema slice "AI and vendor enablers", part 2: the 'Agent' post guards (owner 2026-12-01 20:40, 2026-12-02 00:55).

An entry with origin 'Agent' posts by itself only when the assistant auto-post control is on and the entry is within
the per-entry limit; the open, unlocked period rule is Area 13's, for every entry; "never when the approval matrix
would require approval" stays in the service. The origin is fixed from creation. The assistant never pays or approves,
and a bank or card line never posts with origin 'Agent'.
"""
import sqlite3

import pytest

import modules.database as database
from modules.services import tx
from tests.ledger_helpers import (ensure_period, ensure_test_chain_key, make_account, make_contact, post,
                                  set_period_closed)
from tests.test_schema_area12 import bank, line, stated
from tests.test_schema_replan import insert, insert_sql

AT = "2026-04-01T09:00:00+00:00"
OFF = "Cannot post by assistant: the assistant auto-post control is off"
OVER = "Cannot post by assistant: the entry is over the auto-post limit"
FROZEN = "An entry made by the assistant keeps its origin, and no entry becomes the assistant's later"
PAYS = "The assistant never pays or records a pay run"
APPROVES = "The assistant never approves"
BANK = "A bank or card line never posts as the assistant's"
CLEAR = ("UPDATE audit_context SET user_id = NULL, terminal_id = NULL, software_version_tag = NULL, "
         "origin = NULL, agent_run_id = NULL WHERE id = 1")   # tx.py's clear before COMMIT


NOT_AUTHORIZED = "not authorized"   # the assistant connection's authorizer refused the statement (v177)


class Writer:
    """The test's connection. A person's connection by default; after as_agent, an assistant connection from
    tx.open_assistant_connection, the only way an assistant write gets one (owner 2026-12-02 14:16, decisions v177).
    as_human ends the assistant's transaction the way tx.py does (finish_assistant_connection) and returns to the
    person's connection."""

    def __init__(self, path):
        self.path = path
        self.person = database.get_connection(path)
        self.assistant = None

    def __getattr__(self, name):
        return getattr(self.assistant if self.assistant is not None else self.person, name)

    def to_assistant(self, user_id=3, agent_run_id=1):
        if self.assistant is None:
            self.person.commit()   # the assistant's connection waits for no one
            self.assistant = tx.open_assistant_connection(self.path, user_id=user_id, agent_run_id=agent_run_id,
                                                          now=AT)

    def to_person(self, commit=True):
        if self.assistant is not None:
            assistant, self.assistant = self.assistant, None
            tx.finish_assistant_connection(assistant, commit=commit)

    def close(self):
        self.to_person(commit=False)
        self.person.close()


@pytest.fixture
def conn(fresh_company):
    connection = Writer(fresh_company)
    yield connection
    connection.close()


def refusal(conn, sql, params=()):
    """The refusal's message, or None when the statement ran. A trigger's refusal is an IntegrityError; the assistant
    connection's authorizer raises a DatabaseError ('not authorized')."""
    try:
        conn.execute(sql, params)
    except sqlite3.DatabaseError as error:
        return str(error)
    return None


def control(conn, on=1, limit=50000):
    conn.execute("UPDATE ai_setting SET assistant_auto_post = ?, assistant_auto_post_limit_cents = ? WHERE id = 1",
                 (on, limit))


def entry(conn, amount=24000, origin="Agent", debit=None, credit=None, source=None, date="2026-03-15"):
    """A draft of `origin`: a $240.00 vendor bill by default (Dr expense, Cr accounts payable)."""
    period = ensure_period(conn, date)
    n = conn.execute("SELECT COUNT(*) FROM account").fetchone()[0]
    debit = debit or make_account(conn, f"6100-{n}")
    credit = credit or make_account(conn, f"2000-{n}")
    entry_id = conn.execute("INSERT INTO journal_entry (entry_date, period_id, created_by, origin, lock_area_code, source) "
                            "VALUES (?, ?, 1, ?, 'bills_vendor_credits', ?) RETURNING entry_id",
                            (date, period, origin, source)).fetchone()[0]
    conn.execute("INSERT INTO journal_line (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, ?, 0)",
                 (entry_id, debit, amount))
    conn.execute("INSERT INTO journal_line (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, 0, ?)",
                 (entry_id, credit, amount))
    return entry_id


def post_error(conn, entry_id):
    """A person posts it (the writer in audit_context is not the assistant)."""
    try:
        post(conn, entry_id)
    except Exception as error:
        return str(error)
    return None


def auto_post_error(conn, entry_id):
    """The assistant posts it by itself: the writer in audit_context is 'Agent', as tx.py sets it."""
    as_agent(conn)
    try:
        return post_error(conn, entry_id)
    finally:
        as_nobody(conn)


def is_posted(conn, entry_id):
    return conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (entry_id,)).fetchone()[0]


# --- the control and the limit --------------------------------------------------------------------------------------

def test_an_assistant_entry_does_not_post_while_the_control_is_off(conn):
    entry_id = entry(conn)
    assert OFF in auto_post_error(conn, entry_id)
    assert is_posted(conn, entry_id) == 0


def test_a_240_dollar_bill_posts_with_the_control_on(conn):
    control(conn)
    entry_id = entry(conn)  # owner 20:40 example: a $240.00 vendor bill whose checks all pass posts by itself
    assert auto_post_error(conn, entry_id) is None
    assert is_posted(conn, entry_id) == 1


def test_a_610_dollar_bill_waits_for_a_person(conn):
    control(conn)
    assert OVER in auto_post_error(conn, entry(conn, amount=61000))  # over the $500.00 limit (owner 20:40 example)


@pytest.mark.parametrize("amount, refused", [(50000, False), (50001, True)])
def test_the_limit_is_inclusive_and_per_entry(conn, amount, refused):
    control(conn)
    error = auto_post_error(conn, entry(conn, amount=amount))
    assert (error is not None and OVER in error) if refused else error is None


def test_the_limit_counts_the_whole_entry_not_one_line(conn):
    control(conn)
    period = ensure_period(conn, "2026-03-15")
    expense, payable = make_account(conn, "6100"), make_account(conn, "2000")
    entry_id = conn.execute("INSERT INTO journal_entry (entry_date, period_id, created_by, origin, lock_area_code) "
                            "VALUES ('2026-03-15', ?, 1, 'Agent', 'bills_vendor_credits') RETURNING entry_id",
                            (period,)).fetchone()[0]
    for amount in (30000, 30000):  # two $300.00 lines: $600.00 in all
        conn.execute("INSERT INTO journal_line (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, ?, 0)",
                     (entry_id, expense, amount))
    conn.execute("INSERT INTO journal_line (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, 0, 60000)",
                 (entry_id, payable))
    assert OVER in auto_post_error(conn, entry_id)


def test_a_company_limit_applies(conn):
    control(conn, limit=10000)
    assert OVER in auto_post_error(conn, entry(conn, amount=24000))


def test_a_person_posts_an_assistant_entry_after_their_ok(conn):
    """O5: the person's OK on the preview is the approval; their post is not an auto-post, so the control (off) and the
    limit don't apply. The approval matrix stays the service's."""
    entry_id = entry(conn, amount=61000)
    assert post_error(conn, entry_id) is None
    assert is_posted(conn, entry_id) == 1


@pytest.mark.parametrize("origin", ["Human", "System", "Import"])
def test_other_origins_are_left_alone(conn, origin):
    assert post_error(conn, entry(conn, amount=99999999, origin=origin)) is None  # control off, no limit


def test_an_assistant_entry_never_posts_into_a_closed_period(conn):
    control(conn)
    entry_id = entry(conn)  # would post with the control on and within the limit
    period = conn.execute("SELECT period_id FROM journal_entry WHERE entry_id = ?", (entry_id,)).fetchone()[0]
    set_period_closed(conn, period, True)
    assert auto_post_error(conn, entry_id) is not None  # Area 13's period rule holds for 'Agent' entries too
    assert is_posted(conn, entry_id) == 0


# --- origin fixed from creation -------------------------------------------------------------------------------------

@pytest.mark.parametrize("to", ["Human", "System", "Import", "Rule"])
def test_an_assistant_entry_keeps_its_origin(conn, to):
    entry_id = entry(conn)
    assert refusal(conn, "UPDATE journal_entry SET origin = ? WHERE entry_id = ?", (to, entry_id)) == FROZEN


@pytest.mark.parametrize("start", ["Human", "System", "Import"])
def test_no_entry_becomes_the_assistants_later(conn, start):
    entry_id = entry(conn, origin=start)
    assert refusal(conn, "UPDATE journal_entry SET origin = 'Agent' WHERE entry_id = ?", (entry_id,)) == FROZEN
    assert refusal(conn, "UPDATE journal_entry SET origin = 'System' WHERE entry_id = ?", (entry_id,)) is None


def test_posting_cannot_relabel_an_assistant_entry_to_skip_the_guards(conn):
    entry_id = entry(conn, amount=61000)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE journal_entry SET origin = 'Human', is_posted = 1 WHERE entry_id = ?", (entry_id,))
    assert is_posted(conn, entry_id) == 0


# --- never pays, never approves -------------------------------------------------------------------------------------

def as_agent(conn):
    """The assistant's writer: an assistant connection from tx.open_assistant_connection, stamped 'Agent' (user 3,
    run 1) and locked. A company has its chain key from setup (companies.py); the test company gets its key here,
    before the assistant writes, since the assistant never adds one."""
    if conn.assistant is None:
        ensure_test_chain_key(conn)
        conn.execute(CLEAR)   # the person's own stamp, cleared as tx.py does before COMMIT
    conn.to_assistant()


def as_nobody(conn):
    """No writer stamped: the assistant's transaction is finished (committed) and the person's stamp cleared."""
    conn.to_person()
    conn.execute(CLEAR)


def as_human(conn):
    """A person's writer: the assistant's transaction ends as tx.py ends it, and the person's connection is stamped."""
    as_nobody(conn)
    conn.execute("UPDATE audit_context SET user_id = 1, origin = 'Human' WHERE id = 1")


def stamp_agent_by_hand(conn):
    """The SQL layer underneath (2eb545f): a person's connection stamped 'Agent' directly, to test the triggers that
    still guard the stamp row if the connection lock were ever bypassed."""
    conn.to_person()
    ensure_test_chain_key(conn)
    conn.execute(CLEAR)
    conn.execute("UPDATE audit_context SET user_id = 3, origin = 'Agent', agent_run_id = 1 WHERE id = 1")


def payment_sql(conn):
    contact = make_contact(conn, "Acme Supply")
    return insert_sql("payment", direction="Made", contact_id=contact, payment_date="2026-03-20", amount_cents=24000)


def test_the_assistant_never_records_a_payment(conn):
    sql = payment_sql(conn)
    as_agent(conn)
    assert refusal(conn, *sql) == PAYS
    as_human(conn)
    assert refusal(conn, *sql) is None


def test_the_assistant_never_starts_a_pay_run(conn):
    bank_id, _ = bank(conn)
    sql = insert_sql("pay_run", run_number="PR-1", bank_account_id=bank_id)
    as_agent(conn)
    assert refusal(conn, *sql) == PAYS
    as_human(conn)
    assert refusal(conn, *sql) is None


def test_the_assistant_never_changes_a_payment_or_pay_run(conn):
    payment = conn.execute(*payment_sql(conn)).lastrowid
    bank_id, _ = bank(conn)
    run_id = conn.execute(*insert_sql("pay_run", run_number="PR-1", bank_account_id=bank_id)).lastrowid
    as_agent(conn)
    assert refusal(conn, "UPDATE payment SET amount_cents = 1 WHERE payment_id = ?", (payment,)) == PAYS
    assert refusal(conn, "UPDATE pay_run SET status = 'Approved' WHERE pay_run_id = ?", (run_id,)) == PAYS


def test_an_assistant_entry_is_never_a_payment(conn):
    assert refusal(conn, "UPDATE journal_entry SET source = 'Payment' WHERE entry_id = ?", (entry(conn),)) == PAYS
    with pytest.raises(sqlite3.IntegrityError, match=PAYS):
        entry(conn, source="Payment")
    assert entry(conn, origin="System", source="Payment")  # the payment service's own entry is fine


def approval_sql(conn):
    request = insert(conn, "approval_request", document_type="Bill", record_type="invoice", record_id=1,
                     amount_cents=24000, created_by=1, chain_json="[]", status="Pending", submitted_by=1,
                     submitted_at=AT)
    return insert_sql("approval_action", request_id=request, step_no=1, role_code="Admin", user_id=3,
                      decision="Approve", acted_at=AT)


def test_the_assistant_never_approves(conn):
    sql = approval_sql(conn)
    as_agent(conn)
    assert refusal(conn, *sql) == APPROVES
    as_human(conn)
    assert refusal(conn, *sql) is None


# --- a bank or card line never posts as the assistant's (owner 12/01 23:50) ------------------------------------------

def test_an_assistant_entry_never_posts_to_a_bank_or_card_account(conn):
    control(conn)
    _, card = bank(conn)
    entry_id = entry(conn, amount=3812, credit=card)  # SHELL OIL 5521, $38.12, coded Fuel by a guess
    assert BANK in auto_post_error(conn, entry_id)
    assert is_posted(conn, entry_id) == 0


def test_a_person_may_post_a_reviewed_assistant_entry_to_a_bank_or_card_account(conn):
    """Owner 12/02 07:15: only an automatic 'Agent' post is refused."""
    _, card = bank(conn)
    entry_id = entry(conn, amount=3812, credit=card)
    assert post_error(conn, entry_id) is None
    assert is_posted(conn, entry_id) == 1


def test_a_person_or_a_rule_may_still_post_the_same_line(conn):
    _, card = bank(conn)
    assert post_error(conn, entry(conn, amount=3812, credit=card, origin="Human")) is None


def matched(conn, origin):
    bank_id, card = bank(conn)
    entry_id = entry(conn, amount=3812, credit=card, origin=origin)
    batch_id = stated(conn, bank_id, total=0, file_format="CSV")
    statement_line = conn.execute(*line(bank_id, import_batch_id=batch_id, amount_cents=-3812)).lastrowid
    card_line = conn.execute("SELECT line_id FROM journal_line WHERE entry_id = ? AND account_id = ?",
                             (entry_id, card)).fetchone()[0]
    return entry_id, insert_sql("bank_statement_match", statement_line_id=statement_line, journal_line_id=card_line,
                                record_type="Journal entry", record_id=entry_id, match_kind="Categorize",
                                amount_cents=-3812, matched_by=1, matched_at=AT)


def test_a_person_may_match_a_bank_line_to_a_reviewed_assistant_entry(conn):
    _, sql = matched(conn, "Agent")  # owner 12/02 07:15: only the assistant's own match is refused
    assert refusal(conn, *sql) is None


def test_the_assistant_never_matches_a_bank_line(conn):
    _, sql = matched(conn, "Human")
    as_agent(conn)
    assert refusal(conn, *sql) == BANK
    as_human(conn)
    assert refusal(conn, *sql) is None
