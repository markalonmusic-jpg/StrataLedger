"""Bank statement lines: a change the assistant asks for, applied by the person who approves it (B2 item 4).

The smallest service the services-only boundary needs here (docs/services_boundary_map.md section 4; owner
2026-12-02 17:58, G2): the assistant edits a bank line a person imported only through that person's approval.

* request_line_change: files a Pending approval request (document type 'Import batch', record_type
  'bank_statement_line') whose change_json holds the line's values now ("old") and the proposed ones ("new"), plus
  the line as filed ("line": every editable field) and its row_version. An assistant's request names its run
  (agent_run_id). change_json and agent_run_id never change afterwards, for anyone (the baseline's
  approval_request_change_fixed trigger).
* approve_line_change: only a person (R23) holding bank.import_edit and the import approval. It is the only way to
  approve such a request (approvals.approve refuses it), so none ends Approved with its change unapplied. When the
  approval completes the request, the change is made from change_json in the same write transaction, as that person
  (their context: origin Human, their user id in the audit log).
* A line changed after filing (owner 12/04 01:55, refined 03:00): its row_version shows any change. An edit to a field
  the request itself changes makes the request out of date (nothing is saved; file it again). Any other change is
  applied with a notice to the approver naming what changed ("The amount changed from −$10.00 to −$9,999.99 after
  this request was filed."), kept on their approval action and so in its audit row; and the approval limit is checked
  again against the line's amount now, so an approver under it is refused and the request stays open for someone
  with a higher limit. line_change_notice shows the notice before approving.

Only lines still For review change here; a posted or excluded line is corrected by its own screens (later).
"""
import json
from types import MappingProxyType

from modules.services import approvals, money
from modules.services.authz import authorize, check_approval_limit, deny
from modules.services.errors import NotFoundError, ValidationError
from modules.services.tx import read_connection, write_transaction

RECORD_TYPE = "bank_statement_line"
DOCUMENT_TYPE = "Import batch"
EDIT = "bank.import_edit"
REQUEST = "import.run"        # the submit code for an Import batch request (permissions.SUBMIT_PERMISSION)
EDITABLE = ("posted_date", "description", "amount_cents", "payee_text", "check_number")
LABELS = MappingProxyType({"posted_date": "date", "description": "description", "amount_cents": "amount",
                          "payee_text": "payee", "check_number": "check number"})
ONLY_A_PERSON_APPLIES = "Only a person can approve a bank line change; sign in and approve it yourself."
STALE = "The bank line changed after this request was made; nothing was saved. Ask for the change again."
CHANGED_WHILE_APPROVING = "The bank line changed while you were approving; nothing was saved. Try again."
NOT_IN_REVIEW = "Only a bank line still in review can be changed here."
SOMETHING_CHANGED = "The bank line changed after this request was filed."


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
        change = json.dumps({"old": old, "new": new, "line": {name: line[name] for name in EDITABLE},
                             "row_version": line["row_version"]}, sort_keys=True)
        amount = abs(new.get("amount_cents", line["amount_cents"]))
        return approvals.submit_in_transaction(conn, context, DOCUMENT_TYPE, RECORD_TYPE, statement_line_id, amount,
                                               created_by=context.user_id, change_json=change)


def _shown(name, value):
    if value is None:
        return "blank"
    if name == "amount_cents":
        return f"{'−' if value < 0 else ''}${money.text(abs(value))}"
    return f'"{value}"'


def _assess(change, line):
    """For the line as it is now: (notice or None, the amount the change leaves on the line). Raises STALE when a
    field the request changes was edited, NOT_IN_REVIEW when the line left review."""
    if line["status"] != "For review":
        raise ValidationError(NOT_IN_REVIEW)
    new = _checked_new(change["new"])
    if any(line[name] != value for name, value in change["old"].items()):
        raise ValidationError(STALE)
    notice = None
    if "row_version" in change and line["row_version"] != change["row_version"]:
        filed = change.get("line", {})
        changed = [name for name in EDITABLE if name in filed and name not in new and line[name] != filed[name]]
        notice = " ".join(f"The {LABELS[name]} changed from {_shown(name, filed[name])} to "
                          f"{_shown(name, line[name])} after this request was filed." for name in changed) \
            or SOMETHING_CHANGED
    return notice, abs(new.get("amount_cents", line["amount_cents"]))


def apply_approved_change(conn, request, *, seen_version):
    """Applies an approved request's change (from its fixed change_json) inside approvals.approve_and_apply's write
    transaction. approve_and_apply accepts only this function itself (B2 follow-up 3, O1), through _APPLY below."""
    change = json.loads(request["change_json"])
    line = _line(conn, request["record_id"])
    if line["row_version"] != seen_version:          # changed since the notice and the limit were worked out
        raise ValidationError(CHANGED_WHILE_APPROVING)
    _assess(change, line)
    new = _checked_new(change["new"])
    assignments = ", ".join(f"{name} = ?" for name in new)
    conn.execute(f"UPDATE bank_statement_line SET {assignments}, row_version = row_version + 1 "
                 "WHERE statement_line_id = ?", (*new.values(), request["record_id"]))


# B2 follow-up 4 (owner 12/04 15:12): the apply step captured once, at import. approve_line_change and
# approvals._own_applier both use this copy, so a module that rebinds bank_lines.apply_approved_change afterwards
# changes nothing Bank lines applies (a static test also flags any such rebinding from outside this module).
_APPLY = apply_approved_change


def _request_and_line(context, request_id):
    """The request and its line as they are now, once the person is authorized for bank.import_edit."""
    conn = read_connection(context.company_db_path)
    try:
        request = conn.execute("SELECT * FROM approval_request WHERE request_id = ?", (request_id,)).fetchone()
    finally:
        conn.close()
    if request is None or request["record_type"] != RECORD_TYPE:
        raise NotFoundError("That bank line change request does not exist")
    authorize(context, EDIT, record_type=RECORD_TYPE, record_id=request["record_id"])
    conn = read_connection(context.company_db_path)
    try:
        return request, _line(conn, request["record_id"])
    finally:
        conn.close()


def line_change_notice(context, request_id):
    """What the approver is told before approving: the notice of changes since filing, or None. Raises STALE or
    NOT_IN_REVIEW as approving would."""
    request, line = _request_and_line(context, request_id)
    return _assess(json.loads(request["change_json"]), line)[0]


def approve_line_change(context, request_id):
    """A person approves the change; when that completes the request, the change is applied as that person.
    Returns {'status': 'Approved' once applied or 'Pending' while more approvals are needed, 'notice': what changed on
    the line since filing, or None}."""
    if context.origin != "Human":
        deny(context, EDIT, record_type="approval_request", record_id=request_id, message=ONLY_A_PERSON_APPLIES)
    request, line = _request_and_line(context, request_id)
    change = json.loads(request["change_json"])
    notice, amount_now = _assess(change, line)
    # Owner 12/04 03:00: the limit is checked again against the amount on the line now, not the amount at filing.
    check_approval_limit(context, DOCUMENT_TYPE, amount_now, request["project_id"],
                         record_type="approval_request", record_id=request_id,
                         not_counted=approvals._not_counted(context, dict(request)))
    status = approvals.approve_and_apply(context, request_id, on_approved=_APPLY, note=notice,
                                         apply_args={"seen_version": line["row_version"]})
    return {"status": status, "notice": notice}
