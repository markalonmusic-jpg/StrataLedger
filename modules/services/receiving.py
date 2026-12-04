"""Receiving: a person confirms a delivery ticket at the job site (B2 item 5).

The smallest service the services-only boundary needs here (docs/services_boundary_map.md section 4; owner
2026-12-02 14:40, "the delivery-ticket confirm running as the person"). The assistant may read a delivery ticket and
propose a receipt card; only a person with receiving.jobsite for the job confirms it, and the goods receipt is posted
under that person's context (origin Human, received_by their user id). receiving.jobsite is not on AGENT_ALLOWED, and
the baseline refuses goods_receipt writes under the Agent stamp as well.

Each line is a purchase order line and the quantity received; the unit cost is the PO line's (Area 9: stock and job
cost at actual PO cost, 4 decimals) and the amount is whole cents. The receipt's journal entry, the PO's received
status and the Capture inbox draft link come with the receiving area's full service (Phase 3 plan); this service
records the receipt only.
"""
from modules.services.authz import authorize, deny
from modules.services.errors import NotFoundError, ValidationError
from modules.services.tx import write_transaction

CONFIRM = "receiving.jobsite"
ONLY_A_PERSON_CONFIRMS = "Only a person can confirm a delivery; sign in and confirm it yourself."
OTHER_JOB = "This purchase order is for another job; confirm the delivery under that job, or ask its foreman."
NO_JOB = "This purchase order isn't for a job; confirm the delivery from Receiving instead."


def _quantity(value, number):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise ValidationError(f"Line {number}: the quantity received must be more than zero.")
    return float(value)


def _check_job(conn, po, po_id, project_id, lines):
    """B2 follow-up 2 (verifier P2): the job named must be the PO's. The PO's job, when set, and the job of every line
    received, when set, must be that job, and at least one of them must name it (receiving.jobsite was authorized for
    the job named, so this ties that check to the PO)."""
    ids = [line.get("po_line_id") for line in lines]
    jobs = {row["project_id"] for row in conn.execute(
        f"SELECT project_id FROM purchase_order_line WHERE po_id = ? AND po_line_id IN ({', '.join('?' * len(ids))})",
        (po_id, *ids))}
    jobs.add(po["project_id"])
    jobs.discard(None)
    if jobs - {project_id}:
        raise ValidationError(OTHER_JOB)
    if not jobs:
        raise ValidationError(NO_JOB)


def confirm_delivery_ticket(context, po_id, *, project_id, received_on, lines):
    """Post a Job site goods receipt for these PO lines as the person; returns the receipt id."""
    if context.origin != "Human":
        deny(context, CONFIRM, record_type="purchase_order", record_id=po_id, message=ONLY_A_PERSON_CONFIRMS)
    if project_id is None:
        raise ValidationError("Choose the job the delivery came to.")
    if not lines:
        raise ValidationError("Add at least one line received.")
    authorize(context, CONFIRM, project_id, record_type="purchase_order", record_id=po_id)
    with write_transaction(context.company_db_path, context) as conn:
        po = conn.execute("SELECT project_id FROM purchase_order WHERE po_id = ?", (po_id,)).fetchone()
        if po is None:
            raise NotFoundError("That purchase order does not exist")
        _check_job(conn, po, po_id, project_id, lines)
        receipt_id = conn.execute(
            "INSERT INTO goods_receipt (po_id, kind, project_id, received_on, received_by, status) "
            "VALUES (?, 'Job site', ?, ?, ?, 'Posted') RETURNING receipt_id",
            (po_id, project_id, received_on, context.user_id)).fetchone()[0]
        for number, line in enumerate(lines, start=1):
            po_line = conn.execute("SELECT unit_cost_hundredth_cents FROM purchase_order_line "
                                   "WHERE po_line_id = ? AND po_id = ?", (line.get("po_line_id"), po_id)).fetchone()
            if po_line is None:
                raise ValidationError(f"Line {number} is not on this purchase order.")
            quantity = _quantity(line.get("quantity"), number)
            unit = po_line["unit_cost_hundredth_cents"]
            conn.execute(
                "INSERT INTO goods_receipt_line (receipt_id, po_line_id, quantity, unit_cost_hundredth_cents, "
                "amount_cents) VALUES (?, ?, ?, ?, ?)",
                (receipt_id, line["po_line_id"], quantity, unit, round(quantity * unit / 100)))
    return receipt_id
