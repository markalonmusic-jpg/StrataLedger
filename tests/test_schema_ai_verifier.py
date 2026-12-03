"""The verifier's findings on 579beba (owner 2026-12-02 09:10), all from rules already decided.

1. A journal entry is never replaced (INSERT OR REPLACE, UPDATE OR REPLACE) on any of its unique keys: a replace would
   relabel an entry's origin or turn a posted entry back into a draft without the guards firing.
2. Under the assistant's writer (audit_context.origin 'Agent') an entry is made and posted only with origin 'Agent';
   a person's entry, or a payment's, never posts under it.
3. The assistant's writer never changes the AI settings, roles, role permissions, approval limits or a user's scope.
4. The assistant never pays or approves: no pay run line or payment application, and no change to an approval
   decision or a statement-line match.
5. ai_usage is insert-only, replace writes included.
6. A model price changes in place, so the old price stays in the audit log.
7. Vendor bill lines are invoice_line rows of a Bill, with the 4-decimal unit price.
"""
import json
import sqlite3

import pytest

from tests.ledger_helpers import ensure_period, make_account, make_contact, make_invoice, make_reversal, post
from tests.test_roles_schema import make_project
from tests.test_schema_ai_guards import (AT, BANK, OFF, OVER, PAYS, APPROVES, auto_post_error, as_agent, as_human,
                                         approval_sql, conn, control, entry, is_posted, matched, refusal)  # noqa: F401 (conn: the fixture)
from tests.test_schema_area12 import bank
from tests.test_schema_replan import insert, insert_sql, make_payment

REPLACE = "A journal entry cannot replace another entry; post a reversing entry"
OWN = "The assistant makes and posts only its own entries"
PERMS = "The assistant never changes AI settings, roles or permissions"
USAGE = "AI usage rows are never changed"
PRICE = "A model price cannot replace another; change the price in place"



def as_person(conn):
    as_human(conn)


def origin_of(conn, entry_id):
    return conn.execute("SELECT origin FROM journal_entry WHERE entry_id = ?", (entry_id,)).fetchone()[0]


def replace_sql(entry_id, origin):
    """The verifier's write: the same entry id written again with another origin (and, by default, as a draft)."""
    return ("INSERT OR REPLACE INTO journal_entry (entry_id, entry_date, period_id, created_by, origin, lock_area_code) "
            "SELECT entry_id, entry_date, period_id, created_by, ?, lock_area_code FROM journal_entry "
            "WHERE entry_id = ?", (origin, entry_id))


# --- 1. no replace of a journal entry --------------------------------------------------------------------------------

@pytest.mark.parametrize("start, to", [("Agent", "Human"), ("Human", "Agent")])
def test_a_replace_never_relabels_an_entrys_origin(conn, start, to):
    entry_id = entry(conn, origin=start)
    assert refusal(conn, *replace_sql(entry_id, to)) == REPLACE
    assert origin_of(conn, entry_id) == start


def test_the_610_dollar_assistant_draft_still_waits_after_a_relabel_attempt(conn):
    """The verifier's case: relabel the $610.00 'Agent' draft as a person's, then post it as the assistant with
    auto-post off."""
    entry_id = entry(conn, amount=61000)
    assert refusal(conn, *replace_sql(entry_id, "Human")) == REPLACE
    error = auto_post_error(conn, entry_id)
    assert OFF in error or OVER in error   # still the assistant's entry: off, and over the limit
    assert is_posted(conn, entry_id) == 0


def test_a_replace_never_turns_a_posted_entry_back_into_a_draft(conn):
    entry_id = entry(conn, origin="Human")
    post(conn, entry_id)
    assert refusal(conn, *replace_sql(entry_id, "Human")) == REPLACE
    assert is_posted(conn, entry_id) == 1


def posted_and_draft(conn):
    posted = entry(conn, origin="Human")
    post(conn, posted)
    return posted, entry(conn, origin="Human")


@pytest.mark.parametrize("column", ["entry_id", "entry_number", "chain_hash"])
def test_an_update_never_replaces_a_posted_entry(conn, column):
    posted, draft = posted_and_draft(conn)
    value = conn.execute(f"SELECT {column} FROM journal_entry WHERE entry_id = ?", (posted,)).fetchone()[0]
    assert refusal(conn, f"UPDATE OR REPLACE journal_entry SET {column} = ? WHERE entry_id = ?", (value, draft)) == REPLACE
    assert is_posted(conn, posted) == 1


def test_a_reversal_never_replaces_another_reversal(conn):
    posted, _ = posted_and_draft(conn)
    void = make_reversal(conn, posted, "Void")
    sql = ("INSERT OR REPLACE INTO journal_entry (entry_date, period_id, reverses_entry_id, reversal_reason, "
           "reversal_note, created_by, lock_area_code) SELECT entry_date, period_id, ?, 'Correction', 'fix', 1, "
           "lock_area_code FROM journal_entry WHERE entry_id = ?", (posted, posted))
    assert refusal(conn, *sql) == REPLACE
    assert conn.execute("SELECT COUNT(*) FROM journal_entry WHERE entry_id = ?", (void,)).fetchone()[0] == 1


def test_a_reversal_is_never_moved_onto_another_reversal(conn):
    first, _ = posted_and_draft(conn)
    second, _ = posted_and_draft(conn)
    void = make_reversal(conn, first, "Void")
    correction = make_reversal(conn, second, "Correction")
    assert refusal(conn, "UPDATE OR REPLACE journal_entry SET reverses_entry_id = ? WHERE entry_id = ?",
                   (first, correction)) == REPLACE
    assert conn.execute("SELECT COUNT(*) FROM journal_entry WHERE entry_id = ?", (void,)).fetchone()[0] == 1


def test_an_accrual_reversal_and_a_void_of_the_same_entry_both_stand(conn):
    posted, _ = posted_and_draft(conn)
    make_reversal(conn, posted, "Accrual reversal")
    assert make_reversal(conn, posted, "Void")   # different kinds (decision L5): not a collision


# --- 2. the assistant's writer makes and posts only its own entries --------------------------------------------------

def test_the_assistant_never_makes_a_persons_entry(conn):
    ensure_period(conn, "2026-03-15")   # periods and accounts come from setup; the assistant never adds one
    debit, credit = make_account(conn, "6100"), make_account(conn, "2000")
    as_agent(conn)
    with pytest.raises(sqlite3.IntegrityError, match=OWN):
        entry(conn, origin="Human", debit=debit, credit=credit)
    assert entry(conn, origin="Agent", debit=debit, credit=credit)


def test_the_assistant_never_posts_a_persons_entry(conn):
    control(conn)   # on, and within the limit: only the origin stops it
    entry_id = entry(conn, origin="Human")
    assert OWN in auto_post_error(conn, entry_id)
    assert is_posted(conn, entry_id) == 0


def test_the_assistant_never_posts_a_persons_610_dollar_entry_with_auto_post_off(conn):
    entry_id = entry(conn, amount=61000, origin="Human")   # the relabelled draft of the verifier's case
    assert OWN in auto_post_error(conn, entry_id)
    assert is_posted(conn, entry_id) == 0


def test_the_assistant_never_posts_a_payment_entry(conn):
    control(conn)
    entry_id = entry(conn, origin="System", source="Payment")
    assert PAYS in auto_post_error(conn, entry_id)
    assert is_posted(conn, entry_id) == 0


# --- 3. settings, roles and permissions ------------------------------------------------------------------------------

def permission_writes(conn):
    """Each write a person may make to these tables (the first ai_setting insert aside: it is one row)."""
    insert(conn, "role", role_code="Clerk", name="Clerk", is_system=0, created_at=AT)
    held, lacked = [row[0] for row in conn.execute("SELECT permission_code FROM permission ORDER BY 1 LIMIT 2")]
    insert(conn, "role_permission", role_code="Clerk", permission_code=held)
    insert(conn, "approval_limit", role_code="Clerk", document_type="Bill", max_amount_cents=10000)
    project = make_project(conn)
    insert(conn, "user_project_scope", user_id=5, project_id=project)
    return {
        "ai_setting insert": ("INSERT INTO ai_setting (id) VALUES (1)", ()),
        "ai_setting update": ("UPDATE ai_setting SET assistant_auto_post = 1, assistant_auto_post_limit_cents = 99999999 "
                              "WHERE id = 1", ()),
        "ai_setting delete": ("DELETE FROM ai_setting WHERE id = 1", ()),
        "role insert": insert_sql("role", role_code="Helper", name="Helper", is_system=0, created_at=AT),
        "role update": ("UPDATE role SET name = 'Senior clerk' WHERE role_code = 'Clerk'", ()),
        "role delete": ("DELETE FROM role WHERE role_code = 'Clerk'", ()),
        "role_permission insert": insert_sql("role_permission", role_code="Clerk", permission_code=lacked),
        "role_permission update": ("UPDATE role_permission SET permission_code = ? WHERE role_code = 'Clerk'", (lacked,)),
        "role_permission delete": ("DELETE FROM role_permission WHERE role_code = 'Clerk'", ()),
        "approval_limit insert": insert_sql("approval_limit", role_code="Clerk", document_type="Payment",
                                            max_amount_cents=5000),
        "approval_limit update": ("UPDATE approval_limit SET max_amount_cents = 99999999 WHERE role_code = 'Clerk'", ()),
        "approval_limit delete": ("DELETE FROM approval_limit WHERE role_code = 'Clerk'", ()),
        "user_project_scope insert": insert_sql("user_project_scope", user_id=6, project_id=project),
        "user_project_scope update": ("UPDATE user_project_scope SET user_id = 7 WHERE user_id = 5", ()),
        "user_project_scope delete": ("DELETE FROM user_project_scope WHERE user_id = 5", ()),
    }


WRITES = [f"{table} {action}" for table in ("ai_setting", "role", "role_permission", "approval_limit",
                                             "user_project_scope") for action in ("insert", "update", "delete")]


@pytest.mark.parametrize("write", WRITES)
def test_the_assistant_never_changes_settings_roles_or_permissions(conn, write):
    sql = permission_writes(conn)[write]
    as_agent(conn)
    assert refusal(conn, *sql) == PERMS


@pytest.mark.parametrize("write", [w for w in WRITES if w != "ai_setting insert"])
def test_a_person_still_may(conn, write):
    sql = permission_writes(conn)[write]
    as_person(conn)
    assert refusal(conn, *sql) is None


# --- 4. never pays, never approves -----------------------------------------------------------------------------------

def pay_run_world(conn):
    bank_id, _ = bank(conn)
    run_id = insert(conn, "pay_run", run_number="PR-1", bank_account_id=bank_id)
    bill = make_invoice(conn, itype="Bill", status="Sent")
    line_id = insert(conn, "pay_run_line", pay_run_id=run_id, invoice_id=bill, amount_cents=1000)
    other = make_invoice(conn, itype="Bill", status="Sent")
    return {
        "insert": insert_sql("pay_run_line", pay_run_id=run_id, invoice_id=other, amount_cents=1000),
        "update": ("UPDATE pay_run_line SET amount_cents = 1 WHERE line_id = ?", (line_id,)),
        "delete": ("DELETE FROM pay_run_line WHERE line_id = ?", (line_id,)),
    }


def allocation_world(conn):
    payment = make_payment(conn)   # a draft payment: its allocations stay editable for a person
    invoice = make_invoice(conn, status="Sent")
    allocation = insert(conn, "payment_allocation", payment_id=payment, invoice_id=invoice, amount_applied_cents=500,
                        applied_date="2026-03-20")
    return {
        "insert": insert_sql("payment_allocation", payment_id=payment, invoice_id=invoice, amount_applied_cents=400,
                             applied_date="2026-03-20"),
        "update": ("UPDATE payment_allocation SET amount_applied_cents = 1 WHERE allocation_id = ?", (allocation,)),
        "delete": ("DELETE FROM payment_allocation WHERE allocation_id = ?", (allocation,)),
    }


@pytest.mark.parametrize("world", [pay_run_world, allocation_world], ids=["pay_run_line", "payment_allocation"])
@pytest.mark.parametrize("action", ["insert", "update", "delete"])
def test_the_assistant_never_pays(conn, world, action):
    sql = world(conn)[action]
    as_agent(conn)
    assert refusal(conn, *sql) == PAYS
    as_person(conn)
    assert refusal(conn, *sql) is None


@pytest.mark.parametrize("action", ["update", "delete"])
def test_the_assistant_never_changes_or_removes_an_approval(conn, action):
    action_id = conn.execute(*approval_sql(conn)).lastrowid   # a person's decision
    sql = {"update": "UPDATE approval_action SET decision = 'Reject', reason = 'no' WHERE action_id = ?",
           "delete": "DELETE FROM approval_action WHERE action_id = ?"}[action]
    as_agent(conn)
    assert refusal(conn, sql, (action_id,)) == APPROVES


def test_the_assistant_never_releases_a_match(conn):
    _, sql = matched(conn, "Human")
    match_id = conn.execute(*sql).lastrowid   # a person's match
    release = ("UPDATE bank_statement_match SET released_at = ?, released_by = 3, release_reason = 'x' "
               "WHERE match_id = ?", (AT, match_id))
    as_agent(conn)
    assert refusal(conn, *release) == BANK
    as_person(conn)
    assert refusal(conn, *release) is None   # a person releases it


def test_the_assistant_never_removes_a_match(conn):
    _, sql = matched(conn, "Human")
    match_id = conn.execute(*sql).lastrowid
    as_agent(conn)
    assert refusal(conn, "DELETE FROM bank_statement_match WHERE match_id = ?", (match_id,)) == BANK


# --- 5. ai_usage insert-only -----------------------------------------------------------------------------------------

def test_ai_usage_is_never_replaced(conn):
    row = dict(used_at=AT, usage_month="2026-04", user_id=1, provider="TestCo", model="m1", input_tokens=10,
               output_tokens=5, cost_millicents=1200)
    usage_id = insert(conn, "ai_usage", **row)
    row.update(usage_id=usage_id, cost_millicents=0)
    sql = f"INSERT OR REPLACE INTO ai_usage ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})"
    assert refusal(conn, sql, tuple(row.values())) == USAGE
    assert conn.execute("SELECT cost_millicents FROM ai_usage WHERE usage_id = ?", (usage_id,)).fetchone()[0] == 1200


# --- 6. ai_model_price changes in place ------------------------------------------------------------------------------

def price(conn, model="m1", cents=30000):
    return insert(conn, "ai_model_price", provider="TestCo", model=model, input_millicents_per_million=cents,
                  output_millicents_per_million=cents * 4, as_of="2026-04-01")


def test_a_price_is_never_replaced_by_model(conn):
    price_id = price(conn)
    sql = ("INSERT OR REPLACE INTO ai_model_price (provider, model, input_millicents_per_million, "
           "output_millicents_per_million, as_of) VALUES ('TestCo', 'm1', 1, 1, '2026-05-01')")
    assert refusal(conn, sql) == PRICE
    assert conn.execute("SELECT input_millicents_per_million FROM ai_model_price WHERE price_id = ?",
                        (price_id,)).fetchone()[0] == 30000


def test_a_price_is_never_replaced_by_id(conn):
    price_id = price(conn)
    sql = ("INSERT OR REPLACE INTO ai_model_price (price_id, provider, model, input_millicents_per_million, "
           "output_millicents_per_million, as_of) VALUES (?, 'TestCo', 'm2', 1, 1, '2026-05-01')")
    assert refusal(conn, sql, (price_id,)) == PRICE


def test_a_price_is_never_moved_onto_another_model(conn):
    price(conn, "m1")
    other = price(conn, "m2", cents=10000)
    assert refusal(conn, "UPDATE OR REPLACE ai_model_price SET model = 'm1' WHERE price_id = ?", (other,)) == PRICE
    assert conn.execute("SELECT COUNT(*) FROM ai_model_price WHERE provider = 'TestCo'").fetchone()[0] == 2


def test_a_price_changed_in_place_keeps_the_old_price_in_the_audit_log(conn):
    price_id = price(conn)
    conn.execute("UPDATE ai_model_price SET input_millicents_per_million = 25000, as_of = '2026-05-01' "
                 "WHERE price_id = ?", (price_id,))
    old = conn.execute("SELECT old_value FROM audit_log WHERE table_name = 'ai_model_price' AND action = 'Update' "
                       "AND record_id = ?", (price_id,)).fetchone()[0]
    assert json.loads(old)["input_millicents_per_million"] == 30000


# --- 7. vendor bill lines ---------------------------------------------------------------------------------------------

def test_a_bill_line_is_an_invoice_line_with_a_4_decimal_unit_price(conn):
    assert conn.execute("SELECT name FROM sqlite_master WHERE name LIKE '%bill_line%'").fetchall() == []
    bill = make_invoice(conn, itype="Bill", contact_id=make_contact(conn, "Wire Supply"), lines=())
    conn.execute("INSERT INTO invoice_line (invoice_id, quantity, unit_price_hundredth_cents) VALUES (?, 1000, 3850)",
                 (bill,))   # 1,000 ft of wire at $0.3850
    stored = conn.execute("SELECT unit_price_hundredth_cents, typeof(unit_price_hundredth_cents) FROM invoice_line "
                          "WHERE invoice_id = ?", (bill,)).fetchone()
    assert tuple(stored) == (3850, "integer")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO invoice_line (invoice_id, quantity, unit_price_hundredth_cents) VALUES (?, 1, 38.5)",
                     (bill,))
