"""Time entries with wages (security Phase 1, AA-01 / AI-01; docs/security/security_findings_2026-11-28.md).

The legacy payroll screen saves through here, so the check is the person's role in the open company. Entering a
row needs time.enter, and because the row carries wage and burden amounts it also needs payroll.view
(docs/roles_permissions_design.md: "wages and payroll need payroll.view"; owner, 2026-11-28). The work date is the
context's company date. Area locks on Payroll are security Phase 3 (AI-02, INV-PL1), not checked here yet.
"""
import math

from modules.services.authz import authorize
from modules.services.errors import NotFoundError, ValidationError
from modules.services.tx import write_transaction

__all__ = ["create_time_entry"]

ENTER_PERMISSION = "time.enter"
WAGES_PERMISSION = "payroll.view"


def _whole_number(value, sentence, *, minimum):
    text = str(value if value is not None else "").strip()
    if not text.isdigit() and not (text.startswith("-") and text[1:].isdigit()):
        raise ValidationError(sentence)
    number = int(text)
    if number < minimum:
        raise ValidationError(sentence)
    return number


def _hours(value):
    sentence = "Enter the hours worked as a number above zero, for example 7.5."
    try:
        hours = float(str(value if value is not None else "").strip())
    except ValueError:
        raise ValidationError(sentence) from None
    if not math.isfinite(hours) or hours <= 0:
        raise ValidationError(sentence)
    return hours


def create_time_entry(context, contact_id, hours, wage_cents, burden_cents):
    """Record one day of time for an employee contact. Returns the time_entry_id.

    Values may be numbers or the text typed on the screen. Money is whole cents, zero or more.
    """
    contact_id = _whole_number(contact_id, "Enter the employee's contact number.", minimum=1)
    hours = _hours(hours)
    wage_cents = _whole_number(wage_cents, "Enter the gross wage in whole cents, for example 20000.", minimum=0)
    burden_cents = _whole_number(burden_cents, "Enter the tax burden in whole cents, for example 3000.", minimum=0)
    authorize(context, ENTER_PERMISSION, record_type="time_entry")
    authorize(context, WAGES_PERMISSION, record_type="time_entry")
    with write_transaction(context.company_db_path, context) as conn:
        if conn.execute("SELECT 1 FROM contact WHERE contact_id = ?", (contact_id,)).fetchone() is None:
            raise NotFoundError("No contact has that number; check the employee's contact number.")
        return conn.execute(
            "INSERT INTO time_entry (contact_id, work_date, hours, wage_cents, burden_cents, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?) RETURNING time_entry_id",
            (contact_id, context.today, hours, wage_cents, burden_cents, context.now),
        ).fetchone()[0]
