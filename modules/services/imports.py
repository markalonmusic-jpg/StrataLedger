"""Imports: a batch is staged for review, and only a person accepts it (B2 item 3).

The smallest service the services-only boundary needs here (docs/services_boundary_map.md section 4; owner
2026-12-02 14:40 answer 3, a planning reading: "an import the assistant starts stops at the review step. Nothing is
saved until a person accepts it, and the accept runs as that person").

* stage_import: writes the batch and its rows to the staging tables only (import_batch 'In review',
  staged_transaction 'New'), with import.run. The assistant may call it (import.run is on AGENT_ALLOWED); its rows are
  marked origin 'Agent' and the baseline's review-only guards stop them there. Nothing reaches the books.
* accept_import: only a person (Human origin; the assistant and an importer are refused and the refusal is logged),
  with import.approve, under their own context: the batch becomes 'Approved' and each row 'Approved' with the
  person's user id and time (approved_by, approved_at). Posting an accepted batch comes with the import area's
  posting service (not built here).

Bank statement files are not staged here: they carry a file hash and their own tie-out rules (Area 12), and come
with the bank statement import service.
"""
from modules.services.authz import authorize, deny
from modules.services.errors import NotFoundError, ValidationError
from modules.services.tx import write_transaction

RUN = "import.run"
APPROVE = "import.approve"
BATCH_TYPES = ("Payroll run", "Card transactions", "Bills", "Reimbursements", "Labor Accrual")
TXN_TYPES = ("Card purchase", "Bill", "Bill payment", "Reimbursement", "Statement payment", "Refund",
             "Labor Accrual Adjustment")
ONLY_A_PERSON_ACCEPTS = "Only a person can accept an import; sign in and review it yourself."
NOT_IN_REVIEW = "This import is not waiting for review."


def _origin(context):
    return "Agent" if context.origin == "Agent" else "Human"


def _checked_rows(rows):
    checked = []
    for number, row in enumerate(rows or (), start=1):
        amount = row.get("amount_cents")
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise ValidationError(f"Row {number}: the amount must be a whole number of cents.")
        if row.get("txn_type") not in TXN_TYPES:
            raise ValidationError(f"Row {number}: choose a transaction type.")
        checked.append({"txn_type": row["txn_type"], "txn_date": row.get("txn_date"),
                        "vendor_name": row.get("vendor_name"), "description": row.get("description"),
                        "amount_cents": amount})
    if not checked:
        raise ValidationError("An import needs at least one row.")
    return checked


def stage_import(context, batch_type, rows, *, file_name=None):
    """Stage a batch for review; returns its batch id. Nothing posts and nothing is approved."""
    if batch_type not in BATCH_TYPES:
        raise ValidationError("Choose what kind of import this is.")
    checked = _checked_rows(rows)
    authorize(context, RUN, record_type="import_batch")
    origin = _origin(context)
    with write_transaction(context.company_db_path, context) as conn:
        batch_id = conn.execute(
            "INSERT INTO import_batch (batch_type, file_name, imported_at, total_cents, status, origin) "
            "VALUES (?, ?, ?, ?, 'In review', ?) RETURNING batch_id",
            (batch_type, file_name, context.now, sum(r["amount_cents"] for r in checked), origin)).fetchone()[0]
        for row in checked:
            conn.execute(
                "INSERT INTO staged_transaction (batch_id, txn_type, txn_date, vendor_name, description, "
                "amount_cents, status, origin) VALUES (?, ?, ?, ?, ?, ?, 'New', ?)",
                (batch_id, row["txn_type"], row["txn_date"], row["vendor_name"], row["description"],
                 row["amount_cents"], origin))
    return batch_id


def accept_import(context, batch_id):
    """A person accepts a staged batch after review, as themselves. Returns the number of rows accepted."""
    if context.origin != "Human":
        deny(context, APPROVE, record_type="import_batch", record_id=batch_id, message=ONLY_A_PERSON_ACCEPTS)
    authorize(context, APPROVE, record_type="import_batch", record_id=batch_id)
    with write_transaction(context.company_db_path, context) as conn:
        batch = conn.execute("SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,)).fetchone()
        if batch is None:
            raise NotFoundError("That import does not exist")
        if batch["status"] not in ("Imported", "In review"):
            raise ValidationError(NOT_IN_REVIEW)
        accepted = conn.execute(
            "UPDATE staged_transaction SET status = 'Approved', approved_by = ?, approved_at = ? "
            "WHERE batch_id = ? AND status IN ('New', 'Coded', 'Matched')",
            (context.user_id, context.now, batch_id)).rowcount
        conn.execute("UPDATE import_batch SET status = 'Approved' WHERE batch_id = ?", (batch_id,))
    return accepted
