"""Owner 2026-12-02, decisions v175 (after 2eb545f).

1. A journal line is never replaced, by anyone: an insert onto an existing line id (INSERT OR REPLACE would delete a
   posted line without the posted-line locks firing), or an UPDATE OR REPLACE moving a line onto one, is refused.
   The journal_entry approach of ae25bcb. A person's normal line writes are unchanged.
2. The assistant's writer never inserts, updates or deletes a fiscal_year or an approval_step (replace forms
   included); people keep their service paths (periods.py, approvals.py, companies.py).
"""
import pytest

from tests.ledger_helpers import post
from tests.test_schema_ai_guards import AT, as_agent, as_human, conn, entry, refusal  # noqa: F401 (conn: the fixture)
from tests.test_schema_ai_second_wall import CONTROLS, LINE_REPLACE, first_line, line_sql, lines_of
from tests.test_schema_replan import insert

POSTED = "Posted journal entries cannot be changed"


# --- 1. no journal line is replaced ------------------------------------------------------------------------------------

@pytest.fixture
def ledger(conn):
    """A person's posted entry and a person's draft, written with a person's stamp."""
    as_human(conn)
    posted = entry(conn, origin="Human")
    post(conn, posted)
    return posted, entry(conn, origin="Human")


def replace_into(entry_id, line_id):
    sql, params = line_sql(entry_id, line_id=line_id)
    return sql.replace("INSERT INTO", "INSERT OR REPLACE INTO"), params


def test_a_replace_never_deletes_a_posted_line(conn, ledger):
    """The gap: INSERT OR REPLACE onto a posted line's id, aimed at a draft, removed the posted line."""
    posted, draft = ledger
    before = lines_of(conn, posted)
    assert refusal(conn, *replace_into(draft, first_line(conn, posted))) == LINE_REPLACE
    assert lines_of(conn, posted) == before


def test_no_writer_needed_the_guard_holds_with_an_empty_stamp(conn, ledger):
    posted, draft = ledger
    conn.execute("UPDATE audit_context SET user_id = NULL, origin = NULL WHERE id = 1")
    assert refusal(conn, *replace_into(draft, first_line(conn, posted))) == LINE_REPLACE


@pytest.mark.parametrize("target", ["posted", "draft"])
def test_an_insert_onto_an_existing_line_id_is_refused(conn, ledger, target):
    posted, draft = ledger
    victim = posted if target == "posted" else draft
    before = lines_of(conn, victim)
    for sql in (line_sql(draft, line_id=first_line(conn, victim)), replace_into(draft, first_line(conn, victim))):
        assert refusal(conn, *sql) == LINE_REPLACE
    assert lines_of(conn, victim) == before


@pytest.mark.parametrize("target", ["posted", "draft"])
def test_an_update_never_moves_a_line_onto_another(conn, ledger, target):
    posted, draft = ledger
    victim = posted if target == "posted" else draft
    mover = conn.execute(*line_sql(draft)).lastrowid    # a second draft line, never the victim itself
    before = lines_of(conn, victim)
    assert refusal(conn, "UPDATE OR REPLACE journal_line SET line_id = ? WHERE line_id = ?",
                   (first_line(conn, victim), mover)) == LINE_REPLACE
    assert lines_of(conn, victim) == before


def test_a_person_still_writes_draft_lines(conn, ledger):
    _, draft = ledger
    added = conn.execute(*line_sql(draft)).lastrowid               # a new line takes a new id
    assert refusal(conn, "UPDATE journal_line SET debit_cents = 900 WHERE line_id = ?", (added,)) is None
    assert refusal(conn, "UPDATE journal_line SET line_id = ? WHERE line_id = ?", (added + 1000, added)) is None
    assert refusal(conn, "DELETE FROM journal_line WHERE line_id = ?", (added + 1000,)) is None


def test_a_posted_line_is_still_locked_by_its_own_guard(conn, ledger):
    posted, _ = ledger
    assert refusal(conn, "UPDATE journal_line SET memo = 'x' WHERE line_id = ?", (first_line(conn, posted),)) == POSTED


# --- 2. fiscal years and approval steps ---------------------------------------------------------------------------------

def year_and_step(conn):
    as_human(conn)
    year_id = insert(conn, "fiscal_year", name="FY2030", start_date="2030-01-01", end_date="2030-12-31")
    policy_id = insert(conn, "approval_policy", name="Bills", document_type="Bill")
    role = conn.execute("SELECT role_code FROM role ORDER BY role_code LIMIT 1").fetchone()[0]
    step_id = insert(conn, "approval_step", policy_id=policy_id, step_no=1, role_code=role)
    return {
        "fiscal_year": {
            "insert": ("INSERT INTO fiscal_year (name, start_date, end_date) VALUES ('FY2031', '2031-01-01', "
                       "'2031-12-31')", ()),
            "update": ("UPDATE fiscal_year SET is_year_closed = 1, closed_at = ?, closed_by = 1 WHERE year_id = ?",
                       (AT, year_id)),   # periods.py's year close
            "reopen": ("UPDATE fiscal_year SET is_year_closed = 0, closed_at = NULL, closed_by = NULL "
                       "WHERE year_id = ?", (year_id,)),
            "delete": ("DELETE FROM fiscal_year WHERE year_id = ?", (year_id,)),
            "replace": ("INSERT OR REPLACE INTO fiscal_year (year_id, name, start_date, end_date) "
                        "VALUES (?, 'Other', '2030-01-01', '2030-12-31')", (year_id,)),
        },
        "approval_step": {
            "insert": ("INSERT INTO approval_step (policy_id, step_no, role_code) VALUES (?, 2, ?)", (policy_id, role)),
            "update": ("UPDATE approval_step SET required_count = 2 WHERE step_id = ?", (step_id,)),
            "delete": ("DELETE FROM approval_step WHERE step_id = ?", (step_id,)),
            "replace": ("INSERT OR REPLACE INTO approval_step (policy_id, step_no, role_code) VALUES (?, 1, ?)",
                        (policy_id, role)),   # onto the same policy, step and role
        },
    }


@pytest.mark.parametrize("action", ["insert", "update", "delete", "replace"])
@pytest.mark.parametrize("table", ["fiscal_year", "approval_step"])
def test_the_assistant_never_changes_fiscal_years_or_approval_steps(conn, table, action):
    sql = year_and_step(conn)[table][action]
    before = conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
    as_agent(conn)
    assert refusal(conn, *sql) == CONTROLS
    assert conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() == before


@pytest.mark.parametrize("table, steps", [
    ("fiscal_year", ["insert"]), ("fiscal_year", ["update", "reopen"]),   # periods.py: new year, year close, reopen
    ("approval_step", ["insert"]),                                        # approvals.py and companies.py
])
def test_a_person_keeps_the_service_paths(conn, table, steps):
    rows = year_and_step(conn)[table]
    for step in steps:
        assert refusal(conn, *rows[step]) is None
