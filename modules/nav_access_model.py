"""Which pages the signed-in person may open in the OPEN company, and the role line under their name.

Security Phase 1 (docs/security/security_findings_2026-11-28.md, AA-01): the sidebar and the screens ask the
person's roles in the open company through authz, never the login's global legacy role. The services still check
again at the point of use; this only decides what is listed and refuses a screen before it is drawn.
No Tk here.
"""
from modules.services import authz
from modules.services.errors import ValidationError

# page_key -> groups of permission codes. The page opens when, for every group, the person holds at least one code
# in it. A page not listed here (Home) opens for everyone signed in to the company. Owner, 2026-11-28.
CUSTOMER_READ = ("ar.view", "customer.manage")
PAGE_PERMISSIONS = {
    "customers.dashboard": (CUSTOMER_READ,),
    "customers.list": (CUSTOMER_READ,),
    "payroll": (("time.enter",), ("payroll.view",)),
}
OPEN_A_COMPANY = "Open a company first."
NO_ACCESS = "No access"


def can_open(context, page_key):
    """True when the person may open the page in the context's company. No logging."""
    if context is None:
        return False
    return all(any(authz.is_allowed(context, code) for code in group) for group in PAGE_PERMISSIONS.get(page_key, ()))


def require_open(context, page_key):
    """Refuse a page the person may not open: the denial is logged for the first code of the group they lack."""
    if context is None:
        raise ValidationError(OPEN_A_COMPANY)
    for group in PAGE_PERMISSIONS.get(page_key, ()):
        held = next((code for code in group if authz.is_allowed(context, code)), group[0])
        authz.authorize(context, held)


def role_label(context):
    """The user card's role line: Master, the role codes held in the open company, or "No access"."""
    if context is None:
        return NO_ACCESS
    access = authz.current_access(context)
    if access.is_master:
        return "Master"
    return ", ".join(access.role_codes) or NO_ACCESS
