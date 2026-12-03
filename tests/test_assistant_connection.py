"""The assistant's read-only connection and the Agent writer's allowed tables (owner 2026-12-02 14:16, 14:40 and
14:55; owner_decisions v177).

1. tx.open_assistant_connection is read-only: mode=ro, PRAGMA query_only = ON, and a SQLite authorizer
   (modules/database.py) that refuses every write, schema change, ATTACH and DETACH, load_extension and every PRAGMA
   outside the read-only lists (query_only included), and reads of the writer stamp, the audit logs, the ledger
   keys, payroll tables, tax IDs, bank details and payroll costs. It carries no Agent stamp: nothing is written
   through it.
2. The assistant's writes go through services under as_agent, on write_transaction's normal connections stamped
   'Agent'. There, deny by default: every table not on ALLOWED refuses INSERT, UPDATE and DELETE.
   entry_number_sequence steps by exactly one; import staging keeps review statuses only.
"""
import ast
import dataclasses
import re
import sqlite3
from pathlib import Path

import pytest

import modules.database as database
from modules.services import periods, tx
from modules.services.context import ServiceContext
from modules.services.errors import SaveFailedError
from tests.ledger_helpers import ensure_period, make_account
from tests.test_schema_ai_guards import AT, as_agent, as_human, conn, entry  # noqa: F401 (conn: the fixture)
from tests.test_schema_ai_second_wall import CONTROLS
from tests.test_schema_replan import insert

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "migrations" / "001_company.sql"
NOT_AUTHORIZED = "not authorized"
DENY = "The assistant can't change this; it may prepare a draft for a person to accept"
REVIEW = "An import the assistant starts stops at review; a person approves and posts it"
OWN = "The assistant makes and posts only its own entries"
STEP = "The assistant moves the entry number counter forward by exactly one"

# The Agent writer's allowed tables (owner 14:40, 14:55). Every other table needs an unconditional Agent guard on
# INSERT, UPDATE and DELETE; a new table fails test_every_table_is_placed until it is placed.
ALLOWED = {
    "journal_entry", "journal_line", "journal_line_dimension",     # its own unposted drafts (guards in the baseline)
    "entry_number_sequence",                                        # UPDATE by exactly one (approved auto-post)
    "capture_message", "capture_draft",                             # capture_* except capture_address
    "agent_run", "agent_suggestion", "ai_usage", "merchant_lookup",
    "approval_request",                                             # Pending insert and cancel, as guarded
    "import_batch", "staged_transaction", "staged_line", "bank_statement_line",   # import drafts, review only
    "audit_log",                                                    # INSERT by the audit triggers
    "audit_context",   # the stamp: audit_context_agent_stamp_locked lets only tx.py's whole clear through (2eb545f)
}
MUST_REFUSE = ["ai_model_price", "document_approval_setting", "bank_rule", "lock_area", "period_lock",
               "invoice_series", "company_addon", "form_1099_threshold", "close_step", "close_task",
               "close_task_dependency", "close_task_template", "close_task_template_dependency", "stage_trigger",
               "service_type", "capture_address", "ledger_checkpoint", "payment_term"]


def refusal(c, sql, params=()):
    try:
        c.execute(sql, params)
    except sqlite3.DatabaseError as error:
        return str(error)
    return None


# --- 1. the read-only assistant connection -----------------------------------------------------------------------------

@pytest.fixture
def assistant(conn, fresh_company):
    """The assistant's connection to a company a person has set up (and committed)."""
    as_human(conn)
    ensure_period(conn, "2026-03-15")
    contact = insert(conn, "contact", name="Acme Supply", tax_id="12-3456789")
    insert(conn, "bank_account", account_id=make_account(conn, "1010"), bank_name="First Bank",
           account_number="000123456789", routing_number="021000021", account_last4="6789")
    insert(conn, "time_entry", contact_id=contact, work_date="2026-03-15", hours=8, wage_cents=24000,
           burden_cents=3000)
    conn.execute("CREATE TABLE payroll_run (run_id INTEGER PRIMARY KEY, gross_cents INTEGER)")   # a future table
    conn.execute("UPDATE audit_context SET user_id = NULL, origin = NULL WHERE id = 1")
    conn.commit()
    c = tx.open_assistant_connection(fresh_company)
    yield c
    c.close()


WRITES = [
    "INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', '2026-04-01')",
    "UPDATE ai_setting SET assistant_auto_post = 1 WHERE id = 1",
    "DELETE FROM merchant_lookup",
    "UPDATE audit_context SET origin = NULL WHERE id = 1",
    "INSERT INTO audit_log (table_name, record_id, action, changed_at) VALUES ('x', 1, 'INSERT', '2026-04-01')",
    "INSERT OR REPLACE INTO ai_setting (id) VALUES (1)",
]


@pytest.mark.parametrize("sql", WRITES)
def test_nothing_is_written_through_the_assistant_connection(assistant, sql):
    assert refusal(assistant, sql) == NOT_AUTHORIZED


def test_query_only_is_on_and_cannot_be_switched_off(assistant):
    assert assistant.execute("PRAGMA query_only").fetchone()[0] == 1
    for sql in ("PRAGMA query_only = OFF", "PRAGMA query_only = 0", "PRAGMA main.query_only = false"):
        assert refusal(assistant, sql) == NOT_AUTHORIZED
    assert assistant.execute("PRAGMA query_only").fetchone()[0] == 1


def test_the_file_is_opened_read_only(assistant):
    """Below the authorizer and query_only: with both lifted here, the file itself still refuses the write."""
    assistant.set_authorizer(None)
    assistant.execute("PRAGMA query_only = OFF")
    with pytest.raises(sqlite3.OperationalError, match="readonly database"):
        assistant.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('X', '2026-04-01')")


def test_load_extension_is_refused(assistant):
    # Refused when the statement is prepared: the WHERE 0 means it would never run, so only the authorizer refuses.
    assert refusal(assistant, "SELECT load_extension('x') WHERE 0") == "not authorized to use function: load_extension"


@pytest.mark.parametrize("sql", [
    "DROP TRIGGER audit_context_agent_stamp_locked", "DROP TRIGGER ai_model_price_agent_denied_update",
    "CREATE TRIGGER t AFTER INSERT ON merchant_lookup BEGIN SELECT 1; END",
    "CREATE TEMP TRIGGER t AFTER INSERT ON merchant_lookup BEGIN SELECT 1; END",
    "CREATE TEMP TABLE t (x)", "CREATE TABLE t (x)", "CREATE TEMP VIEW v AS SELECT 1",
    "ALTER TABLE merchant_lookup ADD COLUMN x TEXT", "DROP TABLE saas_usage_telemetry",
    "ATTACH DATABASE ':memory:' AS other", "DETACH DATABASE other",
    "PRAGMA writable_schema = 1", "PRAGMA writable_schema", "PRAGMA foreign_keys = OFF", "PRAGMA recursive_triggers = 1",
    "PRAGMA journal_mode = DELETE", "PRAGMA user_version = 7",
])
def test_no_schema_change_attach_or_pragma_write(assistant, sql):
    assert refusal(assistant, sql) == NOT_AUTHORIZED


@pytest.mark.parametrize("sql", [
    "SELECT tax_id FROM contact", "SELECT tax_id FROM company_settings",
    "SELECT account_number FROM bank_account", "SELECT routing_number FROM bank_account",
    "SELECT account_last4 FROM bank_account", "SELECT bank_payee_id FROM contact",
    "SELECT wage_cents FROM time_entry", "SELECT burden_cents FROM time_entry",
    "SELECT * FROM contact", "SELECT name FROM contact WHERE tax_id LIKE '12%'",   # a filter reads the column too
    "SELECT COUNT(*) FROM payroll_run", "SELECT COUNT(*) FROM audit_log", "SELECT COUNT(*) FROM access_event",
    "SELECT origin FROM audit_context", "SELECT fingerprint FROM ledger_chain_key",
])
def test_no_raw_read_of_sensitive_data(assistant, sql):
    # SQLite names a refused column ("access to contact.tax_id is prohibited"); a refused table read (COUNT(*))
    # reports "not authorized".
    error = refusal(assistant, sql)
    assert error is not None and re.fullmatch(r"access to \w+\.\w+ is prohibited|not authorized", error), error


@pytest.mark.parametrize("sql", [
    "SELECT name FROM contact", "SELECT bank_name FROM bank_account", "SELECT hours FROM time_entry",
    "SELECT COUNT(*) FROM journal_entry", "PRAGMA table_info(contact)", "PRAGMA foreign_keys", "PRAGMA data_version",
])
def test_ordinary_reads_still_work(assistant, sql):
    assistant.execute(sql).fetchall()


# --- 2. writes go through services under as_agent ------------------------------------------------------------------------

def contexts(path, tmp_path):
    person = ServiceContext(user_id=1, company_id=1, origin="Human", company_db_path=path,
                            master_db_path=tmp_path / "master.db", now=AT)
    return person, dataclasses.replace(person, origin="Agent", agent_run_id=5)


def test_a_service_write_under_as_agent_carries_the_agent_origin(fresh_company, tmp_path):
    _, agent = contexts(fresh_company, tmp_path)
    with tx.write_transaction(fresh_company, agent) as c:
        assert type(c) is sqlite3.Connection   # a normal write connection
        assert c.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == ("Agent", 5)
        merchant = c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?) "
                             "RETURNING merchant_id", (AT,)).fetchone()[0]
    check = database.get_connection(fresh_company)
    try:
        logged = check.execute("SELECT origin, agent_run_id FROM audit_log WHERE table_name = 'merchant_lookup' "
                               "AND record_id = ?", (merchant,)).fetchall()
        assert [r[:] for r in logged] == [("Agent", 5)]
        assert check.execute("SELECT origin FROM audit_context").fetchone()[0] is None   # cleared at COMMIT
    finally:
        check.close()


def test_a_denied_table_refuses_the_service_write_and_nothing_is_saved(fresh_company, tmp_path):
    _, agent = contexts(fresh_company, tmp_path)
    with pytest.raises(SaveFailedError):
        with tx.write_transaction(fresh_company, agent) as c:
            c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
            c.execute("UPDATE lock_area SET label = 'Changed' WHERE area_code = 'billing'")
    check = database.get_connection(fresh_company)
    try:
        assert check.execute("SELECT COUNT(*) FROM merchant_lookup").fetchone()[0] == 0
        assert check.execute("SELECT label FROM lock_area WHERE area_code = 'billing'").fetchone()[0] == "Billing"
    finally:
        check.close()


# --- the must-refuse tables --------------------------------------------------------------------------------------------

def test_the_assistant_never_sets_a_model_price_to_zero(conn):
    price = insert(conn, "ai_model_price", provider="Anthropic", model="m1", input_millicents_per_million=300000,
                   output_millicents_per_million=1500000, as_of="2026-04-01")
    as_agent(conn)
    assert refusal(conn, "UPDATE ai_model_price SET input_millicents_per_million = 0, "
                         "output_millicents_per_million = 0 WHERE price_id = ?", (price,)) == DENY


def test_the_assistant_never_switches_off_a_document_approval(conn):
    conn.execute("UPDATE document_approval_setting SET requires_approval = 1 WHERE document_type = 'Bill'")
    as_agent(conn)
    assert refusal(conn, "UPDATE document_approval_setting SET requires_approval = 0 "
                         "WHERE document_type = 'Bill'") == DENY


def test_the_assistant_never_writes_a_bank_rule(conn):
    rule = insert(conn, "bank_rule", name="Fuel")
    as_agent(conn)
    assert refusal(conn, "INSERT INTO bank_rule (name) VALUES ('Everything to suspense')") == DENY
    assert refusal(conn, "UPDATE bank_rule SET is_active = 0 WHERE rule_id = ?", (rule,)) == DENY
    assert refusal(conn, "DELETE FROM bank_rule WHERE rule_id = ?", (rule,)) == DENY


def test_the_assistant_never_changes_a_lock_area(conn):
    as_agent(conn)
    assert refusal(conn, "UPDATE lock_area SET label = 'x' WHERE area_code = 'billing'") == DENY
    assert refusal(conn, "INSERT INTO lock_area (area_code, label, sort_order) VALUES ('x', 'X', 99)") == DENY


def test_a_person_still_keeps_those_settings(conn):
    as_human(conn)
    insert(conn, "ai_model_price", provider="Anthropic", model="m1", input_millicents_per_million=1,
           output_millicents_per_million=1, as_of="2026-04-01")
    conn.execute("UPDATE document_approval_setting SET requires_approval = 1 WHERE document_type = 'Bill'")
    insert(conn, "bank_rule", name="Fuel")
    conn.execute("UPDATE lock_area SET label = 'Billing and AR' WHERE area_code = 'billing'")


# --- coverage: every table is placed -------------------------------------------------------------------------------------

UNCONDITIONAL = re.compile(
    r"BEFORE\s+(INSERT|UPDATE|DELETE)\s+ON\s+(\w+)\s+WHEN\s+\(SELECT active FROM agent_writer\)"
    r"\s+BEGIN\s+SELECT\s+RAISE\(ABORT,", re.I)


def unplaced(schema_sql):
    """Tables neither on ALLOWED nor guarded (unconditional Agent RAISE) on all of INSERT, UPDATE and DELETE, and
    ALLOWED names that are not tables."""
    c = sqlite3.connect(":memory:")
    c.executescript(schema_sql)
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                      "AND name NOT LIKE 'sqlite_%'")}
    guarded = {(m.group(2), m.group(1).upper()) for (sql,) in c.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger'") for m in [UNCONDITIONAL.search(sql)] if m}
    return (sorted(t for t in tables - ALLOWED
                   if any((t, op) not in guarded for op in ("INSERT", "UPDATE", "DELETE"))),
            sorted(ALLOWED - tables))


def test_every_table_is_placed():
    missing, stale = unplaced(BASELINE.read_text(encoding="utf-8"))
    assert missing == [], f"tables with no Agent placement (add to ALLOWED or guard them): {missing}"
    assert stale == [], f"ALLOWED names no table: {stale}"


def test_a_new_table_fails_until_it_is_placed():
    missing, _ = unplaced(BASELINE.read_text(encoding="utf-8") + "\nCREATE TABLE zz_new_table (x);\n")
    assert missing == ["zz_new_table"]


@pytest.mark.parametrize("table", MUST_REFUSE)
def test_each_must_refuse_table_is_guarded(table):
    missing, _ = unplaced(BASELINE.read_text(encoding="utf-8"))
    assert table not in ALLOWED and table not in missing


# --- entry_number_sequence: UPDATE by exactly one ---------------------------------------------------------------------------

def counter(conn):
    return conn.execute("SELECT last_number FROM entry_number_sequence WHERE id = 1").fetchone()[0]


def test_the_assistant_steps_the_counter_by_one(conn):
    as_agent(conn)
    start = counter(conn)
    assert refusal(conn, "UPDATE entry_number_sequence SET last_number = last_number + 1 WHERE id = 1") is None
    assert counter(conn) == start + 1


@pytest.mark.parametrize("sql", ["UPDATE entry_number_sequence SET last_number = last_number + 2 WHERE id = 1",
                                 "UPDATE entry_number_sequence SET last_number = last_number - 1 WHERE id = 1",
                                 "UPDATE entry_number_sequence SET last_number = 0 WHERE id = 1",
                                 "INSERT INTO entry_number_sequence (id, last_number) VALUES (2, 0)",
                                 "DELETE FROM entry_number_sequence"])
def test_the_assistant_never_skips_rewinds_adds_or_removes_the_counter(conn, sql):
    as_agent(conn)
    start = counter(conn)
    assert refusal(conn, sql) is not None
    assert counter(conn) == start


@pytest.mark.parametrize("delta", [2, -1], ids=["skip", "back"])
def test_the_assistant_guard_itself_refuses_a_skip_or_a_rewind(conn, delta):
    """With the everyone-guard on the counter dropped in this test's file, the Agent guard alone still refuses."""
    conn.execute("DROP TRIGGER entry_number_sequence_step")   # set up by a person, for this probe only
    conn.execute("UPDATE entry_number_sequence SET last_number = 5 WHERE id = 1")
    as_agent(conn)
    sql = "UPDATE entry_number_sequence SET last_number = last_number + ? WHERE id = 1"
    assert refusal(conn, sql, (delta,)) == STEP
    as_human(conn)
    assert refusal(conn, sql, (delta,)) is None


@pytest.mark.parametrize("sql", ["INSERT INTO entry_number_sequence (id, last_number) VALUES (2, 0)",
                                 "DELETE FROM entry_number_sequence"])
def test_the_assistant_guard_itself_refuses_adding_or_removing_the_counter(conn, sql):
    conn.execute("DROP TRIGGER entry_number_sequence_no_delete")   # set up by a person, for this probe only
    as_agent(conn)
    assert refusal(conn, sql) == DENY


# --- import staging: review statuses only ----------------------------------------------------------------------------------

def bank_account_id(conn):
    from tests.test_schema_area12 import bank
    return bank(conn)[0]


def test_an_assistant_import_stages_rows_for_review(conn):
    bank_id = bank_account_id(conn)
    as_agent(conn)
    batch = conn.execute("INSERT INTO import_batch (batch_type, status, origin) VALUES ('Bills', 'Imported', 'Agent') "
                         "RETURNING batch_id").fetchone()[0]
    stage = conn.execute("INSERT INTO staged_transaction (batch_id, txn_type, amount_cents, status, origin) "
                         "VALUES (?, 'Bill', 1000, 'New', 'Agent') RETURNING stage_id", (batch,)).fetchone()[0]
    conn.execute("INSERT INTO staged_line (stage_id, amount_cents, origin) VALUES (?, 1000, 'Agent')", (stage,))
    conn.execute("UPDATE staged_transaction SET status = 'Coded' WHERE stage_id = ?", (stage,))
    conn.execute("UPDATE import_batch SET status = 'In review' WHERE batch_id = ?", (batch,))
    conn.execute("INSERT INTO bank_statement_line (bank_account_id, source, posted_date, amount_cents, fingerprint, "
                 "origin) VALUES (?, 'File', '2026-03-15', -1000, 'f1', 'Agent')", (bank_id,))


def staged(conn, mine=False):
    """A batch, a staged row, a staged line and a bank line: a person's (origin Human, Import), or with mine=True the
    assistant's own (origin 'Agent', written under the Agent stamp, which stays on)."""
    bank_id = bank_account_id(conn)
    if mine:
        as_agent(conn)
    who, line_origin = ("Agent", "Agent") if mine else ("Human", "Import")
    batch = conn.execute("INSERT INTO import_batch (batch_type, status, origin) VALUES ('Bills', 'Imported', ?) "
                         "RETURNING batch_id", (who,)).fetchone()[0]
    stage = conn.execute("INSERT INTO staged_transaction (batch_id, txn_type, amount_cents, status, origin) "
                         "VALUES (?, 'Bill', 1000, 'New', ?) RETURNING stage_id", (batch, who)).fetchone()[0]
    conn.execute("INSERT INTO staged_line (stage_id, amount_cents, origin) VALUES (?, 1000, ?)", (stage, who))
    line = conn.execute("INSERT INTO bank_statement_line (bank_account_id, source, posted_date, amount_cents, "
                        "fingerprint, origin) VALUES (?, 'File', '2026-03-15', -1000, 'f2', ?) "
                        "RETURNING statement_line_id", (bank_id, line_origin)).fetchone()[0]
    return batch, stage, line


@pytest.mark.parametrize("move", [
    "UPDATE staged_transaction SET status = 'Approved' WHERE stage_id = :stage",
    "UPDATE staged_transaction SET status = 'Posted' WHERE stage_id = :stage",
    "UPDATE staged_transaction SET status = 'Rejected' WHERE stage_id = :stage",
    "UPDATE staged_transaction SET approved_by = 3, approved_at = '2026-04-01' WHERE stage_id = :stage",
    "UPDATE import_batch SET status = 'Approved' WHERE batch_id = :batch",
    "UPDATE import_batch SET status = 'Posted' WHERE batch_id = :batch",
    "UPDATE bank_statement_line SET status = 'Excluded', excluded_by = 3, excluded_at = '2026-04-01', "
    "exclude_reason = 'x' WHERE statement_line_id = :line",
    "INSERT INTO staged_transaction (txn_type, amount_cents, status, origin) VALUES ('Bill', 5, 'Approved', 'Agent')",
    "INSERT INTO import_batch (batch_type, status, origin) VALUES ('Bills', 'Posted', 'Agent')",
], ids=["stage-approved", "stage-posted", "stage-rejected", "stage-approver", "batch-approved", "batch-posted",
        "line-excluded", "insert-approved", "insert-posted"])
def test_an_assistant_import_stops_at_review(conn, move):
    batch, stage, line = staged(conn, mine=True)
    assert refusal(conn, move, {"stage": stage, "batch": batch, "line": line}) == REVIEW


@pytest.mark.parametrize("status", ["Approved", "Posted"])
def test_a_person_still_approves_and_posts_a_staging_row(conn, status):
    _, stage, _ = staged(conn)
    as_human(conn)
    assert refusal(conn, "UPDATE staged_transaction SET status = ? WHERE stage_id = ?", (status, stage)) is None


# --- the other allowed tables ---------------------------------------------------------------------------------------------

def test_the_assistant_records_its_run_suggestions_usage_and_captures(conn):
    as_agent(conn)
    run = conn.execute("INSERT INTO agent_run (user_id, kind, started_at) VALUES (3, 'capture', ?) RETURNING run_id",
                       (AT,)).fetchone()[0]
    conn.execute("INSERT INTO agent_suggestion (run_id, record_type) VALUES (?, 'invoice')", (run,))
    conn.execute("INSERT INTO ai_usage (used_at, usage_month, provider, model, input_tokens, output_tokens, "
                 "cost_millicents) VALUES (?, '2026-04', 'Anthropic', 'm1', 10, 10, 1)", (AT,))
    conn.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
    message = conn.execute("INSERT INTO capture_message (source, received_at, status, uploaded_by_user_id, "
                           "content_fingerprint) VALUES ('Upload', ?, 'Needs review', 1, 'abc') RETURNING message_id",
                           (AT,)).fetchone()[0]
    conn.execute("INSERT INTO capture_draft (message_id, target_type, origin, run_id) "
                 "VALUES (?, 'Vendor bill', 'Agent', ?)", (message, run))


def test_line_dimensions_only_on_its_own_draft(conn):
    ensure_period(conn, "2026-03-15")
    type_id = insert(conn, "dimension_type", name="Region")
    value_id = insert(conn, "dimension_value", dimension_type_id=type_id, code="W", name="West")
    theirs, mine = entry(conn, origin="Human"), entry(conn, origin="Agent")
    line = {e: conn.execute("SELECT MIN(line_id) FROM journal_line WHERE entry_id = ?", (e,)).fetchone()[0]
            for e in (theirs, mine)}
    as_agent(conn)
    sql = "INSERT INTO journal_line_dimension (line_id, dimension_type_id, dimension_value_id) VALUES (?, ?, ?)"
    assert refusal(conn, sql, (line[mine], type_id, value_id)) is None
    assert refusal(conn, sql, (line[theirs], type_id, value_id)) == OWN


# --- period_status_history: a real close row, the assistant's update and delete probed --------------------------------------

def closed_period(path, tmp_path):
    person, _ = contexts(path, tmp_path)
    seed = database.get_connection(path)
    try:
        period_id = ensure_period(seed, "2026-03-15")
        seed.commit()
        period = dict(seed.execute("SELECT period_id, fiscal_year_id FROM fiscal_period WHERE period_id = ?",
                                   (period_id,)).fetchone())
    finally:
        seed.close()
    with tx.write_transaction(path, person) as c:
        periods._close(c, person, period, "Period close")   # the close service's own statements
    return period_id


HISTORY_PROBES = {"update": "UPDATE period_status_history SET reason = 'changed' WHERE history_id = ?",
                  "delete": "DELETE FROM period_status_history WHERE history_id = ?"}


@pytest.mark.parametrize("action", ["update", "delete"])
def test_the_assistant_never_changes_a_real_close_record(conn, fresh_company, tmp_path, action):
    conn.commit()
    period_id = closed_period(fresh_company, tmp_path)
    history = conn.execute("SELECT * FROM period_status_history WHERE period_id = ?", (period_id,)).fetchall()
    assert [(r["action"], r["via"], r["user_id"]) for r in history] == [("Close", "Period close", 1)]
    as_agent(conn)
    everyone = {"update": "Period history cannot be changed", "delete": "Period history cannot be deleted"}[action]
    assert refusal(conn, HISTORY_PROBES[action], (history[0]["history_id"],)) in (CONTROLS, everyone)
    assert conn.execute("SELECT * FROM period_status_history").fetchall() == history


@pytest.mark.parametrize("action", ["update", "delete"])
def test_the_assistant_guard_itself_refuses_the_close_record_change(conn, fresh_company, tmp_path, action):
    conn.commit()
    period_id = closed_period(fresh_company, tmp_path)
    conn.execute(f"DROP TRIGGER period_status_history_no_{action}")   # set up by a person, for this probe only
    history_id = conn.execute("SELECT history_id FROM period_status_history WHERE period_id = ?",
                              (period_id,)).fetchone()[0]
    as_agent(conn)
    assert refusal(conn, HISTORY_PROBES[action], (history_id,)) == CONTROLS
    as_human(conn)
    assert refusal(conn, HISTORY_PROBES[action], (history_id,)) is None


# --- static rules ---------------------------------------------------------------------------------------------------------------

def names_used(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)} | \
           {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


@pytest.mark.parametrize("name, allowed", [
    ("set_authorizer", {"modules/database.py"}),
    ("get_assistant_connection", {"modules/database.py", "modules/services/tx.py"}),
])
def test_only_database_and_tx_build_the_assistant_connection(name, allowed):
    users = {p.relative_to(ROOT).as_posix() for p in (ROOT / "modules").rglob("*.py") if name in names_used(p)}
    assert users <= allowed, f"{name} used outside {sorted(allowed)}: {sorted(users - allowed)}"
