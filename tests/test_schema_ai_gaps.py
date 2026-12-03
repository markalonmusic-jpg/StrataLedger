"""The six assistant-write gaps the verifier found on 1d1c054 (owner 2026-12-02 17:58, owner_decisions).

G1. The runner's own tables (schema_version, schema_baseline) are guarded like every other table, and the coverage
    test reads a built company file, so a table the runner makes is placed too.
G2. A bank line a person imported changes only through that person's approval; the assistant edits or deletes its own
    lines only while they are in review. Its approval request shows the old and new values and names its run.
G3. The assistant deletes only the staged rows it made and never moves a reviewed import back.
G4. tx.py's clear keeps the run id, and agent_writer treats a NULL origin with a leftover run as the assistant; only
    the first change on a new connection moves the stamp off it.
G5. While the stamp is the assistant's, its terminal and software version are locked too.
G6. One assistant run steps the entry number counter at most 500 times; a new run starts again from zero.
"""
import ast
import dataclasses
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

import modules.database as database
from modules.services import company_settings, ledger, periods, tx
from modules.services.context import ServiceContext
from modules.services.errors import SaveFailedError
from tests import ledger_helpers as lh
from tests.authz_world import world  # noqa: F401  (fixture)
from tests.test_assistant_connection import ALLOWED, UNCONDITIONAL, bank_account_id, staged
from tests.test_schema_ai_guards import AT, CLEAR, as_agent, as_human, conn, next_transaction  # noqa: F401 (conn)
from tests.test_schema_ai_second_wall import CONTROLS, WHO

ROOT = Path(__file__).resolve().parents[1]
DENY = "The assistant can't change this; it may prepare a draft for a person to accept"
MARK = "Only the assistant's own writer marks a row as the assistant's, and the mark never changes"
BANK = ("The assistant edits or deletes only its own bank lines while they are in review; a person approves any "
        "other change")
STAGE_DEL = "The assistant deletes only the staged rows it made"
BACK = "The assistant never moves a reviewed import back; a person decides it"
REVIEW = "An import the assistant starts stops at review; a person approves and posts it"
RUN = "An assistant request names the run that filed it"
LOCKED = "The assistant never changes an approval request; cancel it and submit a new one"
CAP = "The assistant has used 500 entry numbers in this run; a new run starts again from zero"


def refusal(c, sql, params=()):
    try:
        c.execute(sql, params)
    except sqlite3.DatabaseError as error:
        return str(error)
    return None


def one(c, sql, params=()):
    return c.execute(sql, params).fetchone()[0]


# --- G1: the runner's tables ----------------------------------------------------------------------------------------------

def unplaced_in(c):
    """unplaced() for a built file: every table in it, the runner's own included."""
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                      "AND name NOT LIKE 'sqlite_%'")}
    guarded = {(m.group(2), m.group(1).upper()) for (sql,) in c.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger'") for m in [UNCONDITIONAL.search(sql)] if m}
    return sorted(t for t in tables - ALLOWED if any((t, op) not in guarded for op in ("INSERT", "UPDATE", "DELETE")))


def test_every_table_in_a_built_company_is_placed(conn):
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"schema_version", "schema_baseline"} <= tables   # the runner's own, not in the baseline file
    assert unplaced_in(conn) == []


def test_a_table_the_runner_makes_fails_until_it_is_placed(conn):
    conn.execute("CREATE TABLE zz_runner_table (x)")
    assert unplaced_in(conn) == ["zz_runner_table"]


@pytest.mark.parametrize("sql", [
    "INSERT INTO schema_version (version) VALUES (99)",
    "UPDATE schema_version SET version = 99",
    "DELETE FROM schema_version",
    "UPDATE schema_baseline SET sha256 = 'f00d'",
    "DELETE FROM schema_baseline",
    "INSERT OR REPLACE INTO schema_baseline (id, sha256) VALUES (1, 'f00d')",
])
def test_the_assistant_never_writes_the_schema_version_or_the_baseline_hash(conn, sql):
    before = (conn.execute("SELECT * FROM schema_version").fetchall(), one(conn, "SELECT sha256 FROM schema_baseline"))
    as_agent(conn)
    assert refusal(conn, sql) == DENY
    assert (conn.execute("SELECT * FROM schema_version").fetchall(), one(conn, "SELECT sha256 FROM schema_baseline")) \
        == before


def test_the_runner_guards_its_tables_only_in_a_company_file(tmp_path):
    master = tmp_path / "master.db"
    database.ensure_master_database(master)
    c = database.get_connection(master)
    try:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' "
                                         "AND name LIKE 'schema_%_agent_denied_%'")}
    finally:
        c.close()
    assert names == set()   # the master has no assistant writer (no origin in its audit_context)


# --- G2: bank lines -----------------------------------------------------------------------------------------------------

def test_the_assistant_never_edits_or_deletes_a_bank_line_a_person_imported(conn):
    _, _, line = staged(conn)   # a person's import
    as_agent(conn)
    assert refusal(conn, "UPDATE bank_statement_line SET description = 'changed' WHERE statement_line_id = ?",
                   (line,)) == BANK
    assert refusal(conn, "DELETE FROM bank_statement_line WHERE statement_line_id = ?", (line,)) == BANK
    assert one(conn, "SELECT description FROM bank_statement_line WHERE statement_line_id = ?", (line,)) is None


def test_the_assistant_edits_and_deletes_its_own_lines_while_in_review(conn):
    _, _, line = staged(conn, mine=True)
    assert refusal(conn, "UPDATE bank_statement_line SET description = 'Fuel', amount_cents = -1200 "
                         "WHERE statement_line_id = ?", (line,)) is None
    assert refusal(conn, "DELETE FROM bank_statement_line WHERE statement_line_id = ?", (line,)) is None


def test_once_a_person_excludes_the_assistants_line_the_assistant_leaves_it(conn):
    _, _, line = staged(conn, mine=True)
    as_human(conn)
    conn.execute("UPDATE bank_statement_line SET status = 'Excluded', excluded_by = 1, excluded_at = ?, "
                 "exclude_reason = 'duplicate' WHERE statement_line_id = ?", (AT, line))
    as_agent(conn)
    assert refusal(conn, "UPDATE bank_statement_line SET description = 'x' WHERE statement_line_id = ?",
                   (line,)) == BANK
    assert refusal(conn, "DELETE FROM bank_statement_line WHERE statement_line_id = ?", (line,)) == BANK


@pytest.mark.parametrize("change", ["recon_id = 1", "posted_by = 3, posted_at = '2026-04-01'"])
def test_reconciling_and_posting_stay_refused_on_its_own_lines(conn, change):
    _, _, line = staged(conn, mine=True)
    assert refusal(conn, f"UPDATE bank_statement_line SET {change} WHERE statement_line_id = ?", (line,)) == REVIEW


LINE_SQL = ("INSERT INTO bank_statement_line (bank_account_id, source, posted_date, amount_cents, fingerprint, origin) "
            "VALUES (?, 'File', '2026-03-15', -500, 'f9', ?)")


def test_only_the_assistants_writer_marks_a_line_as_the_assistants(conn):
    _, _, theirs = staged(conn)
    bank_id = one(conn, "SELECT bank_account_id FROM bank_statement_line WHERE statement_line_id = ?", (theirs,))
    as_human(conn)
    assert refusal(conn, LINE_SQL, (bank_id, "Agent")) == MARK                 # a person never makes one
    assert refusal(conn, "UPDATE bank_statement_line SET origin = 'Agent' WHERE statement_line_id = ?",
                   (theirs,)) == MARK                                           # nor hands one over
    as_agent(conn)
    assert refusal(conn, LINE_SQL, (bank_id, "Import")) == MARK                # the assistant's line says so
    mine = conn.execute(LINE_SQL + " RETURNING statement_line_id", (bank_id, "Agent")).fetchone()[0]
    assert refusal(conn, "UPDATE bank_statement_line SET origin = 'Import' WHERE statement_line_id = ?",
                   (mine,)) == MARK


def bank_request(conn, line, **extra):
    values = dict(document_type="Import batch", record_type="bank_statement_line", record_id=line, amount_cents=1000,
                  created_by=3, chain_json="[]", status="Pending", submitted_by=3, submitted_at=AT,
                  change_json='{"old": {"description": null}, "new": {"description": "Fuel"}}', agent_run_id=1)
    values.update(extra)
    columns = ", ".join(values)
    return conn.execute(f"INSERT INTO approval_request ({columns}) VALUES ({', '.join('?' * len(values))}) "
                        "RETURNING request_id", tuple(values.values())).fetchone()[0]


def test_the_assistant_asks_with_the_old_and_new_values_and_a_person_makes_the_change(conn):
    """The database side of the approved path (G2). The service that applies an approved change is still owed."""
    _, _, line = staged(conn)
    as_agent(conn)
    request_id = bank_request(conn, line)
    assert refusal(conn, "UPDATE approval_request SET change_json = ? WHERE request_id = ?",
                   ('{"old": {}, "new": {"amount_cents": 0}}', request_id)) == LOCKED
    as_human(conn)   # approved: the service makes the change as that person
    conn.execute("UPDATE approval_request SET status = 'Approved', completed_at = ? WHERE request_id = ?",
                 (AT, request_id))
    conn.execute("UPDATE bank_statement_line SET description = 'Fuel' WHERE statement_line_id = ?", (line,))
    row = conn.execute("SELECT origin, user_id FROM audit_log WHERE table_name = 'bank_statement_line' "
                       "AND record_id = ? AND action = 'Update' ORDER BY log_id DESC", (line,)).fetchone()
    assert row[:] == ("Human", 1)
    assert one(conn, "SELECT agent_run_id FROM approval_request WHERE request_id = ?", (request_id,)) == 1


@pytest.mark.parametrize("extra, error", [
    ({"agent_run_id": None}, RUN), ({"agent_run_id": 2}, RUN),
    ({"change_json": None}, "CHECK constraint failed"), ({"change_json": '{"new": {}}'}, "CHECK constraint failed"),
])
def test_an_assistant_bank_request_names_its_run_and_shows_both_values(conn, extra, error):
    _, _, line = staged(conn)
    as_agent(conn)
    with pytest.raises(sqlite3.IntegrityError) as caught:
        bank_request(conn, line, **extra)
    assert error in str(caught.value)


# --- A filed request's change and run are fixed for everyone (owner 2026-12-02 22:00) ---------------------------------------

FIXED = "A filed request's change and run never change; cancel it and file a new one"


@pytest.mark.parametrize("change, params", [
    ("change_json = ?", ('{"old": {"description": null}, "new": {"description": "Rent"}}',)),
    ("change_json = NULL", ()),
    ("agent_run_id = 2", ()),
    ("agent_run_id = NULL", ()),
    ("change_json = NULL, agent_run_id = NULL, status = 'Cancelled', completed_at = '2026-04-01'", ()),
])
def test_a_person_never_changes_a_filed_requests_change_or_run(conn, change, params):
    _, _, line = staged(conn)
    as_agent(conn)
    request_id = bank_request(conn, line)
    as_human(conn)
    before = conn.execute("SELECT change_json, agent_run_id, status FROM approval_request WHERE request_id = ?",
                          (request_id,)).fetchone()
    assert refusal(conn, f"UPDATE approval_request SET {change} WHERE request_id = ?", (*params, request_id)) == FIXED
    assert conn.execute("SELECT change_json, agent_run_id, status FROM approval_request WHERE request_id = ?",
                        (request_id,)).fetchone() == before


def test_a_person_never_adds_a_run_to_a_persons_request(conn):
    _, _, line = staged(conn)
    as_human(conn)
    request_id = bank_request(conn, line, agent_run_id=None, created_by=1, submitted_by=1)
    assert refusal(conn, "UPDATE approval_request SET agent_run_id = 1 WHERE request_id = ?", (request_id,)) == FIXED


@pytest.mark.parametrize("status", ["Approved", "Rejected", "Cancelled"])
def test_a_person_still_decides_or_cancels_a_filed_request(conn, status):
    _, _, line = staged(conn)
    as_agent(conn)
    request_id = bank_request(conn, line)
    as_human(conn)
    assert refusal(conn, "UPDATE approval_request SET status = ?, completed_at = ? WHERE request_id = ?",
                   (status, AT, request_id)) is None
    row = conn.execute("SELECT status, change_json, agent_run_id FROM approval_request WHERE request_id = ?",
                       (request_id,)).fetchone()
    assert row[:] == (status, '{"old": {"description": null}, "new": {"description": "Fuel"}}', 1)


def test_a_new_request_is_still_filed_with_its_change_and_run(conn):
    _, _, line = staged(conn)
    as_agent(conn)
    first = bank_request(conn, line)
    conn.execute("UPDATE approval_request SET status = 'Cancelled', completed_at = ? WHERE request_id = ?",
                 (AT, first))
    second = bank_request(conn, line, change_json='{"old": {"description": null}, "new": {"description": "Rent"}}')
    assert conn.execute("SELECT change_json, agent_run_id FROM approval_request WHERE request_id = ?",
                        (second,)).fetchone()[:] == ('{"old": {"description": null}, "new": {"description": "Rent"}}', 1)
    conn.execute("UPDATE approval_request SET status = 'Cancelled', completed_at = ? WHERE request_id = ?",
                 (AT, second))
    as_human(conn)
    third = bank_request(conn, line, agent_run_id=None, created_by=1, submitted_by=1)
    assert one(conn, "SELECT change_json IS NOT NULL FROM approval_request WHERE request_id = ?", (third,)) == 1


# --- G3: staging -----------------------------------------------------------------------------------------------------------

STAGING = [("staged_line", "stage_line_id"), ("staged_transaction", "stage_id"), ("import_batch", "batch_id")]


def staged_ids(conn, mine):
    batch, stage, _ = staged(conn, mine=mine)
    line = one(conn, "SELECT stage_line_id FROM staged_line WHERE stage_id = ?", (stage,))
    return {"staged_line": line, "staged_transaction": stage, "import_batch": batch}


def test_the_assistant_never_deletes_a_persons_staged_rows(conn):
    ids = staged_ids(conn, mine=False)
    as_agent(conn)
    for table, key in STAGING:
        assert refusal(conn, f"DELETE FROM {table} WHERE {key} = ?", (ids[table],)) == STAGE_DEL, table
        assert one(conn, f"SELECT COUNT(*) FROM {table} WHERE {key} = ?", (ids[table],)) == 1


def test_the_assistant_deletes_its_own_staged_rows(conn):
    ids = staged_ids(conn, mine=True)
    for table, key in STAGING:   # children first
        assert refusal(conn, f"DELETE FROM {table} WHERE {key} = ?", (ids[table],)) is None, table


def test_a_person_still_deletes_any_staged_row(conn):
    ids = staged_ids(conn, mine=True)
    as_human(conn)
    for table, key in STAGING:
        assert refusal(conn, f"DELETE FROM {table} WHERE {key} = ?", (ids[table],)) is None, table


@pytest.mark.parametrize("status", ["Approved", "Posted", "Voided"])
@pytest.mark.parametrize("change", ["status = 'In review'", "status = 'Imported'", "file_name = 'x.csv'"])
def test_the_assistant_never_moves_a_reviewed_batch_back(conn, status, change):
    batch = staged_ids(conn, mine=False)["import_batch"]
    conn.execute("UPDATE import_batch SET status = ? WHERE batch_id = ?", (status, batch))   # a person decided it
    as_agent(conn)
    assert refusal(conn, f"UPDATE import_batch SET {change} WHERE batch_id = ?", (batch,)) == BACK
    assert one(conn, "SELECT status FROM import_batch WHERE batch_id = ?", (batch,)) == status


@pytest.mark.parametrize("status", ["Approved", "Posted", "Rejected"])
def test_the_assistant_never_moves_a_decided_staged_row_back(conn, status):
    stage = staged_ids(conn, mine=False)["staged_transaction"]
    conn.execute("UPDATE staged_transaction SET status = ? WHERE stage_id = ?", (status, stage))
    as_agent(conn)
    assert refusal(conn, "UPDATE staged_transaction SET status = 'Coded' WHERE stage_id = ?", (stage,)) == BACK


def test_a_person_still_moves_a_batch_back_to_review(conn):
    batch = staged_ids(conn, mine=False)["import_batch"]
    conn.execute("UPDATE import_batch SET status = 'Approved' WHERE batch_id = ?", (batch,))
    as_human(conn)
    assert refusal(conn, "UPDATE import_batch SET status = 'In review' WHERE batch_id = ?", (batch,)) is None


@pytest.mark.parametrize("table, sql", [
    ("import_batch", "INSERT INTO import_batch (batch_type, status, origin) VALUES ('Bills', 'Imported', ?)"),
    ("staged_transaction", "INSERT INTO staged_transaction (txn_type, amount_cents, status, origin) "
                           "VALUES ('Bill', 5, 'New', ?)"),
    ("staged_line", "INSERT INTO staged_line (amount_cents, origin) VALUES (5, ?)"),
])
def test_only_the_assistants_writer_marks_a_staged_row(conn, table, sql):
    as_human(conn)
    assert refusal(conn, sql, ("Agent",)) == MARK
    person_row = conn.execute(sql + " RETURNING rowid", ("Human",)).fetchone()[0]
    assert refusal(conn, f"UPDATE {table} SET origin = 'Agent' WHERE rowid = ?", (person_row,)) == MARK
    as_agent(conn)
    assert refusal(conn, sql, ("Human",)) == MARK
    mine = conn.execute(sql + " RETURNING rowid", ("Agent",)).fetchone()[0]
    assert refusal(conn, f"UPDATE {table} SET origin = 'Human' WHERE rowid = ?", (mine,)) == MARK


# --- G4: after the clear ----------------------------------------------------------------------------------------------------

AGENT = SimpleNamespace(user_id=3, now=AT, origin="Agent", agent_run_id=1)
PERSON = SimpleNamespace(user_id=1, now=AT, origin="Human", agent_run_id=None)


def test_after_the_clear_the_assistant_still_cannot_write_controls(conn):
    """The verifier's case: tx.py's own clear, run by the assistant's SQL inside its transaction, then a write."""
    conn.execute("INSERT OR IGNORE INTO company_settings (id, company_name, fiscal_year_start) "
                 "VALUES (1, 'Acme', '01-01')")   # a person's company
    as_agent(conn)
    tx.AuditStamp(AGENT, company=True).end(conn)
    assert conn.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == (None, 1)
    assert refusal(conn, "INSERT INTO payment_term (name, days_due) VALUES ('Net 0', 0)") == DENY
    assert refusal(conn, "UPDATE company_settings SET company_name = 'Renamed' WHERE id = 1") == CONTROLS
    assert one(conn, "SELECT company_name FROM company_settings WHERE id = 1") == "Acme"
    assert one(conn, "SELECT COUNT(*) FROM payment_term WHERE name = 'Net 0'") == 0


@pytest.mark.parametrize("change", [
    "origin = 'Human', agent_run_id = NULL", "agent_run_id = NULL", "agent_run_id = 2", "origin = 'Human'",
    "user_id = 1", "origin = 'Agent', agent_run_id = 2",
])
def test_after_the_clear_the_stamp_never_moves_off_the_run_inside_the_transaction(conn, change):
    as_agent(conn)
    tx.AuditStamp(AGENT, company=True).end(conn)
    assert refusal(conn, f"UPDATE audit_context SET {change} WHERE id = 1") == WHO
    assert refusal(conn, CLEAR) == WHO   # the old whole clear (run id too) is refused now
    assert conn.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == (None, 1)


def test_while_the_assistant_writes_its_run_id_is_never_cleared(conn):
    """tx.py's clear keeps the run id; a clear that empties it too is refused (it would end agent_writer)."""
    as_agent(conn)
    assert refusal(conn, CLEAR) == WHO
    assert refusal(conn, "UPDATE audit_context SET user_id = NULL, terminal_id = NULL, software_version_tag = NULL, "
                         "origin = NULL WHERE id = 1") is None
    assert conn.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == (None, 1)


def contexts(path, tmp_path):
    person = ServiceContext(user_id=1, company_id=1, origin="Human", company_db_path=path,
                            master_db_path=tmp_path / "master.db", now=AT)
    return person, dataclasses.replace(person, origin="Agent", agent_run_id=1)


def test_a_write_after_the_clear_in_a_service_transaction_saves_nothing(fresh_company, tmp_path):
    person, agent = contexts(fresh_company, tmp_path)
    with pytest.raises(SaveFailedError):
        with tx.write_transaction(fresh_company, agent) as c:
            c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
            c.execute("UPDATE audit_context SET user_id = NULL, terminal_id = NULL, software_version_tag = NULL, "
                      "origin = NULL WHERE id = 1")
            c.execute("INSERT INTO payment_term (name, days_due) VALUES ('Net 0', 0)")
    check = database.get_connection(fresh_company)
    try:
        assert one(check, "SELECT COUNT(*) FROM payment_term WHERE name = 'Net 0'") == 0
        assert one(check, "SELECT COUNT(*) FROM merchant_lookup") == 0
    finally:
        check.close()


def test_the_leftover_run_still_guards_a_later_connection_until_a_person_is_stamped(fresh_company, tmp_path):
    person, agent = contexts(fresh_company, tmp_path)
    with tx.write_transaction(fresh_company, agent) as c:
        c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
    raw = database.get_connection(fresh_company)
    try:
        assert raw.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == (None, 1)
        assert refusal(raw, "INSERT INTO payment_term (name, days_due) VALUES ('Net 0', 0)") == DENY
        raw.rollback()
    finally:
        raw.close()
    with tx.write_transaction(fresh_company, person) as c:   # the first change on its connection: a person again
        c.execute("INSERT INTO payment_term (name, days_due) VALUES ('Net 30', 30)")
    check = database.get_connection(fresh_company)
    try:
        assert check.execute("SELECT origin, agent_run_id FROM audit_log WHERE table_name = 'payment_term'"
                             ).fetchone()[:] == ("Human", None)
        assert check.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == (None, None)
    finally:
        check.close()


TX = ROOT / "modules" / "services" / "tx.py"


def _function(tree, name):
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def _is_call(stmt, owner, attr):
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute) and stmt.value.func.attr == attr
            and isinstance(stmt.value.func.value, ast.Name) and stmt.value.func.value.id == owner)


def test_tx_clears_the_stamp_as_the_last_statement_before_commit():
    """G4 static rule: in write_transaction stamp.end(conn) runs once and is followed directly by COMMIT, and
    AuditStamp.end's company branch is one statement: the clear of origin, user, terminal and version (the run stays)."""
    tree = ast.parse(TX.read_text(encoding="utf-8"))
    write = _function(tree, "write_transaction")
    found = []
    for node in ast.walk(write):
        for field in ("body", "orelse", "finalbody"):
            stmts = getattr(node, field, None) or []
            for i, stmt in enumerate(stmts):
                if _is_call(stmt, "stamp", "end"):
                    found.append(stmts[i + 1] if i + 1 < len(stmts) else None)
    assert len(found) == 1
    commit = found[0]
    assert commit is not None and _is_call(commit, "conn", "execute") \
        and [a.value for a in commit.value.args if isinstance(a, ast.Constant)] == ["COMMIT"]

    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "AuditStamp")
    end = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "end")
    branch = next(n for n in end.body if isinstance(n, ast.If))
    assert len(branch.body) == 2 and _is_call(branch.body[0], "conn", "execute") \
        and isinstance(branch.body[1], ast.Return)
    sql = "".join(p.value for p in ast.walk(branch.body[0].value.args[0]) if isinstance(p, ast.Constant))
    set_part = sql.split(" SET ", 1)[1].split(" WHERE ", 1)[0]
    assigned = {part.split("=")[0].strip(): part.split("=")[1].strip() for part in set_part.split(",")}
    assert assigned == {"user_id": "NULL", "terminal_id": "NULL", "software_version_tag": "NULL", "origin": "NULL"}


# --- G5: the stamp's labels ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", ["terminal_id = 'other-pc'", "software_version_tag = '9.9.9'",
                                    "terminal_id = NULL, software_version_tag = NULL"])
def test_while_the_assistant_writes_its_labels_are_locked(conn, change):
    next_transaction(conn, "UPDATE audit_context SET user_id = 3, terminal_id = 'pc-1', software_version_tag = '1.0', "
                           "origin = 'Agent', agent_run_id = 1 WHERE id = 1")
    assert refusal(conn, f"UPDATE audit_context SET {change} WHERE id = 1") == WHO
    assert conn.execute("SELECT terminal_id, software_version_tag FROM audit_context").fetchone()[:] == ("pc-1", "1.0")


def test_a_persons_labels_are_not_locked(conn):
    as_human(conn)
    assert refusal(conn, "UPDATE audit_context SET terminal_id = 'other-pc', software_version_tag = '9' "
                         "WHERE id = 1") is None


# --- G6: entry number burn ----------------------------------------------------------------------------------------------------

STEP_SQL = "UPDATE entry_number_sequence SET last_number = last_number + 1 WHERE id = 1"


def agent_run(conn, run_id):
    next_transaction(conn, "UPDATE audit_context SET user_id = 3, terminal_id = NULL, software_version_tag = NULL, "
                           f"origin = 'Agent', agent_run_id = {run_id} WHERE id = 1")


@pytest.fixture
def counter_only(conn):
    """The counter's everyone-guard (numbers must be used) is dropped in this test's file, so the cap alone is
    probed."""
    conn.execute("DROP TRIGGER entry_number_sequence_step")
    lh.ensure_test_chain_key(conn)
    return conn


def test_one_run_steps_the_counter_at_most_500_times(counter_only):
    conn = counter_only
    agent_run(conn, 1)
    start = one(conn, "SELECT last_number FROM entry_number_sequence")
    for _ in range(500):
        conn.execute(STEP_SQL)
    assert refusal(conn, STEP_SQL) == CAP   # step 501
    assert one(conn, "SELECT last_number FROM entry_number_sequence") == start + 500
    assert one(conn, "SELECT COUNT(*) FROM audit_log WHERE table_name = 'entry_number_sequence' "
                     "AND agent_run_id = 1") == 500
    agent_run(conn, 2)   # a new run starts again from zero
    assert refusal(conn, STEP_SQL) is None
    as_human(conn)   # a person's steps are never capped
    assert refusal(conn, STEP_SQL) is None


def test_the_run_cannot_erase_its_count(counter_only):
    conn = counter_only
    agent_run(conn, 1)
    conn.execute(STEP_SQL)
    assert refusal(conn, "DELETE FROM audit_log WHERE table_name = 'entry_number_sequence'") is not None
    assert refusal(conn, "UPDATE audit_log SET agent_run_id = 9 WHERE table_name = 'entry_number_sequence'") \
        is not None
    assert one(conn, "SELECT COUNT(*) FROM audit_log WHERE table_name = 'entry_number_sequence' "
                     "AND agent_run_id = 1") == 1


def test_a_persons_counter_steps_are_not_logged_as_the_assistants(counter_only):
    conn = counter_only
    as_human(conn)
    conn.execute(STEP_SQL)
    assert one(conn, "SELECT COUNT(*) FROM audit_log WHERE table_name = 'entry_number_sequence'") == 0


# --- a person's work after an assistant run is unchanged -------------------------------------------------------------------

@pytest.fixture
def after_run(world):
    """A company whose last transaction was the assistant's (its run id left in the stamp), and a person who may make
    drafts, change settings and close periods."""
    world.settings("PARENT", require_separate_approver=0)
    with world._company("PARENT") as c:
        periods.seed_years(c, 1, 2026)
        cash, sales = lh.make_account(c, "1100"), lh.make_account(c, "4010")
        from tests.test_schema_area12 import bank
        bank_id = bank(c)[0]
    world.role("PARENT", "ACCT", ["je.create", "ledger.view", "company.settings", "period.close", "period.view"])
    user = world.user("acct")
    world.grant(user, "PARENT", "ACCT")
    person = world.ctx(user, "PARENT")
    agent = world.ctx(user, "PARENT", origin="Agent")
    with tx.write_transaction(person.company_db_path, agent) as c:
        c.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
    look = database.get_readonly_connection(person.company_db_path)   # a read: it changes nothing
    try:
        assert look.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == (None, 1)
    finally:
        look.close()
    return SimpleNamespace(world=world, person=person, cash=cash, sales=sales, bank_id=bank_id)


def test_a_person_still_works_after_an_assistant_run(after_run):
    w, person = after_run.world, after_run.person
    entry_id = ledger.create_entry(person, entry_date="2026-03-15", lines=[
        {"account_id": after_run.cash, "debit_cents": 1000}, {"account_id": after_run.sales, "credit_cents": 1000}])
    with tx.write_transaction(person.company_db_path, person) as c:   # a bank-line import and edit (no service yet)
        line = c.execute("INSERT INTO bank_statement_line (bank_account_id, source, posted_date, amount_cents, "
                         "fingerprint) VALUES (?, 'File', '2026-03-15', -1000, 'p1') RETURNING statement_line_id",
                         (after_run.bank_id,)).fetchone()[0]
    with tx.write_transaction(person.company_db_path, person) as c:
        c.execute("UPDATE bank_statement_line SET description = 'Fuel' WHERE statement_line_id = ?", (line,))
    company_settings.update_setting(person, "date_format", "YYYY-MM-DD")
    january = w.rows("PARENT", "SELECT period_id FROM fiscal_period WHERE start_date = '2026-01-01'")[0]["period_id"]
    periods.close_period(person, january, acknowledge_warnings=True)
    rows = w.rows("PARENT", "SELECT table_name, origin, agent_run_id FROM audit_log WHERE table_name IN "
                            "('journal_entry', 'bank_statement_line', 'company_settings', 'fiscal_period') "
                            "AND log_id > (SELECT MAX(log_id) FROM audit_log WHERE table_name = 'merchant_lookup')")
    assert {r["table_name"] for r in rows} == {"journal_entry", "bank_statement_line", "company_settings",
                                               "fiscal_period"}
    assert {(r["origin"], r["agent_run_id"]) for r in rows} == {("Human", None)}
    assert w.rows("PARENT", "SELECT origin FROM journal_entry WHERE entry_id = ?", (entry_id,))[0]["origin"] == "Human"
