"""The built actions: thin adapters over today's services (3.1-B). No business logic here.

Each handler takes (call, params): `call` is the dispatcher's ApiCall (the person, the context, the registry),
`params` the input already parsed against the row's input shape. It returns data matching the output shape.

Planning reading (12/05 01:45): company.list is adapted to company groups when that branch merges.
"""
from modules.api import navigation
from modules.api.registry import Action
from modules.services import auth, authz, companies
from modules.services.errors import NotFoundError
from modules.services.permissions import APPROVE_PERMISSION, PERMISSIONS


# --- session.signin --------------------------------------------------------------------------------------------------

def signin(call, params):
    session = auth.login(call.master_db_path, params["username"], params["password"])
    call.holder.sign_in(session)
    return {"user_id": session.user_id, "username": session.username, "first_name": session.first_name,
            "is_master": session.is_master, "must_change_password": session.must_change_password,
            "backup_codes_prompt": session.backup_codes_prompt}


SIGNIN = Action(
    name="session.signin", service="auth.login", permission="-", sub_phase="3.1", writes=True, scope="none",
    input={"username": "text", "password": "secret"},
    output={"user_id": "id", "username": "str", "first_name": "str", "is_master": "bool",
            "must_change_password": "bool", "backup_codes_prompt": "bool"},
    handler=signin, pages=("app.html", "login.html"))


# --- session.capabilities --------------------------------------------------------------------------------------------

def _allowed(action, call):
    """May this person call this built action now? The page hides what is not allowed; services still refuse."""
    if not action.built:
        return False
    if action.permission == "-":
        return True
    if call.session is None:
        return False
    if call.user is not None and call.user["must_change_password"] == 1:
        return action.password_change_pending_ok
    if action.permission in ("signed_in", "own"):
        return True
    if action.permission == "master":
        return call.user is not None and call.user["is_master"] == 1
    _, company = call.holder.snapshot()
    if action.permission == "per_document" and company is not None:
        # The code depends on the request's document type; the page shows the action when the person may approve
        # any type. The service (approvals.approve / reject) checks the real code for the one request.
        context = companies.action_context(company)
        return any(authz.is_allowed(context, code) for code in APPROVE_PERMISSION.values())
    if action.permission in PERMISSIONS and company is not None:
        return authz.is_allowed(companies.action_context(company), action.permission)
    return False


def capabilities(call, params):
    page = params["page"]
    if not call.registry.has_page(page):
        raise NotFoundError("This screen is not part of the app.")
    allowed = sorted(a.name for a in call.registry.actions_for_page(page) if _allowed(a, call))
    return {"page": page, "signed_in": call.session is not None, "allowed_actions": allowed,
            "live_areas": navigation.live_areas()}


CAPABILITIES = Action(
    name="session.capabilities", service="authz.is_allowed (per registered action)", permission="-",
    sub_phase="3.1", writes=False, scope="none", password_change_pending_ok=True,
    input={"page": "text"},
    output={"page": "str", "signed_in": "bool", "allowed_actions": ["str"], "live_areas": ["str"]},
    handler=capabilities, pages=("app.html",))


# --- company.list ----------------------------------------------------------------------------------------------------

def company_list(call, params):
    rows = companies.list_companies(call.session)          # archived companies hidden (S9)
    return {"companies": [{"company_id": r["company_id"], "company_code": r["company_code"],
                           "legal_name": r["legal_name"], "parent_company_id": r["parent_company_id"]}
                          for r in rows]}


COMPANY_LIST = Action(
    name="company.list", service="companies.list_companies", permission="signed_in", sub_phase="3.1",
    writes=False, scope="session",
    input={},
    output={"companies": [{"company_id": "id", "company_code": "str", "legal_name": "str",
                           "parent_company_id": "id?"}]},
    handler=company_list, pages=("app.html",))


# --- task.cancel (long calls; spike notes 2f) -------------------------------------------------------------------------

def task_cancel(call, params):
    return {"cancelled": call.dispatcher.cancel_task(params["task_id"])}


TASK_CANCEL = Action(
    name="task.cancel", service="(API layer: stops a long call between steps)", permission="-", sub_phase="3.1",
    writes=False, scope="none", control=True, password_change_pending_ok=True,
    input={"task_id": "text"}, output={"cancelled": "bool"},
    handler=task_cancel, pages=("app.html",))


BUILT = (SIGNIN, CAPABILITIES, COMPANY_LIST, TASK_CANCEL)
