"""The three assistant guards the owner settled on 2026-12-02 10:15 (the OWNER? items of ae25bcb).

1. The assistant never deletes a payment or a pay run.
2. The assistant never decides an approval request: it submits a request only as 'Pending', never approves, rejects
   or reopens one, and may only cancel one (R15: its edit after approval voids the OK). No request is ever replaced,
   by anyone.
3. Only people (admins) keep the AI removal terms; the assistant never inserts, updates or deletes one.
People keep their normal permissions on each, and every replace path (INSERT OR REPLACE, UPDATE OR REPLACE) is closed.
"""
import pytest

from tests.test_schema_ai_guards import AT, PAYS, APPROVES, as_agent, conn, refusal  # noqa: F401 (conn: the fixture)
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
    return insert(conn, "approval_request", document_type="Bill", record_type="invoice", record_id=1,
                  amount_cents=24000, created_by=1, chain_json="[]", status=status, submitted_by=1,
                  submitted_at=AT, completed_at=completed)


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
    assert refusal(conn, *decide) == APPROVES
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
                   (request_id,)) == APPROVES
    assert status_of(conn, request_id) == start


def test_the_assistant_never_turns_a_rejection_into_an_approval(conn):
    request_id = request(conn, "Rejected")
    as_agent(conn)
    assert refusal(conn, "UPDATE approval_request SET status = 'Approved' WHERE request_id = ?",
                   (request_id,)) == APPROVES


REPLACE_REQUEST = ("INSERT OR REPLACE INTO approval_request (request_id, document_type, record_type, record_id, "
                   "amount_cents, created_by, chain_json, status, submitted_by, submitted_at) "
                   "SELECT request_id, document_type, record_type, record_id, amount_cents, created_by, chain_json, "
                   "'Pending', submitted_by, submitted_at FROM approval_request WHERE request_id = ?")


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
    assert refusal(conn, "UPDATE OR REPLACE approval_request SET request_id = ? WHERE request_id = ?",
                   (decided, pending)) == REQUEST_REPLACE
    assert status_of(conn, decided) == "Approved"
    assert status_of(conn, pending) == "Pending"


def test_a_person_still_submits_any_request(conn):
    as_person(conn)
    assert status_of(conn, request(conn, "Approved")) == "Approved"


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
