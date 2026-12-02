"""The assistant's second wall (owner 2026-12-02 12:35, decisions v174): database guards on the tables the Agent writer
could still reach after ae25bcb.

1. audit_context: while the origin is 'Agent', nobody changes who is writing (origin, user, agent run). The one way out
   is tx.py's clear before COMMIT, which empties every stamp column at once; the stamp row is never replaced.
2. The Agent writer never inserts, updates or deletes company_settings, approval_policy, fiscal_period,
   period_status_history, bank_account or ledger_chain_key (replace forms included).
3. The Agent writer writes journal lines only on its own draft entries, never on a person's entry or a posted one.
People keep their normal paths on each. Project scope and approval limits stay in the service layer (no change).
"""
import hashlib
import sqlite3
from types import SimpleNamespace

import pytest

from modules.services.tx import AuditStamp
from tests.ledger_helpers import ensure_period, ensure_test_chain_key, make_account, post
from tests.test_schema_ai_guards import (AT, CLEAR, NOT_AUTHORIZED, as_agent, as_human, conn, entry,  # noqa: F401
                                        refusal, stamp_agent_by_hand)
from tests.test_schema_area12 import bank
from tests.test_schema_replan import insert

WHO = "The assistant never changes who is writing"
ONE_ROW = "audit_context has one row; it is never replaced"
CONTROLS = "The assistant never changes company settings, periods, bank accounts or chain keys"
OWN = "The assistant makes and posts only its own entries"
LINE_REPLACE = "A journal line cannot replace another line"


def stamp(conn):
    return conn.execute("SELECT origin, user_id, agent_run_id FROM audit_context WHERE id = 1").fetchone()[:]


# --- 1. audit_context ------------------------------------------------------------------------------------------------
# Two layers since v177 (owner 14:16): the assistant's own connection refuses any write to the stamp row ('not
# authorized', tests/test_assistant_connection.py), and underneath it these triggers still refuse the change on any
# connection stamped 'Agent' (tested on a person's connection stamped by hand).

LAYERS = [pytest.param(as_agent, NOT_AUTHORIZED, id="assistant connection"),
          pytest.param(stamp_agent_by_hand, None, id="sql layer")]


@pytest.mark.parametrize("writer, connection_refusal", LAYERS)
@pytest.mark.parametrize("change", [
    "origin = 'Human'", "origin = 'System'", "origin = 'Import'",
    "origin = 'Human', agent_run_id = NULL",
    "origin = NULL, agent_run_id = NULL",               # origin cleared but the user kept
    "user_id = 1", "user_id = NULL", "agent_run_id = 2",
    "user_id = NULL, origin = NULL, agent_run_id = NULL, terminal_id = 'x'",   # not a full clear
])
def test_while_the_assistant_writes_nobody_changes_who_is_writing(conn, change, writer, connection_refusal):
    writer(conn)
    assert refusal(conn, f"UPDATE audit_context SET {change} WHERE id = 1") == (connection_refusal or WHO)
    assert stamp(conn) == ("Agent", 3, 1)


@pytest.mark.parametrize("writer, connection_refusal", LAYERS)
def test_the_replace_form_of_an_update_is_refused_too(conn, writer, connection_refusal):
    writer(conn)
    assert refusal(conn, "UPDATE OR REPLACE audit_context SET origin = 'Human' WHERE id = 1") == (connection_refusal
                                                                                                    or WHO)
    assert stamp(conn) == ("Agent", 3, 1)


@pytest.mark.parametrize("writer, connection_refusal", LAYERS + [
    pytest.param(as_human, None, id="person"), pytest.param(lambda conn: None, None, id="nobody")])
def test_the_stamp_row_is_never_replaced(conn, writer, connection_refusal):
    writer(conn)
    before = stamp(conn)
    assert refusal(conn, "INSERT OR REPLACE INTO audit_context (id, user_id, origin) VALUES (1, 1, 'Human')") == (
        connection_refusal or ONE_ROW)
    assert refusal(conn, "INSERT INTO audit_context (id) VALUES (1)") == (connection_refusal or ONE_ROW)
    assert stamp(conn) == before


@pytest.mark.parametrize("writer, connection_refusal", LAYERS)
def test_the_stamp_row_is_never_deleted(conn, writer, connection_refusal):
    writer(conn)
    assert refusal(conn, "DELETE FROM audit_context") == (connection_refusal or "audit_context row cannot be deleted")
    assert stamp(conn) == ("Agent", 3, 1)


def test_tx_clears_the_assistants_stamp_and_a_person_is_stamped_next(conn):
    """The service's own path: AuditStamp.end empties the stamp in one statement; the next transaction stamps a
    person."""
    ensure_test_chain_key(conn)
    agent = SimpleNamespace(user_id=3, now=AT, origin="Agent", agent_run_id=9)
    person = SimpleNamespace(user_id=1, now=AT, origin="Human", agent_run_id=None)
    AuditStamp(agent, company=True).begin(conn)
    assert stamp(conn) == ("Agent", 3, 9)
    AuditStamp(agent, company=True).end(conn)
    assert stamp(conn) == (None, None, None)
    AuditStamp(person, company=True).begin(conn)
    assert stamp(conn) == ("Human", 1, None)


def test_a_persons_stamp_is_not_locked(conn):
    as_human(conn)
    assert refusal(conn, "UPDATE audit_context SET user_id = 2 WHERE id = 1") is None
    assert refusal(conn, "UPDATE audit_context SET origin = 'Import' WHERE id = 1") is None


# --- 2. company controls -----------------------------------------------------------------------------------------------

def fingerprint(n):
    return hashlib.sha256(f"other chain key {n}".encode()).hexdigest()


def control_rows(conn):
    """For each table: an insert, an update and a delete a person could make, on rows a person set up."""
    period_id = ensure_period(conn, "2026-03-15")
    conn.execute("INSERT OR IGNORE INTO company_settings (id, company_name, fiscal_year_start) "
                 "VALUES (1, 'Test Co', '01-01')")   # set at company setup
    policy_id = insert(conn, "approval_policy", name="Bills", document_type="Bill")
    history_id = insert(conn, "period_status_history", period_id=period_id, action="Close", via="Period close",
                        user_id=1, acted_at=AT)
    bank_id, _ = bank(conn)
    key_id = ensure_test_chain_key(conn)
    spare = make_account(conn, "1020")
    return {
        "company_settings": {
            "insert": ("INSERT INTO company_settings (company_name, fiscal_year_start) VALUES ('Other', '01-01')", ()),
            "update": ("UPDATE company_settings SET company_name = 'Renamed' WHERE id = 1", ()),
            "delete": ("DELETE FROM company_settings WHERE id = 1", ()),
            "replace": ("INSERT OR REPLACE INTO company_settings (id, company_name, fiscal_year_start) "
                        "VALUES (1, 'Other', '01-01')", ()),
        },
        "approval_policy": {
            "insert": ("INSERT INTO approval_policy (name, document_type) VALUES ('Payments', 'Payment')", ()),
            "update": ("UPDATE approval_policy SET is_active = 0 WHERE policy_id = ?", (policy_id,)),
            "delete": ("DELETE FROM approval_policy WHERE policy_id = ?", (policy_id,)),
            "replace": ("INSERT OR REPLACE INTO approval_policy (policy_id, name, document_type) "
                        "VALUES (?, 'Nothing', 'Bill')", (policy_id,)),
        },
        "fiscal_period": {
            "insert": ("INSERT INTO fiscal_period (name, start_date, end_date) "
                       "VALUES ('2026-04', '2026-04-01', '2026-04-30')", ()),
            "update": ("UPDATE fiscal_period SET name = 'Renamed' WHERE period_id = ?", (period_id,)),
            "delete": ("DELETE FROM fiscal_period WHERE period_id = ?", (period_id,)),
            "replace": ("INSERT OR REPLACE INTO fiscal_period (period_id, name, start_date, end_date) "
                        "SELECT period_id, name, start_date, end_date FROM fiscal_period WHERE period_id = ?",
                        (period_id,)),
        },
        "period_status_history": {
            "insert": ("INSERT INTO period_status_history (period_id, action, via, user_id, acted_at) "
                       "VALUES (?, 'Close', 'Period close', 1, ?)", (period_id, AT)),
            "update": ("UPDATE period_status_history SET reason = 'x' WHERE history_id = ?", (history_id,)),
            "delete": ("DELETE FROM period_status_history WHERE history_id = ?", (history_id,)),
            "replace": ("INSERT OR REPLACE INTO period_status_history (history_id, period_id, action, via, user_id, "
                        "acted_at) VALUES (?, ?, 'Reopen', 'Period close', 3, ?)", (history_id, period_id, AT)),
        },
        "bank_account": {
            "insert": ("INSERT INTO bank_account (account_id, bank_name) VALUES (?, 'Second Bank')", (spare,)),
            "update": ("UPDATE bank_account SET bank_name = 'Renamed' WHERE bank_account_id = ?", (bank_id,)),
            "delete": ("DELETE FROM bank_account WHERE bank_account_id = ?", (bank_id,)),
            "replace": ("INSERT OR REPLACE INTO bank_account (bank_account_id, account_id, bank_name) "
                        "VALUES (?, ?, 'Other')", (bank_id, spare)),
        },
        "ledger_chain_key": {
            "insert": ("INSERT INTO ledger_chain_key (fingerprint, created_at, created_by) VALUES (?, ?, 1)",
                       (fingerprint(1), AT)),
            "update": ("UPDATE ledger_chain_key SET is_active = 0, retired_at = ?, retire_reason = 'Rotation' "
                       "WHERE key_id = ?", (AT, key_id)),
            "delete": ("DELETE FROM ledger_chain_key WHERE key_id = ?", (key_id,)),
            "replace": ("INSERT OR REPLACE INTO ledger_chain_key (key_id, fingerprint, created_at) VALUES (?, ?, ?)",
                        (key_id, fingerprint(2), AT)),
        },
    }


TABLES = ["company_settings", "approval_policy", "fiscal_period", "period_status_history", "bank_account",
          "ledger_chain_key"]
# Refused for everyone by an older guard as well; trigger order is not fixed, so either message may show.
ALSO_REFUSED = {("period_status_history", "update"), ("period_status_history", "delete"),
                ("ledger_chain_key", "delete"), ("fiscal_period", "delete")}


@pytest.mark.parametrize("action", ["insert", "update", "delete", "replace"])
@pytest.mark.parametrize("table", TABLES)
def test_the_assistant_never_changes_company_controls(conn, table, action):
    sql = control_rows(conn)[table][action]
    as_agent(conn)
    error = refusal(conn, *sql)
    if (table, action) in ALSO_REFUSED:
        assert error is not None
    else:
        assert error == CONTROLS


# A person's normal paths (the services in modules/services: companies, company_settings, approvals, periods,
# bank_accounts, ledger_keys).
PERSON_PATHS = [("company_settings", "update"), ("approval_policy", "insert"), ("approval_policy", "update"),
                ("fiscal_period", "insert"), ("fiscal_period", "update"), ("period_status_history", "insert"),
                ("bank_account", "insert"), ("bank_account", "update"), ("bank_account", "delete"),
                ("ledger_chain_key", "insert"), ("ledger_chain_key", "update")]


@pytest.mark.parametrize("table, action", PERSON_PATHS)
def test_a_person_still_keeps_the_company_controls(conn, table, action):
    rows = control_rows(conn)[table]
    as_human(conn)
    if (table, action) == ("ledger_chain_key", "insert"):   # a rotation: one active key, so retire the old one first
        assert refusal(conn, *rows["update"]) is None
    assert refusal(conn, *rows[action]) is None


# --- 3. journal lines --------------------------------------------------------------------------------------------------

def line_sql(entry_id, amount=500, line_id=None):
    columns = "line_id, entry_id, account_id, debit_cents, credit_cents"
    return (f"INSERT INTO journal_line ({columns}) SELECT ?, ?, account_id, ?, 0 FROM journal_line "
            "WHERE entry_id = ? LIMIT 1", (line_id, entry_id, amount, entry_id))


def first_line(conn, entry_id):
    return conn.execute("SELECT line_id FROM journal_line WHERE entry_id = ? ORDER BY line_id", (entry_id,)).fetchone()[0]


def lines_of(conn, entry_id):
    return conn.execute("SELECT line_id, account_id, debit_cents, credit_cents FROM journal_line WHERE entry_id = ? "
                        "ORDER BY line_id", (entry_id,)).fetchall()


@pytest.fixture
def drafts(conn):
    """A person's draft and the assistant's draft, both in an open period."""
    return entry(conn, origin="Human"), entry(conn, origin="Agent")


def test_the_assistant_writes_lines_on_its_own_draft(conn, drafts):
    _, mine = drafts
    as_agent(conn)
    added = conn.execute(*line_sql(mine)).lastrowid
    assert refusal(conn, "UPDATE journal_line SET debit_cents = 700 WHERE line_id = ?", (added,)) is None
    assert refusal(conn, "DELETE FROM journal_line WHERE line_id = ?", (added,)) is None


@pytest.mark.parametrize("action", ["insert", "update", "delete"])
def test_the_assistant_never_writes_lines_on_a_persons_draft(conn, drafts, action):
    theirs, _ = drafts
    before = lines_of(conn, theirs)
    line_id = first_line(conn, theirs)
    sql = {"insert": line_sql(theirs),
           "update": ("UPDATE journal_line SET debit_cents = debit_cents + 1 WHERE line_id = ?", (line_id,)),
           "delete": ("DELETE FROM journal_line WHERE line_id = ?", (line_id,))}[action]
    as_agent(conn)
    assert refusal(conn, *sql) == OWN
    assert lines_of(conn, theirs) == before


@pytest.mark.parametrize("action", ["insert", "update", "delete"])
def test_the_assistant_never_writes_lines_on_a_posted_entry(conn, drafts, action):
    _, mine = drafts
    post(conn, mine)   # posted by a person
    before = lines_of(conn, mine)
    line_id = first_line(conn, mine)
    sql = {"insert": line_sql(mine),
           "update": ("UPDATE journal_line SET memo = 'x' WHERE line_id = ?", (line_id,)),
           "delete": ("DELETE FROM journal_line WHERE line_id = ?", (line_id,))}[action]
    as_agent(conn)
    assert refusal(conn, *sql) in (OWN, "Posted journal entries cannot be changed")
    assert lines_of(conn, mine) == before


def test_the_assistant_never_moves_its_line_onto_a_persons_entry(conn, drafts):
    theirs, mine = drafts
    as_agent(conn)
    assert refusal(conn, "UPDATE journal_line SET entry_id = ? WHERE line_id = ?", (theirs, first_line(conn, mine))) == OWN


def test_the_assistant_never_takes_a_persons_line_onto_its_draft(conn, drafts):
    theirs, mine = drafts
    as_agent(conn)
    assert refusal(conn, "UPDATE journal_line SET entry_id = ? WHERE line_id = ?", (mine, first_line(conn, theirs))) == OWN


def test_the_assistant_never_replaces_a_persons_line(conn, drafts):
    """INSERT OR REPLACE onto a person's line id, pointed at the assistant's own draft, would delete that line."""
    theirs, mine = drafts
    before = lines_of(conn, theirs)
    as_agent(conn)
    assert refusal(conn, *line_sql(mine, line_id=first_line(conn, theirs))) == LINE_REPLACE   # for everyone (v175)
    sql, params = line_sql(mine, line_id=first_line(conn, theirs))
    assert refusal(conn, sql.replace("INSERT INTO", "INSERT OR REPLACE INTO"), params) == LINE_REPLACE
    assert lines_of(conn, theirs) == before


def test_the_assistant_never_moves_its_line_onto_a_persons_line_id(conn, drafts):
    theirs, mine = drafts
    before = lines_of(conn, theirs)
    as_agent(conn)
    assert refusal(conn, "UPDATE OR REPLACE journal_line SET line_id = ? WHERE line_id = ?",
                   (first_line(conn, theirs), first_line(conn, mine))) in (OWN, LINE_REPLACE)   # either fires first
    assert lines_of(conn, theirs) == before


@pytest.mark.parametrize("action", ["insert", "update", "delete"])
@pytest.mark.parametrize("owner", ["Human", "Agent"])
def test_a_person_still_writes_lines_on_a_draft(conn, drafts, owner, action):
    """A person edits their own draft, and may edit the assistant's draft while reviewing its preview."""
    entry_id = drafts[0] if owner == "Human" else drafts[1]
    line_id = first_line(conn, entry_id)
    sql = {"insert": line_sql(entry_id),
           "update": ("UPDATE journal_line SET debit_cents = debit_cents + 1 WHERE line_id = ?", (line_id,)),
           "delete": ("DELETE FROM journal_line WHERE line_id = ?", (line_id,))}[action]
    as_human(conn)
    assert refusal(conn, *sql) is None
