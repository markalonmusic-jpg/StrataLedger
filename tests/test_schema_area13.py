"""Schema pass 2.9, area 13 (close and locks): tables, columns, checks, indexes and the guard triggers.

Schema only (docs/replan_2.9/area_13_close_and_locks.md). The services that use these objects come later.
The three database locks (owner, 2026-12-01 00:20) each show one allowed and one refused case.
"""
import pytest

import modules.database as database
from tests.ledger_helpers import ensure_period, make_account, make_entry, make_reversal, post, rejects
from tests.test_schema_replan import ALL, columns, insert, insert_sql, missing_audit, table_sql

LOCKED_AT = "2026-04-01T09:00:00+00:00"
REASON = "March reviewed and signed off"


@pytest.fixture
def conn(fresh_company):
    connection = database.get_connection(fresh_company)
    yield connection
    connection.close()


def lock(conn, period_id, **values):
    row = {"period_id": period_id, "kind": "Area", "locked_by": 1, "locked_at": LOCKED_AT, "lock_reason": REASON}
    row.update(values)
    return insert(conn, "period_lock", **row)


def unlock(conn, lock_id, reason="Found a missing bill, unlocking"):
    conn.execute("UPDATE period_lock SET unlocked_by = 1, unlocked_at = ?, unlock_reason = ?, "
                 "row_version = row_version + 1 WHERE lock_id = ?", (LOCKED_AT, reason, lock_id))


# --- lock_area ------------------------------------------------------------------------------------------------

def test_lock_area_is_seeded_with_the_eleven_areas(conn):
    rows = conn.execute("SELECT area_code, label FROM lock_area ORDER BY sort_order").fetchall()
    assert [r["label"] for r in rows] == [
        "Billing", "Invoices and credit memos", "Payments received", "Bills and vendor credits", "Bill payments",
        "Payroll", "Inventory and receipts", "Fixed assets and depreciation", "Loans", "Journal entries",
        "Bank and card"]
    assert rejects(conn, *insert_sql("lock_area", area_code="x", label="Payroll", sort_order=12))
    assert not rejects(conn, *insert_sql("lock_area", area_code="new_area", label="A new area", sort_order=12))


# --- period_lock ----------------------------------------------------------------------------------------------

def test_period_lock_replaces_the_old_table(conn):
    assert table_sql(conn, "fiscal_period_lock") is None
    assert table_sql(conn, "period_lock") is not None


def test_an_area_lock_and_an_account_lock_are_accepted(conn):
    period_id = ensure_period(conn, "2026-03-15")
    account = make_account(conn, "1010")
    lock(conn, period_id, area_code="payroll")
    lock(conn, period_id, kind="Account", account_id=account)
    row = conn.execute("SELECT row_version, unlocked_at FROM period_lock WHERE kind = 'Account'").fetchone()
    assert tuple(row) == (1, None)


def test_a_lock_names_exactly_what_its_kind_says(conn):
    period_id = ensure_period(conn, "2026-03-15")
    account = make_account(conn, "1010")
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Area", locked_by=1, locked_at=LOCKED_AT,
                                     lock_reason=REASON))
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Area", area_code="payroll",
                                     account_id=account, locked_by=1, locked_at=LOCKED_AT, lock_reason=REASON))
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Account", area_code="payroll",
                                     locked_by=1, locked_at=LOCKED_AT, lock_reason=REASON))
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Area", area_code="nowhere",
                                     locked_by=1, locked_at=LOCKED_AT, lock_reason=REASON))
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Everything", area_code="payroll",
                                     locked_by=1, locked_at=LOCKED_AT, lock_reason=REASON))
    assert rejects(conn, *insert_sql("period_lock", period_id=9999, kind="Area", area_code="payroll", locked_by=1,
                                     locked_at=LOCKED_AT, lock_reason=REASON))


@pytest.mark.parametrize("reason", [None, "", "   ", "too short", "x" * 1001])
def test_a_lock_needs_a_reason_of_ten_to_a_thousand_characters(conn, reason):
    period_id = ensure_period(conn, "2026-03-15")
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Area", area_code="payroll",
                                     locked_by=1, locked_at=LOCKED_AT, lock_reason=reason))
    assert not rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Area", area_code="payroll",
                                         locked_by=1, locked_at=LOCKED_AT, lock_reason="1234567890"))


def test_only_one_live_lock_per_area_and_per_account(conn):
    period_id = ensure_period(conn, "2026-03-15")
    account = make_account(conn, "1010")
    first = lock(conn, period_id, area_code="payroll")
    lock(conn, period_id, kind="Account", account_id=account)
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Area", area_code="payroll",
                                     locked_by=1, locked_at=LOCKED_AT, lock_reason=REASON))
    assert rejects(conn, *insert_sql("period_lock", period_id=period_id, kind="Account", account_id=account,
                                     locked_by=1, locked_at=LOCKED_AT, lock_reason=REASON))
    unlock(conn, first)
    lock(conn, period_id, area_code="payroll")  # relock inserts a new row; the table is the history
    assert conn.execute("SELECT COUNT(*) FROM period_lock WHERE area_code = 'payroll'").fetchone()[0] == 2


def test_a_lock_is_unlocked_once_and_never_edited_or_deleted(conn):
    period_id = ensure_period(conn, "2026-03-15")
    lock_id = lock(conn, period_id, area_code="payroll")
    assert rejects(conn, "DELETE FROM period_lock WHERE lock_id = ?", (lock_id,))
    assert rejects(conn, "UPDATE period_lock SET lock_reason = 'A different reason' WHERE lock_id = ?", (lock_id,))
    assert rejects(conn, "UPDATE period_lock SET area_code = 'loans' WHERE lock_id = ?", (lock_id,))
    # the three unlock columns must come together, with a reason of 10 or more characters
    assert rejects(conn, "UPDATE period_lock SET unlocked_by = 1, unlocked_at = ?, row_version = 2 WHERE lock_id = ?",
                   (LOCKED_AT, lock_id))
    assert rejects(conn, "UPDATE period_lock SET unlocked_by = 1, unlocked_at = ?, unlock_reason = 'short', "
                         "row_version = 2 WHERE lock_id = ?", (LOCKED_AT, lock_id))
    # the version must go up by one with the unlock
    assert rejects(conn, "UPDATE period_lock SET unlocked_by = 1, unlocked_at = ?, unlock_reason = ? WHERE lock_id = ?",
                   (LOCKED_AT, "Found a missing bill", lock_id))
    unlock(conn, lock_id)
    assert rejects(conn, "UPDATE period_lock SET unlock_reason = 'Changed my mind later' WHERE lock_id = ?", (lock_id,))
    assert rejects(conn, "UPDATE period_lock SET unlocked_at = NULL, unlocked_by = NULL, unlock_reason = NULL, "
                         "row_version = 3 WHERE lock_id = ?", (lock_id,))
    assert rejects(conn, "DELETE FROM period_lock WHERE lock_id = ?", (lock_id,))


# --- fiscal_period, fiscal_year, period_status_history ----------------------------------------------------------

def test_periods_and_years_carry_a_row_version(conn):
    period_id = ensure_period(conn, "2026-03-15")
    assert conn.execute("SELECT row_version FROM fiscal_period WHERE period_id = ?", (period_id,)).fetchone()[0] == 1
    assert "row_version" in columns(conn, "fiscal_year")
    assert rejects(conn, "UPDATE fiscal_period SET row_version = 0 WHERE period_id = ?", (period_id,))


def cutoff(period_id, **values):
    row = {"period_id": period_id, "action": "Special cutoff", "via": "Special cutoff", "user_id": 1,
           "acted_at": LOCKED_AT, "cutoff_date": "2026-03-15", "cutoff_reason_id": 7,
           "cutoff_reason_label": "Sale of business", "cutoff_note": "Closing on the sale date"}
    row.update(values)
    return insert_sql("period_status_history", **row)


def test_a_special_cutoff_is_recorded_with_its_date_reason_and_note(conn):
    period_id = ensure_period(conn, "2026-03-15")
    assert not rejects(conn, *cutoff(period_id))
    assert rejects(conn, *cutoff(period_id, cutoff_date=None))
    assert rejects(conn, *cutoff(period_id, cutoff_reason_id=None))
    assert rejects(conn, *cutoff(period_id, cutoff_reason_label="  "))
    assert rejects(conn, *cutoff(period_id, cutoff_note=""))
    assert rejects(conn, *cutoff(period_id, cutoff_date="2026-04-15"))  # outside the linked period
    assert rejects(conn, *cutoff(period_id, via="Period close"))
    assert rejects(conn, "UPDATE period_status_history SET cutoff_note = 'edited later'")
    assert rejects(conn, "DELETE FROM period_status_history")


def test_cutoff_fields_belong_to_a_special_cutoff_only(conn):
    period_id = ensure_period(conn, "2026-03-15")
    assert not rejects(conn, *insert_sql("period_status_history", period_id=period_id, action="Close",
                                         via="Period close", reason="Warnings acknowledged", user_id=1,
                                         acted_at=LOCKED_AT))
    assert rejects(conn, *insert_sql("period_status_history", period_id=period_id, action="Close", via="Period close",
                                     user_id=1, acted_at=LOCKED_AT, cutoff_note="not a cutoff"))


# --- close_step, period_close_check, templates ------------------------------------------------------------------

def test_the_six_close_steps_are_seeded_as_system_steps(conn):
    rows = conn.execute("SELECT name, is_system FROM close_step ORDER BY sort_order").fetchall()
    assert [r["name"] for r in rows] == ["Costs", "PM estimates to complete", "WIP", "Reconciliations", "Review",
                                         "Close"]
    assert all(r["is_system"] == 1 for r in rows)
    assert rejects(conn, *insert_sql("close_step", step_code="costs2", name="Costs", sort_order=9, is_system=0))


def test_the_built_checks_each_have_a_step_and_a_system_task(conn):
    checks = {r["check_code"]: (r["mode"], r["step_code"]) for r in
              conn.execute("SELECT check_code, mode, step_code FROM period_close_check")}
    assert set(checks) == {"draft_entries", "earlier_period_open", "pending_approvals", "control_overrides",
                           "ledger_integrity", "clearing_open_items", "period_balance_tie_out"}
    assert {mode for mode, _ in checks.values()} == {"warn"}
    assert checks["ledger_integrity"][1] == "close" and checks["clearing_open_items"][1] == "reconciliations"
    tasks = conn.execute("SELECT check_code, kind FROM close_task_template").fetchall()
    assert sorted(r["check_code"] for r in tasks) == sorted(checks)
    assert {r["kind"] for r in tasks} == {"System"}
    assert rejects(conn, "INSERT INTO period_close_check (check_code, step_code, name) VALUES ('made_up', 'close', 'x')")
    assert rejects(conn, "INSERT INTO period_close_check (check_code, step_code, name) "
                         "VALUES ('wip_current', 'wip', 'WIP current')")  # ships with the WIP service
    assert rejects(conn, "UPDATE period_close_check SET step_code = 'nowhere' WHERE check_code = 'draft_entries'")


def template(**values):
    row = {"kind": "Custom", "name": "Review fuel cards", "step_code": "review"}
    row.update(values)
    return insert_sql("close_task_template", **row)


def test_template_tasks_are_system_or_custom(conn):
    assert not rejects(conn, *template())
    assert rejects(conn, *template(kind="System"))  # a System task names its check
    assert rejects(conn, *template(check_code="draft_entries"))  # a Custom task has none
    assert rejects(conn, *template(kind="System", check_code="draft_entries", name="Again"))  # one task per check
    assert rejects(conn, *template(kind="Other"))
    assert rejects(conn, *template(name="  "))
    assert rejects(conn, *template(name="x" * 201))
    assert rejects(conn, *template(step_code="nowhere"))
    assert rejects(conn, *template(needs_attachment=1, kind="System", check_code="ledger_integrity"))
    assert not rejects(conn, *template(name="With a file", needs_attachment=1))


def test_template_owner_is_a_person_or_a_role_never_both(conn):
    assert not rejects(conn, *template(name="By person", owner_user_id=3))
    assert not rejects(conn, *template(name="By role", owner_role_code="Admin"))
    assert rejects(conn, *template(name="Both", owner_user_id=3, owner_role_code="Admin"))
    assert rejects(conn, *template(name="Bad role", owner_role_code="no_such_role"))


@pytest.mark.parametrize("due_type, due_n, ok", [
    (None, None, True), ("business_day", 1, True), ("business_day", 23, True), ("business_day", 24, False),
    ("business_day", 0, False), ("fixed_day", 31, True), ("fixed_day", 32, False), ("fixed_day", 1, True),
    ("business_day", None, False), (None, 5, False), ("weekly", 2, False)])
def test_due_rules_are_ranged(conn, due_type, due_n, ok):
    assert rejects(conn, *template(due_type=due_type, due_n=due_n)) is (not ok)
    period_id = ensure_period(conn, "2026-03-15")
    assert rejects(conn, *insert_sql("close_task", period_id=period_id, kind="Custom", name="x", step_code="close",
                                     due_type=due_type, due_n=due_n)) is (not ok)


def test_template_dependencies_have_no_self_edge_and_no_repeats(conn):
    first, second = insert(conn, "close_task_template", kind="Custom", name="A", step_code="costs"), \
        insert(conn, "close_task_template", kind="Custom", name="B", step_code="costs")
    insert(conn, "close_task_template_dependency", task_id=second, depends_on_task_id=first, is_builtin=1)
    assert rejects(conn, *insert_sql("close_task_template_dependency", task_id=first, depends_on_task_id=first))
    assert rejects(conn, *insert_sql("close_task_template_dependency", task_id=second, depends_on_task_id=first))
    assert rejects(conn, *insert_sql("close_task_template_dependency", task_id=second, depends_on_task_id=999))


# --- close_task -------------------------------------------------------------------------------------------------

def task(period_id, **values):
    row = {"period_id": period_id, "kind": "Custom", "name": "Check petty cash", "step_code": "review"}
    row.update(values)
    return insert_sql("close_task", **row)


def test_a_task_is_done_or_skipped_with_who_and_when(conn):
    period_id = ensure_period(conn, "2026-03-15")
    open_id = insert(conn, "close_task", **dict(zip(("period_id", "kind", "name", "step_code"),
                                                  (period_id, "Custom", "Open one", "review"))))
    assert conn.execute("SELECT status, row_version FROM close_task WHERE task_id = ?", (open_id,)).fetchone()[:] == ("Open", 1)
    assert not rejects(conn, *task(period_id, name="Done", status="Done", done_by=1, done_at=LOCKED_AT))
    assert rejects(conn, *task(period_id, name="Done, no one", status="Done"))
    assert rejects(conn, *task(period_id, name="Open with a done record", done_by=1, done_at=LOCKED_AT))
    assert rejects(conn, *task(period_id, name="Half a record", status="Done", done_by=1))
    assert not rejects(conn, *task(period_id, name="Skipped", status="Skipped", skip_reason="Not needed this month",
                                   skipped_by=1, skipped_at=LOCKED_AT))
    assert rejects(conn, *task(period_id, name="Skipped, no reason", status="Skipped", skipped_by=1,
                               skipped_at=LOCKED_AT))
    assert rejects(conn, *task(period_id, name="Open with a skip record", skip_reason="Not needed", skipped_by=1,
                               skipped_at=LOCKED_AT))
    assert rejects(conn, *task(period_id, name="Late", status="Late"))
    assert rejects(conn, *task(period_id, name="Blank reason", status="Skipped", skip_reason="  ", skipped_by=1,
                               skipped_at=LOCKED_AT))


def test_a_system_task_cannot_be_skipped_and_names_its_check(conn):
    period_id = ensure_period(conn, "2026-03-15")
    system = dict(kind="System", check_code="draft_entries", name="Draft entries", step_code="review")
    assert rejects(conn, *task(period_id, **system, status="Skipped", skip_reason="Not needed", skipped_by=1,
                               skipped_at=LOCKED_AT))
    assert rejects(conn, *task(period_id, kind="System", name="No check"))
    assert not rejects(conn, *task(period_id, **system))
    assert rejects(conn, *task(period_id, **system))  # one task per check per period


def test_a_period_gets_each_template_task_once(conn):
    period_id, other = ensure_period(conn, "2026-03-15"), ensure_period(conn, "2026-04-15")
    template_id = insert(conn, "close_task_template", kind="Custom", name="Template", step_code="costs")
    assert not rejects(conn, *task(period_id, template_task_id=template_id))
    assert rejects(conn, *task(period_id, template_task_id=template_id, name="Again"))
    assert not rejects(conn, *task(other, template_task_id=template_id))
    assert not rejects(conn, *task(period_id, name="This period only 1"))
    assert not rejects(conn, *task(period_id, name="This period only 2"))


def test_the_old_close_task_columns_are_gone(conn):
    names = set(columns(conn, "close_task"))
    assert not names & {"title", "assignee_user_id", "due_date", "is_blocking", "completed_by", "completed_at", "area"}
    assert {"template_task_id", "kind", "check_code", "step_code", "area_code", "done_by", "skip_reason",
            "row_version"} <= names


def test_close_task_dependencies_carry_a_builtin_flag(conn):
    period_id = ensure_period(conn, "2026-03-15")
    first = insert(conn, "close_task", period_id=period_id, kind="Custom", name="A", step_code="costs")
    second = insert(conn, "close_task", period_id=period_id, kind="Custom", name="B", step_code="costs")
    insert(conn, "close_task_dependency", task_id=second, depends_on_task_id=first)
    assert conn.execute("SELECT is_builtin FROM close_task_dependency").fetchone()[0] == 0
    assert rejects(conn, *insert_sql("close_task_dependency", task_id=first, depends_on_task_id=first))
    assert rejects(conn, *insert_sql("close_task_dependency", task_id=first, depends_on_task_id=second, is_builtin=2))


# --- company_settings and company_holiday -----------------------------------------------------------------------

def settings(conn):
    conn.execute("INSERT INTO company_settings (id, company_name, fiscal_year_start) VALUES (1, 'Co', '01-01')")


def test_company_calendar_and_control_settings(conn):
    settings(conn)
    row = conn.execute("SELECT tasks_wait_for_dependencies, close_target_bd, work_week FROM company_settings "
                       "WHERE id = 1").fetchone()
    assert tuple(row) == (0, None, "1111100")
    assert not rejects(conn, "UPDATE company_settings SET tasks_wait_for_dependencies = 1, close_target_bd = 5, "
                             "work_week = '1111110' WHERE id = 1")
    for sql in ("UPDATE company_settings SET tasks_wait_for_dependencies = 2 WHERE id = 1",
                "UPDATE company_settings SET close_target_bd = 0 WHERE id = 1",
                "UPDATE company_settings SET close_target_bd = 24 WHERE id = 1",
                "UPDATE company_settings SET work_week = '11111' WHERE id = 1",
                "UPDATE company_settings SET work_week = '11111200' WHERE id = 1",
                "UPDATE company_settings SET work_week = '111110x' WHERE id = 1",
                "UPDATE company_settings SET work_week = NULL WHERE id = 1"):
        assert rejects(conn, sql), sql


def test_company_holidays_are_unique_dates(conn):
    insert(conn, "company_holiday", holiday_date="2026-12-25", name="Christmas Day")
    assert rejects(conn, *insert_sql("company_holiday", holiday_date="2026-12-25", name="Again"))
    assert rejects(conn, *insert_sql("company_holiday", holiday_date="25/12/2026", name="Wrong format"))
    assert rejects(conn, *insert_sql("company_holiday", holiday_date="2026-12-26", name=" "))


# --- period_close_snapshot --------------------------------------------------------------------------------------

def close_event(conn, period_id):
    return insert(conn, "period_status_history", period_id=period_id, action="Close", via="Period close", user_id=1,
                  acted_at=LOCKED_AT)


def snapshot(period_id, event_id, **values):
    row = {"period_id": period_id, "close_event_id": event_id, "closed_at": LOCKED_AT, "closed_by": 1,
           "as_of_date": "2026-03-31", "basis": "pre_adjustment", "ending_cash_cents": 125000,
           "net_income_cents": 40000, "total_assets_cents": 500000, "total_liabilities_cents": 200000,
           "total_equity_cents": 300000, "through_entry_number": 42}
    row.update(values)
    return insert_sql("period_close_snapshot", **row)


def test_a_snapshot_must_balance_and_is_insert_only(conn):
    period_id = ensure_period(conn, "2026-03-15")
    event = close_event(conn, period_id)
    assert rejects(conn, *snapshot(period_id, event, total_equity_cents=300001))
    assert rejects(conn, *snapshot(period_id, event, basis="cash"))
    assert rejects(conn, *snapshot(period_id, event, net_income_cents=1.5))
    assert rejects(conn, *snapshot(period_id, event, as_of_date="03/31/2026"))
    assert rejects(conn, *snapshot(period_id, 9999))
    assert not rejects(conn, *snapshot(period_id, event))
    assert rejects(conn, *snapshot(period_id, event))  # one snapshot per close event
    assert rejects(conn, "UPDATE period_close_snapshot SET net_income_cents = 1")
    assert rejects(conn, "DELETE FROM period_close_snapshot")
    second = close_event(conn, period_id)  # a re-close after a reopen saves a new one; the first stays
    assert not rejects(conn, *snapshot(period_id, second, net_income_cents=45000))
    assert conn.execute("SELECT COUNT(*) FROM period_close_snapshot").fetchone()[0] == 2


# --- ledger_period_balance --------------------------------------------------------------------------------------

UPSERT = ("INSERT INTO ledger_period_balance (period_id, account_id, entity_id, project_id, cost_code_id, "
          "dimension_set_id, debit_cents, credit_cents, line_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1) "
          "ON CONFLICT (period_id, account_id, COALESCE(entity_id, 0), COALESCE(project_id, 0), "
          "COALESCE(cost_code_id, 0), COALESCE(dimension_set_id, 0)) DO UPDATE SET "
          "debit_cents = debit_cents + excluded.debit_cents, credit_cents = credit_cents + excluded.credit_cents, "
          "line_count = line_count + 1")


def test_the_period_balance_summary_has_one_row_per_key_even_with_empty_keys(conn):
    period_id = ensure_period(conn, "2026-03-15")
    account = make_account(conn, "1010")
    conn.execute(UPSERT, (period_id, account, None, None, None, None, 1000, 0))
    conn.execute(UPSERT, (period_id, account, None, None, None, None, 500, 0))
    conn.execute(UPSERT, (period_id, account, None, None, None, 7, 0, 300))
    rows = conn.execute("SELECT dimension_set_id, debit_cents, credit_cents, line_count FROM ledger_period_balance "
                        "ORDER BY dimension_set_id IS NOT NULL").fetchall()
    assert [tuple(r) for r in rows] == [(None, 1500, 0, 2), (7, 0, 300, 1)]
    assert rejects(conn, *insert_sql("ledger_period_balance", period_id=period_id, account_id=account))  # same key
    assert rejects(conn, *insert_sql("ledger_period_balance", period_id=period_id, account_id=account,
                                     dimension_set_id=8, debit_cents=-1))
    assert rejects(conn, *insert_sql("ledger_period_balance", period_id=period_id, account_id=account,
                                     dimension_set_id=9, credit_cents=1.5))
    assert rejects(conn, *insert_sql("ledger_period_balance", period_id=period_id, account_id=9999))


def test_the_period_balance_summary_is_derived_and_not_audited(conn):
    assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' "
                                       "AND tbl_name = 'ledger_period_balance' AND name NOT LIKE '%agent_denied%'")] == []
    index = conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'idx_journal_entry_period_posted'").fetchone()
    assert index is not None


# --- audit coverage ---------------------------------------------------------------------------------------------

def test_every_new_or_changed_table_is_audited(conn):
    audited = {"period_lock": ALL, "lock_area": ALL, "close_step": ALL, "period_close_check": ALL,
               "close_task_template": ALL, "close_task_template_dependency": ALL, "close_task": ALL,
               "close_task_dependency": ALL, "company_holiday": ALL, "period_close_snapshot": ("insert",),
               "fiscal_period": ALL, "fiscal_year": ("insert",), "company_settings": ("insert",)}
    missing = missing_audit(conn, audited)
    # the older fiscal_year and company_settings triggers list only some columns; only the new ones are checked
    missing = [m for m in missing if not m.startswith(("audit_fiscal_year_insert", "audit_company_settings_insert"))
               or any(c in m for c in ("row_version", "tasks_wait_for_dependencies", "close_target_bd", "work_week"))]
    assert missing == []


def test_a_lock_change_writes_audit_rows(conn):
    conn.execute("UPDATE audit_context SET user_id = 1, terminal_id = 'test' WHERE id = 1")
    period_id = ensure_period(conn, "2026-03-15")
    lock_id = lock(conn, period_id, area_code="payroll")
    unlock(conn, lock_id)
    rows = conn.execute("SELECT action FROM audit_log WHERE table_name = 'period_lock' AND record_id = ? "
                        "ORDER BY log_id", (lock_id,)).fetchall()
    assert [r["action"] for r in rows] == ["Insert", "Update"]


# --- the database locks (owner 2026-12-01 00:20) ----------------------------------------------------------------

def entry(conn, date="2026-03-15", **columns):
    return make_entry(conn, [(1000, 0), (0, 1000)], entry_date=date, **columns)


def post_error(conn, entry_id):
    """The error text if posting is refused, else None (and the entry stays posted)."""
    try:
        post(conn, entry_id)
    except Exception as error:  # the helper's own transaction rolls back
        return str(error)
    return None


def test_a_post_into_a_locked_area_is_refused_and_allowed_after_unlock(conn):
    period_id = ensure_period(conn, "2026-03-15")
    lock_id = lock(conn, period_id, area_code="invoices_credit_memos")
    refused = entry(conn, source="Invoice", lock_area_code="invoices_credit_memos")
    assert "area is locked" in post_error(conn, refused)
    assert conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (refused,)).fetchone()[0] == 0
    unlock(conn, lock_id)
    assert post_error(conn, refused) is None
    assert conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (refused,)).fetchone()[0] == 1


def test_an_imported_entry_into_a_locked_payroll_area_is_refused_and_posts_in_an_open_area(conn):
    period_id = ensure_period(conn, "2026-03-15")
    lock(conn, period_id, area_code="payroll")
    imported = entry(conn, source="Import", origin="Import", lock_area_code="payroll")
    assert "area is locked" in post_error(conn, imported)
    conn.execute("UPDATE journal_entry SET lock_area_code = 'journal_entries' WHERE entry_id = ?", (imported,))
    assert post_error(conn, imported) is None


def test_an_entry_with_no_area_is_refused_but_saves_as_a_draft(conn):
    period_id = ensure_period(conn, "2026-03-15")
    lock(conn, period_id, area_code="payroll")
    entry_id = entry(conn, lock_area_code=None)
    assert "no area" in post_error(conn, entry_id)
    assert conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (entry_id,)).fetchone()[0] == 0
    assert rejects(conn, "UPDATE journal_entry SET lock_area_code = 'nowhere' WHERE entry_id = ?", (entry_id,))


def test_the_area_is_frozen_once_posted(conn):
    entry_id = entry(conn)
    assert post_error(conn, entry_id) is None
    assert rejects(conn, "UPDATE journal_entry SET lock_area_code = 'payroll' WHERE entry_id = ?", (entry_id,))


@pytest.mark.parametrize("area", [r[0] for r in [("billing",), ("invoices_credit_memos",), ("payments_received",),
                                                 ("bills_vendor_credits",), ("bill_payments",), ("payroll",),
                                                 ("inventory_receipts",), ("fixed_assets_depreciation",),
                                                 ("loans",), ("journal_entries",), ("bank_and_card",)]])
def test_an_entry_is_locked_by_its_own_area_only(conn, area):
    period_id = ensure_period(conn, "2026-03-15")
    other = "loans" if area != "loans" else "payroll"
    lock(conn, period_id, area_code=other)
    assert post_error(conn, entry(conn, lock_area_code=area)) is None  # another area's lock does not matter
    lock(conn, period_id, area_code=area)
    assert "area is locked" in post_error(conn, entry(conn, lock_area_code=area))


def test_a_lock_in_another_period_does_not_stop_a_post(conn):
    ensure_period(conn, "2026-03-15")
    april = ensure_period(conn, "2026-04-15")
    lock(conn, april, area_code="journal_entries")
    assert post_error(conn, entry(conn, "2026-03-15")) is None
    assert "area is locked" in post_error(conn, entry(conn, "2026-04-15"))


def test_a_post_on_or_before_the_books_closed_through_date_is_refused(conn):
    ensure_period(conn, "2026-03-15")
    ensure_period(conn, "2026-04-15")
    settings(conn)
    conn.execute("UPDATE company_settings SET books_closed_through = '2026-03-15' WHERE id = 1")
    early, edge, later = entry(conn, "2026-03-14"), entry(conn, "2026-03-15"), entry(conn, "2026-03-16")
    assert "books-closed-through" in post_error(conn, early)
    assert "books-closed-through" in post_error(conn, edge)
    assert post_error(conn, later) is None  # the rest of the month stays open after a Special cutoff


def test_a_post_to_an_inactive_account_is_refused_and_allowed_when_active(conn):
    entry_id = entry(conn)
    account = conn.execute("SELECT account_id FROM journal_line WHERE entry_id = ? LIMIT 1", (entry_id,)).fetchone()[0]
    conn.execute("UPDATE account SET is_active = 0 WHERE account_id = ?", (account,))
    assert "inactive account" in post_error(conn, entry_id)
    assert conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (entry_id,)).fetchone()[0] == 0
    conn.execute("UPDATE account SET is_active = 1 WHERE account_id = ?", (account,))
    assert post_error(conn, entry_id) is None


def test_a_draft_can_be_saved_on_a_locked_area_or_inactive_account(conn):
    period_id = ensure_period(conn, "2026-03-15")
    lock(conn, period_id, area_code="journal_entries")
    entry_id = entry(conn)
    account = conn.execute("SELECT account_id FROM journal_line WHERE entry_id = ? LIMIT 1", (entry_id,)).fetchone()[0]
    conn.execute("UPDATE account SET is_active = 0 WHERE account_id = ?", (account,))
    assert conn.execute("SELECT is_posted FROM journal_entry WHERE entry_id = ?", (entry_id,)).fetchone()[0] == 0


def test_a_reversal_to_an_inactive_account_is_refused_too(conn):
    original = entry(conn)
    assert post_error(conn, original) is None
    account = conn.execute("SELECT account_id FROM journal_line WHERE entry_id = ? LIMIT 1", (original,)).fetchone()[0]
    conn.execute("UPDATE account SET is_active = 0 WHERE account_id = ?", (account,))
    reversal = make_reversal(conn, original, "Void")
    assert "inactive account" in post_error(conn, reversal)
    conn.execute("UPDATE account SET is_active = 1 WHERE account_id = ?", (account,))
    assert post_error(conn, reversal) is None


def test_a_reversal_is_locked_by_its_originals_area(conn):
    march = ensure_period(conn, "2026-03-15")
    original = entry(conn, lock_area_code="bills_vendor_credits")
    assert post_error(conn, original) is None
    reversal = make_reversal(conn, original, "Void")
    assert conn.execute("SELECT lock_area_code FROM journal_entry WHERE entry_id = ?", (reversal,)).fetchone()[0]         == "bills_vendor_credits"
    lock(conn, march, area_code="bills_vendor_credits")
    assert "area is locked" in post_error(conn, reversal)


def line_accounts(conn, entry_id):
    return [r[0] for r in conn.execute("SELECT account_id FROM journal_line WHERE entry_id = ? ORDER BY line_id",
                                       (entry_id,))]


def test_a_post_to_an_account_locked_for_the_period_is_refused(conn):
    march = ensure_period(conn, "2026-03-15")
    ensure_period(conn, "2026-04-15")
    locked_entry, other_entry = entry(conn), entry(conn)
    locked_account = line_accounts(conn, locked_entry)[0]
    lock_id = lock(conn, march, kind="Account", account_id=locked_account)
    assert "account locked" in post_error(conn, locked_entry)  # one line on the locked account is enough
    assert post_error(conn, other_entry) is None  # an unrelated account passes
    unlock(conn, lock_id)
    assert post_error(conn, locked_entry) is None


def test_an_account_lock_holds_only_for_its_own_period(conn):
    march = ensure_period(conn, "2026-03-15")
    april_entry = entry(conn, "2026-04-15")
    account = line_accounts(conn, april_entry)[0]
    lock(conn, march, kind="Account", account_id=account)
    assert post_error(conn, april_entry) is None
