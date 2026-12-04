"""Bank statement lines: a change the assistant asks for, applied by the person who approves it (B2 item 4).

The smallest service the services-only boundary needs here (docs/services_boundary_map.md section 4; owner
2026-12-02 17:58, G2): the assistant edits a bank line a person imported only through that person's approval.

* request_line_change: files a Pending approval request (document type 'Import batch', record_type
  'bank_statement_line') whose change_json holds the line's values now ("old") and the proposed ones ("new"). An
  assistant's request names its run (agent_run_id). change_json and agent_run_id never change afterwards, for anyone
  (the baseline's approval_request_change_fixed trigger).
* approve_line_change: only a person (R23) holding bank.import_edit and the import approval. When their approval
  completes the request, the change is made from the request's change_json in the same write transaction, as that
  person (their context: origin Human, their user id in the audit log). The line must still hold the "old" values;
  otherwise nothing is saved and the person is told to file the change again.

Only lines still For review change here; a posted or excluded line is corrected by its own screens (later).
"""
import json

from modules.services import approvals
from modules.services.authz import authorize, deny
from modules.services.errors import NotFoundError, ValidationError
from modules.services.tx import read_connection, write_transaction

RECORD_TYPE = "bank_statement_line"
DOCUMENT_TYPE = "Import batch"
EDIT = "bank.import_edit"
REQUEST = "import.run"        # the submit code for an Import batch request (permissions.SUBMIT_PERMISSION)
EDITABLE = ("posted_date", "description", "amount_cents", "payee_text", "check_number")
ONLY_A_PERSON_APPLIES = "Only a person can approve a bank line change; sign in and approve it yourself."
STALE = "The bank line changed after this request was made; nothing was saved. Ask for the change again."
NOT_IN_REVIEW = "Only a bank line still in review can be changed here."


def _line(conn, statement_line_id):
    row = conn.execute("SELECT * FROM bank_statement_line WHERE statement_line_id = ?",
                       (statement_line_id,)).fetchone()
    if row is None:
        raise NotFoundError("That bank line does not exist")
    return row


def _checked_new(new):
    if not isinstance(new, dict) or not new:
        raise ValidationError("Say what to change on the bank line.")
    unknown = sorted(set(new) - set(EDITABLE))
    if unknown:
        raise ValidationError(f"These bank line fields can't be changed here: {', '.join(unknown)}.")
    amount = new.get("amount_cents")
    if "amount_cents" in new and (isinstance(amount, bool) or not isinstance(amount, int)):
        raise ValidationError("The amount must be a whole number of cents.")
    return dict(new)


def request_line_change(context, statement_line_id, new):
    """File a Pending request to change one bank line; returns the request id. Nothing on the line changes."""
    new = _checked_new(new)
    authorize(context, REQUEST, record_type=RECORD_TYPE, record_id=statement_line_id)
    with write_transaction(context.company_db_path, context) as conn:
        line = _line(conn, statement_line_id)
        if line["status"] != "For review":
            raise ValidationError(NOT_IN_REVIEW)
        old = {name: line[name] for name in new}
        change = json.dumps({"old": old, "new": new}, sort_keys=True)
        amount = abs(new.get("amount_cents", line["amount_cents"]))
        return approvals.submit_in_transaction(conn, context, DOCUMENT_TYPE, RECORD_TYPE, statement_line_id, amount,
                                               created_by=context.user_id, change_json=change)


def _apply(context):
    def apply(conn, request):
        if request["record_type"] != RECORD_TYPE:
            raise ValidationError("This approval request is not a bank line change.")
        change = json.loads(request["change_json"])
        line = _line(conn, request["record_id"])
        if line["status"] != "For review":
            raise ValidationError(NOT_IN_REVIEW)
        new = _checked_new(change["new"])
        if any(line[name] != value for name, value in change["old"].items()):
            raise ValidationError(STALE)
        assignments = ", ".join(f"{name} = ?" for name in new)
        conn.execute(f"UPDATE bank_statement_line SET {assignments}, row_version = row_version + 1 "
                     "WHERE statement_line_id = ?", (*new.values(), request["record_id"]))
    return apply


def approve_line_change(context, request_id):
    """A person approves the change; when that completes the request, the change is applied as that person.
    Returns the request's new status ('Approved' once applied, 'Pending' while more approvals are needed)."""
    if context.origin != "Human":
        deny(context, EDIT, record_type="approval_request", record_id=request_id, message=ONLY_A_PERSON_APPLIES)
    conn = read_connection(context.company_db_path)
    try:
        request = conn.execute("SELECT record_type, record_id FROM approval_request WHERE request_id = ?",
                               (request_id,)).fetchone()
    finally:
        conn.close()
    if request is None or request["record_type"] != RECORD_TYPE:
        raise NotFoundError("That bank line change request does not exist")
    authorize(context, EDIT, record_type=RECORD_TYPE, record_id=request["record_id"])
    return approvals.approve(context, request_id, on_approved=_apply(context))
