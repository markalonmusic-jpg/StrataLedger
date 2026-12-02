"""The assistant's locked connection (owner 2026-12-02 14:16, decisions v177; the verifier's note on 50f056d).

Under the Agent stamp the assistant's connection could run the same one-statement clear that tx.py runs before COMMIT;
after it every guard read it as "not the assistant". SQL cannot tell the two clears apart, so the fix is on the
connection: tx.open_assistant_connection opens a fresh connection, stamps it 'Agent' once and installs a SQLite
authorizer (modules/database.py). Statements sent through it never write audit_context, change the schema (temp
included), attach a file, write a PRAGMA or end the transaction; statements a trigger runs are not blocked. Only tx.py
finishes it (finish_assistant_connection), removing the stamp before COMMIT as its own unlocked step. People's
connections are unchanged.
"""
import ast
import dataclasses
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import modules.database as database
from modules.services import periods, tx
from modules.services.context import ServiceContext
from tests.ledger_helpers import ensure_period
from tests.test_schema_ai_guards import (AT, CLEAR, NOT_AUTHORIZED, as_agent, as_human, conn, entry,  # noqa: F401
                                         refusal)
from tests.test_schema_ai_second_wall import CONTROLS, stamp
from tests.test_schema_ai_verifier import PERMS

ROOT = Path(__file__).resolve().parents[1]


# --- the verifier's attack ----------------------------------------------------------------------------------------------

def auto_post_setting(conn):
    return conn.execute("SELECT assistant_auto_post FROM ai_setting WHERE id = 1").fetchone()[0]


def test_the_assistant_cannot_clear_its_stamp_and_then_switch_on_auto_post(conn):
    """The 50f056d path: the exact clear-all tx.py runs, then UPDATE ai_setting. Refused at the clear; the stamp stays
    'Agent', so the settings guard still refuses the update; ai_setting is unchanged."""
    before = auto_post_setting(conn)
    as_agent(conn)
    assert refusal(conn, CLEAR) == NOT_AUTHORIZED
    assert stamp(conn) == ("Agent", 3, 1)
    assert refusal(conn, "UPDATE ai_setting SET assistant_auto_post = 1 WHERE id = 1") == PERMS
    as_human(conn)
    assert auto_post_setting(conn) == before


# --- rule 1: no statement writes audit_context -----------------------------------------------------------------------

STAMP_WRITES = [
    CLEAR,
    "UPDATE audit_context SET origin = 'Human' WHERE id = 1",
    "UPDATE audit_context SET set_at = set_at WHERE id = 1",          # even a write that changes nothing
    "UPDATE main.audit_context SET origin = NULL WHERE id = 1",
    "UPDATE OR REPLACE audit_context SET user_id = 1 WHERE id = 1",
    "INSERT INTO audit_context (id) VALUES (2)",
    "INSERT OR REPLACE INTO audit_context (id, origin) VALUES (1, 'Human')",
    "REPLACE INTO audit_context (id, origin) VALUES (1, 'Human')",
    "DELETE FROM audit_context",
    "WITH x AS (SELECT 1) UPDATE audit_context SET origin = NULL WHERE id = 1",
]


@pytest.mark.parametrize("sql", STAMP_WRITES)
def test_no_statement_writes_the_stamp(conn, sql):
    as_agent(conn)
    assert refusal(conn, sql) == NOT_AUTHORIZED
    assert stamp(conn) == ("Agent", 3, 1)


# --- rule 2: no schema change, temp objects included ---------------------------------------------------------------------

SCHEMA_CHANGES = [
    "DROP TRIGGER audit_context_agent_stamp_locked",
    "DROP TRIGGER ai_setting_never_by_agent_update",
    "CREATE TRIGGER t AFTER INSERT ON merchant_lookup BEGIN SELECT 1; END",
    "CREATE TEMP TRIGGER t AFTER INSERT ON merchant_lookup BEGIN SELECT 1; END",
    "CREATE TABLE t (x)",
    "CREATE TEMP TABLE t (x)",
    "CREATE VIEW v AS SELECT 1",
    "CREATE TEMP VIEW v AS SELECT 1",
    "CREATE INDEX i ON merchant_lookup (summary)",
    "DROP INDEX idx_journal_line_account_id",
    "DROP TABLE merchant_lookup",
    "DROP TABLE saas_usage_telemetry",          # no triggers or indexes: only the DROP TABLE action itself
    "CREATE VIRTUAL TABLE vt USING fts5(a)",
    "ALTER TABLE merchant_lookup ADD COLUMN x TEXT",
    "ALTER TABLE merchant_lookup RENAME TO m2",
    "ANALYZE",
    "REINDEX",
]


@pytest.mark.parametrize("sql", SCHEMA_CHANGES)
def test_no_statement_changes_the_schema(conn, sql):
    as_agent(conn)
    schema = conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall()
    assert refusal(conn, sql) == NOT_AUTHORIZED
    assert conn.execute("SELECT type, name, sql FROM sqlite_master ORDER BY name").fetchall() == schema


@pytest.mark.parametrize("sql", ["ATTACH DATABASE ':memory:' AS other", "DETACH DATABASE other"])
def test_no_file_is_attached(conn, sql):
    as_agent(conn)
    assert refusal(conn, sql) == NOT_AUTHORIZED


# --- rule 3: no PRAGMA that writes ------------------------------------------------------------------------------------------

PRAGMA_WRITES = ["PRAGMA writable_schema = 1", "PRAGMA writable_schema = ON", "PRAGMA foreign_keys = OFF",
                 "PRAGMA recursive_triggers = 1", "PRAGMA defer_foreign_keys = 1", "PRAGMA ignore_check_constraints = 1",
                 "PRAGMA journal_mode = DELETE", "PRAGMA user_version = 7", "PRAGMA busy_timeout = 1",
                 "PRAGMA query_only = 0", "PRAGMA main.writable_schema = 1",
                 "PRAGMA writable_schema"]   # not on the read list either


@pytest.mark.parametrize("sql", PRAGMA_WRITES)
def test_no_pragma_writes(conn, sql):
    as_agent(conn)
    assert refusal(conn, sql) == NOT_AUTHORIZED


@pytest.mark.parametrize("sql", ["PRAGMA foreign_keys", "PRAGMA table_info(journal_entry)",
                                 "PRAGMA index_list(journal_line)", "PRAGMA foreign_key_check(journal_line)",
                                 "PRAGMA data_version", "PRAGMA quick_check(1)", "PRAGMA user_version"])
def test_read_only_pragmas_still_read(conn, sql):
    as_agent(conn)
    conn.execute(sql).fetchall()


def test_foreign_keys_stay_on(conn):
    as_agent(conn)
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


# --- rule 4: only tx.py ends the transaction; no write outside it ------------------------------------------------------------

@pytest.mark.parametrize("sql", ["COMMIT", "END", "ROLLBACK", "BEGIN", "BEGIN IMMEDIATE"])
def test_no_statement_ends_or_starts_the_transaction(conn, sql):
    as_agent(conn)
    assert refusal(conn, sql) == NOT_AUTHORIZED
    assert conn.in_transaction and stamp(conn) == ("Agent", 3, 1)


@pytest.mark.parametrize("call", ["commit", "rollback"])
def test_the_python_calls_cannot_end_it_either(conn, call):
    as_agent(conn)
    with pytest.raises(sqlite3.DatabaseError, match=NOT_AUTHORIZED):
        getattr(conn, call)()
    assert conn.in_transaction and stamp(conn) == ("Agent", 3, 1)


def test_savepoints_inside_the_transaction_still_work(conn):
    as_agent(conn)
    conn.execute("SAVEPOINT a")
    conn.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
    conn.execute("ROLLBACK TO a")
    conn.execute("RELEASE a")
    assert stamp(conn) == ("Agent", 3, 1)


def test_no_write_runs_outside_tx_pys_transaction(conn):
    """Should the transaction ever end without tx.py (an automatic roll-back after a disk error), nothing is written
    unstamped: a write on the connection outside a transaction is refused."""
    as_agent(conn)
    with conn.assistant._unlocked():
        conn.execute("ROLLBACK")   # the stamp goes with it
    assert stamp(conn) == (None, None, None)
    assert refusal(conn, "INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('X', ?)", (AT,)) \
        == NOT_AUTHORIZED


# --- what still works ---------------------------------------------------------------------------------------------------

def test_the_assistant_still_makes_and_edits_its_own_draft(conn):
    ensure_period(conn, "2026-03-15")
    as_agent(conn)
    entry_id = entry(conn)    # an 'Agent' draft and its lines; the audit triggers run on the way
    line_id = conn.execute("SELECT MIN(line_id) FROM journal_line WHERE entry_id = ?", (entry_id,)).fetchone()[0]
    assert refusal(conn, "UPDATE journal_line SET memo = 'checked' WHERE line_id = ?", (line_id,)) is None
    logged = conn.execute("SELECT origin, agent_run_id FROM audit_log WHERE table_name = 'journal_entry' "
                          "AND record_id = ?", (entry_id,)).fetchall()
    assert [row[:] for row in logged] == [("Agent", 1)]
    as_human(conn)   # tx.py's finish: committed
    assert conn.execute("SELECT origin FROM journal_entry WHERE entry_id = ?", (entry_id,)).fetchone()[0] == "Agent"


def test_a_triggers_own_statement_is_not_blocked(conn):
    """Set up by a person: a trigger that writes the stamp row (changing nothing the stamp lock guards). The assistant's
    insert fires it; the trigger's own UPDATE runs, although the same statement sent directly is refused."""
    conn.execute("CREATE TRIGGER test_touch_stamp AFTER INSERT ON merchant_lookup "
                 "BEGIN UPDATE audit_context SET set_at = set_at WHERE id = 1; END")
    as_agent(conn)
    assert refusal(conn, "INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)",
                   (AT,)) is None
    assert refusal(conn, "UPDATE audit_context SET set_at = set_at WHERE id = 1") == NOT_AUTHORIZED


def test_reads_still_work(conn):
    as_agent(conn)
    assert conn.execute("SELECT COUNT(*) FROM audit_context").fetchone()[0] == 1
    assert conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' LIMIT 1").fetchone() is not None


# --- tx.py ------------------------------------------------------------------------------------------------------------------

def contexts(path, tmp_path):
    person = ServiceContext(user_id=1, company_id=1, origin="Human", company_db_path=path,
                            master_db_path=tmp_path / "master.db", now=AT)
    return person, dataclasses.replace(person, origin="Agent", agent_run_id=5)


def test_audit_stamp_leaves_an_assistant_connections_stamp_intact(conn):
    as_agent(conn)
    agent = SimpleNamespace(user_id=9, now=AT, origin="Agent", agent_run_id=9)
    person = SimpleNamespace(user_id=1, now=AT, origin="Human", agent_run_id=None)
    for context in (agent, person):
        tx.AuditStamp(context, company=True).begin(conn.assistant)
        tx.AuditStamp(context, company=True).end(conn.assistant)
    assert stamp(conn) == ("Agent", 3, 1)


def test_an_assistant_write_gets_the_locked_connection_and_a_person_the_plain_one(fresh_company, tmp_path):
    person, agent = contexts(fresh_company, tmp_path)
    with tx.write_transaction(fresh_company, agent) as c:
        assert isinstance(c, database.AssistantConnection)
        assert c.execute("SELECT origin, user_id, agent_run_id FROM audit_context").fetchone()[:] == ("Agent", 1, 5)
        with pytest.raises(sqlite3.DatabaseError, match=NOT_AUTHORIZED):
            c.execute(CLEAR)
        c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
    with tx.write_transaction(fresh_company, person) as c:     # people's connections exactly as before
        assert type(c) is sqlite3.Connection
        assert c.execute("SELECT origin, user_id FROM audit_context").fetchone()[:] == ("Human", 1)
        c.execute("PRAGMA foreign_keys").fetchone()
        c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Lowes', ?)", (AT,))
    check = database.get_connection(fresh_company)
    try:
        rows = check.execute("SELECT merchant_name FROM merchant_lookup ORDER BY merchant_id").fetchall()
        assert [r[0] for r in rows] == ["Home Depot", "Lowes"]
        assert check.execute("SELECT origin, user_id, agent_run_id FROM audit_context").fetchone()[:] == (None, None, None)
    finally:
        check.close()


def test_a_refused_assistant_write_rolls_back_and_leaves_no_stamp(fresh_company, tmp_path):
    _, agent = contexts(fresh_company, tmp_path)
    with pytest.raises(Exception):
        with tx.write_transaction(fresh_company, agent) as c:
            c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
            c.execute("UPDATE ai_setting SET assistant_auto_post = 1 WHERE id = 1")   # refused by its guard
    check = database.get_connection(fresh_company)
    try:
        assert check.execute("SELECT COUNT(*) FROM merchant_lookup").fetchone()[0] == 0
        assert check.execute("SELECT origin, user_id, agent_run_id FROM audit_context").fetchone()[:] == (None, None, None)
    finally:
        check.close()


def test_each_assistant_transaction_gets_a_fresh_connection(fresh_company, tmp_path):
    _, agent = contexts(fresh_company, tmp_path)
    seen = []
    for _ in range(2):
        with tx.write_transaction(fresh_company, agent) as c:
            seen.append(c)
    assert seen[0] is not seen[1]
    with pytest.raises(sqlite3.ProgrammingError):   # closed by tx.py
        seen[0].execute("SELECT 1")


# --- period_status_history: a real row, and the assistant's update and delete probed ----------------------------------------

def closed_period(fresh_company, tmp_path):
    """A real close: periods._close, the service's own statements, in a person's write transaction."""
    person, _ = contexts(fresh_company, tmp_path)
    seed = database.get_connection(fresh_company)
    try:
        period_id = ensure_period(seed, "2026-03-15")
        seed.commit()
        period = dict(seed.execute("SELECT period_id, fiscal_year_id FROM fiscal_period WHERE period_id = ?",
                                   (period_id,)).fetchone())
    finally:
        seed.close()
    with tx.write_transaction(fresh_company, person) as c:
        periods._close(c, person, period, "Period close")
    return period_id


HISTORY_PROBES = {"update": "UPDATE period_status_history SET reason = 'changed' WHERE history_id = ?",
                  "delete": "DELETE FROM period_status_history WHERE history_id = ?"}


@pytest.mark.parametrize("action", ["update", "delete"])
def test_the_assistant_never_changes_a_real_close_record(conn, tmp_path, action):
    period_id = closed_period(conn.path, tmp_path)
    history = conn.execute("SELECT * FROM period_status_history WHERE period_id = ?", (period_id,)).fetchall()
    assert [(r["action"], r["via"], r["user_id"]) for r in history] == [("Close", "Period close", 1)]
    as_agent(conn)
    error = refusal(conn, HISTORY_PROBES[action], (history[0]["history_id"],))
    everyone = {"update": "Period history cannot be changed", "delete": "Period history cannot be deleted"}[action]
    assert error in (CONTROLS, everyone), error   # both guards refuse it; SQLite does not fix which fires first
    as_human(conn)
    assert conn.execute("SELECT * FROM period_status_history").fetchall() == history


@pytest.mark.parametrize("action", ["update", "delete"])
def test_the_assistant_guard_itself_refuses_the_close_record_change(conn, tmp_path, action):
    """Probe of the Agent guard alone: with the everyone-guard on that action dropped in this test's company file, the
    assistant is still refused with its own message, and a person is not."""
    period_id = closed_period(conn.path, tmp_path)
    conn.execute(f"DROP TRIGGER period_status_history_no_{action}")   # set up by a person, for this probe only
    history_id = conn.execute("SELECT history_id FROM period_status_history WHERE period_id = ?",
                              (period_id,)).fetchone()[0]
    as_agent(conn)
    assert refusal(conn, HISTORY_PROBES[action], (history_id,)) == CONTROLS
    as_human(conn)
    assert refusal(conn, HISTORY_PROBES[action], (history_id,)) is None


# --- static rules ---------------------------------------------------------------------------------------------------------

def names_used(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} | \
           {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


def module_files():
    return [p for p in (ROOT / "modules").rglob("*.py")] + [ROOT / "app_strata.pyw"]


@pytest.mark.parametrize("name, allowed", [
    ("_unlocked", {"modules/database.py", "modules/services/tx.py"}),
    ("set_authorizer", {"modules/database.py"}),
    ("get_assistant_connection", {"modules/database.py", "modules/services/tx.py"}),
    ("lock_assistant_connection", {"modules/database.py", "modules/services/tx.py"}),
    ("finish_assistant_connection", {"modules/services/tx.py"}),
])
def test_only_tx_py_stamps_unlocks_and_finishes_the_assistant_connection(name, allowed):
    users = {p.relative_to(ROOT).as_posix() for p in module_files() if p.exists() and name in names_used(p)}
    assert users <= allowed, f"{name} used outside {sorted(allowed)}: {sorted(users - allowed)}"
