"""The assistant guards the owner settled on 2026-12-02 10:15 and 11:25 (the OWNER? items of ae25bcb and f6a2183).

1. The assistant never deletes a payment or a pay run.
2. The assistant never decides an approval request: it submits a request only as 'Pending', never approves, rejects
   or reopens one, and may only cancel a pending or approved one (R15, owner 11:25: an edit made at its user's request
   goes through approval again). Every other column is read-only for it (owner 11:25): a changed amount cancels the
   request and raises a new one. No request is ever replaced, by anyone.
3. Only people (admins) keep the AI removal terms; the assistant never inserts, updates or deletes one.
People keep their normal permissions on each, and every replace path (INSERT OR REPLACE, UPDATE OR REPLACE) is closed.
"""
import pytest

from tests.test_schema_ai_guards import AT, PAYS, APPROVES, as_agent, conn, refusal  # noqa: F401 (conn: the fixture)
from tests.test_roles_schema import make_project
from tests.test_schema_ai_verifier import PERMS, as_person
from tests.test_schema_area12 import bank
from tests.test_schema_replan import insert, make_payment

REQUEST_REPLACE = "An approval request cannot replace another"


# --- 1. payment and pay run deletes -----------------------------------------------------------------------------------

def a_payment(conn):
    return "payment", "payment_id", make_payment(conn)   # a draft: a person may still delete it


def a_pay_run(conn):
    bank_id, _ = bank(conn)
    return "pay_run", "pay_run_id", insert(conn, "pay_run", run_number="PR-9", bank_account_id=bank_id)


def count(conn, table, key, row_id):
    return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {key} = ?", (row_id,)).fetchone()[0]


@pytest.mark.parametrize("make", [a_payment, a_pay_run], ids=["payment", "pay_run"])
def test_the_assistant_never_deletes_a_payment_or_a_pay_run(conn, make):
    table, key, row_id = make(conn)
    as_agent(conn)
    assert refusal(conn, f"DELETE FROM {table} WHERE {key} = ?", (row_id,)) == PAYS
    assert count(conn, table, key, row_id) == 1
    as_person(conn)
    assert refusal(conn, f"DELETE FROM {table} WHERE {key} = ?", (row_id,)) is None   # a person still may
    assert count(conn, table, key, row_id) == 0


def two_rows(conn, table):
    if table == "payment":
        return make_payment(conn), make_payment(conn)
    bank_id, _ = bank(conn)
    return tuple(insert(conn, "pay_run", run_number=f"PR-{n}", bank_account_id=bank_id) for n in (1, 2))


@pytest.mark.parametrize("table, key", [("payment", "payment_id"), ("pay_run", "pay_run_id")])
def test_the_assistant_never_replaces_a_payment_or_a_pay_run(conn, table, key):
    row_id, other = two_rows(conn, table)   # a person's two drafts
    as_agent(conn)
    assert refusal(conn, f"INSERT OR REPLACE INTO {table} SELECT * FROM {table} WHERE {key} = ?", (row_id,)) == PAYS
    assert refusal(conn, f"UPDATE OR REPLACE {table} SET {key} = ? WHERE {key} = ?", (row_id, other)) == PAYS
    assert count(conn, table, key, row_id) == 1 and count(conn, table, key, other) == 1


# --- 2. approval request status -----------------------------------------------------------------------------------------

def request(conn, status="Pending"):
    completed = None if status == "Pending" else AT
    run = conn.execute("SELECT agent_run_id FROM agent_writer WHERE active").fetchone()   # an assistant names its run
    return insert(conn, "approval_request", document_type="Bill", record_type="invoice", record_id=1,
                  amount_cents=24000, created_by=1, chain_json="[]", status=status, submitted_by=1,
                  submitted_at=AT, completed_at=completed, agent_run_id=run[0] if run else None)


def status_of(conn, request_id):
    return conn.execute("SELECT status FROM approval_request WHERE request_id = ?", (request_id,)).fetchone()[0]


def test_the_assistant_submits_a_request_only_as_pending(conn):
    as_agent(conn)
    request_id = request(conn)   # the assistant may ask for a person's OK
    assert status_of(conn, request_id) == "Pending"
    for status in ("Approved", "Rejected", "Cancelled"):
        with pytest.raises(Exception, match=APPROVES):
            request(conn, status)


@pytest.mark.parametrize("status", ["Approved", "Rejected"])
def test_the_assistant_never_decides_a_request(conn, status):
    request_id = request(conn)
    decide = ("UPDATE approval_request SET status = ?, completed_at = ? WHERE request_id = ? AND status = 'Pending'",
              (status, AT, request_id))   # the approvals service's own update
    as_agent(conn)
    assert refusal(conn, *decide) in (APPROVES, LOCKED)   # completed_at moves too: either guard may fire first
    assert status_of(conn, request_id) == "Pending"
    as_person(conn)
    assert refusal(conn, *decide) is None   # a person's decision still moves it
    assert status_of(conn, request_id) == status


@pytest.mark.parametrize("start", ["Pending", "Approved"])
def test_the_assistant_may_only_cancel_a_request(conn, start):
    """R15: when the assistant edits its own entry after approval, the service cancels the request; cancelling only
    takes an OK away, so a person's OK is needed again."""
    request_id = request(conn, start)
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET status = 'Cancelled', completed_at = ? WHERE request_id = ?",
                   (AT, request_id)) is None
    assert status_of(conn, request_id) == "Cancelled"


@pytest.mark.parametrize("start", ["Approved", "Rejected", "Cancelled"])
def test_the_assistant_never_reopens_a_decided_request(conn, start):
    request_id = request(conn, start)
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET status = 'Pending', completed_at = NULL WHERE request_id = ?",
                   (request_id,)) in (APPROVES, LOCKED)   # completed_at moves too
    assert status_of(conn, request_id) == start


@pytest.mark.parametrize("start, to", [("Rejected", "Approved"), ("Approved", "Rejected")])
def test_the_assistant_never_overturns_a_decision(conn, start, to):
    """Only the status moves (completed_at stays), so the status guard's own message shows."""
    request_id = request(conn, start)
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET status = ? WHERE request_id = ?", (to, request_id)) == APPROVES
    assert status_of(conn, request_id) == start


REPLACE_REQUEST = ("INSERT OR REPLACE INTO approval_request (request_id, document_type, record_type, record_id, "
                   "amount_cents, created_by, chain_json, status, submitted_by, submitted_at, agent_run_id) "
                   "SELECT request_id, document_type, record_type, record_id, amount_cents, created_by, chain_json, "
                   "'Pending', submitted_by, submitted_at, (SELECT agent_run_id FROM agent_writer) "
                   "FROM approval_request WHERE request_id = ?")


@pytest.mark.parametrize("writer", [as_agent, as_person], ids=["assistant", "person"])
def test_a_decided_request_is_never_replaced_by_a_pending_one(conn, writer):
    request_id = request(conn, "Approved")
    writer(conn)
    assert refusal(conn, REPLACE_REQUEST, (request_id,)) == REQUEST_REPLACE
    assert status_of(conn, request_id) == "Approved"


@pytest.mark.parametrize("writer", [as_agent, as_person], ids=["assistant", "person"])
def test_a_request_is_never_moved_onto_another(conn, writer):
    decided = request(conn, "Approved")
    pending = request(conn)
    writer(conn)
    error = refusal(conn, "UPDATE OR REPLACE approval_request SET request_id = ? WHERE request_id = ?",
                    (decided, pending))
    # a person gets the replace guard; for the assistant the column lock may fire first (trigger order is not fixed)
    assert error == REQUEST_REPLACE if writer is as_person else error in (REQUEST_REPLACE, LOCKED)
    assert status_of(conn, decided) == "Approved"
    assert status_of(conn, pending) == "Pending"


def test_a_person_still_submits_any_request(conn):
    as_person(conn)
    assert status_of(conn, request(conn, "Approved")) == "Approved"


def test_the_assistant_never_cancels_a_persons_rejection(conn):
    request_id = request(conn, "Rejected")
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET status = 'Cancelled' WHERE request_id = ?",
                   (request_id,)) == APPROVES
    assert status_of(conn, request_id) == "Rejected"


# --- 2b. every other column is read-only for the assistant (owner 11:25) ----------------------------------------------

LOCKED = "The assistant never changes an approval request; cancel it and submit a new one"
NEW_VALUES = {"request_id": 999, "document_type": "Journal entry", "record_type": "purchase_order", "record_id": 2,
              "amount_cents": 99900, "policy_id": None, "created_by": 3, "project_id": None,
              "chain_json": '[{"step": 1, "role_code": "Admin"}]', "submitted_by": 3,
              "submitted_at": "2026-03-21T09:00:00+00:00", "completed_at": "2026-03-21T09:00:00+00:00",
              "document_digest": "a" * 64, "change_json": '{"old": {"amount_cents": 1}, "new": {"amount_cents": 2}}',
              "agent_run_id": 7}


def request_columns(conn):
    return [row[1] for row in conn.execute("PRAGMA table_info(approval_request)")]


def test_every_column_has_a_lock_test(conn):
    """A new approval_request column must be added to the column lock and to NEW_VALUES."""
    assert set(request_columns(conn)) == set(NEW_VALUES) | {"status"}


def locked_request(conn, column):
    """A request whose `column` differs from NEW_VALUES, so the update is a real change."""
    request_id = request(conn, "Approved" if column == "completed_at" else "Pending")
    if column == "policy_id":   # set a value, so moving it to NULL is a change
        value = insert(conn, "approval_policy", name="Bills", document_type="Bill")
    elif column == "project_id":
        value = make_project(conn)
    else:
        return request_id
    conn.execute(f"UPDATE approval_request SET {column} = ? WHERE request_id = ?", (value, request_id))
    return request_id


@pytest.mark.parametrize("column", sorted(NEW_VALUES))
def test_the_assistant_never_edits_a_request_column(conn, column):
    request_id = locked_request(conn, column)
    before = conn.execute("SELECT * FROM approval_request WHERE request_id = ?", (request_id,)).fetchone()
    as_agent(conn)
    assert refusal(conn, f"UPDATE approval_request SET {column} = ? WHERE request_id = ?",
                   (NEW_VALUES[column], request_id)) == LOCKED
    assert conn.execute("SELECT * FROM approval_request WHERE request_id = ?", (request_id,)).fetchone() == before


def test_the_assistant_never_edits_the_amount_while_cancelling(conn):
    """A changed amount cancels the request and raises a new one; the cancel never carries an edit with it."""
    request_id = request(conn)
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET status = 'Cancelled', completed_at = ?, amount_cents = 1 "
                         "WHERE request_id = ?", (AT, request_id)) == LOCKED
    assert status_of(conn, request_id) == "Pending"


def test_the_assistants_cancel_and_new_request(conn):
    """The owner's path: cancel the old request (completed_at set with it), then submit a new one as 'Pending'."""
    old = request(conn, "Approved")
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET status = 'Cancelled', completed_at = ? WHERE request_id = ?",
                   ("2026-03-22T09:00:00+00:00", old)) is None
    new = insert(conn, "approval_request", document_type="Bill", record_type="invoice", record_id=1,
                 amount_cents=99900, created_by=1, chain_json="[]", status="Pending", submitted_by=3,
                 submitted_at=AT, agent_run_id=1)
    assert (status_of(conn, old), status_of(conn, new)) == ("Cancelled", "Pending")


def test_the_assistant_never_moves_a_cancelled_requests_completion_time(conn):
    request_id = request(conn, "Cancelled")
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET completed_at = ? WHERE request_id = ?",
                   ("2026-03-22T09:00:00+00:00", request_id)) == LOCKED


FIXED_FOR_ALL = {"change_json", "agent_run_id"}   # locked for everyone once filed (owner 2026-12-02 22:00)


# request_id: the replace guard's case; FIXED_FOR_ALL: tests/test_schema_ai_gaps.py
@pytest.mark.parametrize("column", sorted(set(NEW_VALUES) - {"request_id"} - FIXED_FOR_ALL))
def test_a_person_may_still_edit_a_request_column(conn, column):
    """The lock is the assistant's only: the schema leaves a person's writes to the approvals service (except the
    filed change and run, which nobody edits)."""
    request_id = locked_request(conn, column)
    as_person(conn)
    assert refusal(conn, f"UPDATE approval_request SET {column} = ? WHERE request_id = ?",
                   (NEW_VALUES[column], request_id)) is None


# --- 3. AI removal terms ----------------------------------------------------------------------------------------------

def term_writes(conn):
    as_person(conn)
    term_id = insert(conn, "ai_removal_term", term="Project Falcon", added_by=1, added_at=AT)
    return {
        "insert": ("INSERT INTO ai_removal_term (term, added_by, added_at) VALUES ('Harbor Lot', 1, ?)", (AT,)),
        "update": ("UPDATE ai_removal_term SET term = 'Project Kestrel' WHERE term_id = ?", (term_id,)),
        "delete": ("DELETE FROM ai_removal_term WHERE term_id = ?", (term_id,)),
        "replace": ("INSERT OR REPLACE INTO ai_removal_term (term_id, term, added_by, added_at) "
                    "VALUES (?, 'Other', 3, ?)", (term_id, AT)),
    }


@pytest.mark.parametrize("action", ["insert", "update", "delete", "replace"])
def test_the_assistant_never_changes_the_removal_terms(conn, action):
    sql = term_writes(conn)[action]
    as_agent(conn)
    assert refusal(conn, *sql) == PERMS
    as_person(conn)
    assert refusal(conn, *sql) is None   # a person (an admin, through the service) still may
