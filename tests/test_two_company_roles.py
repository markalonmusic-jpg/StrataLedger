"""Security Phase 1 (docs/security/security_findings_2026-11-28.md, AA-01 and AI-01): the legacy screens check the
person's role in the OPEN company, never a global role.

Jamie is Admin in Summit and Viewer in Westline. She can enter Summit payroll but not Westline payroll, by the
service, the sidebar or the assistant. Summit is the world's PARENT file and Westline its unrelated OTHER file.
"""
import importlib.machinery
import importlib.util
from pathlib import Path

import pytest

from modules import nav_access_model
from modules.services import contacts, time_entries, users
from modules.services.errors import NotFoundError, PermissionDeniedError, ValidationError
from tests.authz_world import world  # noqa: F401  (fixture)

SUMMIT, WESTLINE = "PARENT", "OTHER"
APP = Path(__file__).resolve().parent.parent / "app_strata.pyw"


@pytest.fixture
def jamie(world):
    world.role(WESTLINE, "Viewer", ["ledger.view", "ar.view"])
    world.role(WESTLINE, "Nothing", [])
    user_id = world.user("jamie")
    world.grant(user_id, SUMMIT, "Admin")
    world.grant(user_id, WESTLINE, "Viewer")
    return user_id


def employee(world, company):
    rows = world.rows(company, "INSERT INTO contact (name, is_employee) VALUES ('Pat', 1) RETURNING contact_id")
    return rows[0]["contact_id"]


def time_rows(world, company):
    return world.rows(company, "SELECT * FROM time_entry")


def entry(world, user_id, company, **overrides):
    values = dict(hours="8", wage_cents="20000", burden_cents="3000")
    values.update(overrides)
    if "contact_id" not in values:
        values["contact_id"] = employee(world, company)
    return time_entries.create_time_entry(world.ctx(user_id, company), **values)


# --- Payroll: time.enter and payroll.view in the open company ------------------------------------

def test_jamie_enters_summit_payroll(world, jamie):
    entry_id = entry(world, jamie, SUMMIT)
    [row] = time_rows(world, SUMMIT)
    assert row["time_entry_id"] == entry_id
    assert (row["hours"], row["wage_cents"], row["burden_cents"]) == (8.0, 20000, 3000)
    assert row["work_date"] == world.ctx(jamie, SUMMIT).today        # the context's date, not the clock


def audit_rows(world, company):
    return world.rows(company, "SELECT * FROM audit_log")


def test_jamie_cannot_enter_westline_payroll_and_the_denial_is_logged(world, jamie):
    contact_id = employee(world, WESTLINE)
    before = audit_rows(world, WESTLINE)
    with pytest.raises(PermissionDeniedError):
        entry(world, jamie, WESTLINE, contact_id=contact_id)
    assert time_rows(world, WESTLINE) == []
    assert audit_rows(world, WESTLINE) == before                  # the refusal wrote nothing but its access_event
    denied = [e for e in world.events(WESTLINE) if e["event_type"] == "Denied"]
    assert [e["permission_code"] for e in denied] == ["time.enter"]


@pytest.mark.parametrize("held, missing", [(["time.enter"], "payroll.view"), (["payroll.view"], "time.enter")])
def test_payroll_needs_both_time_enter_and_payroll_view(world, held, missing):
    world.role(WESTLINE, "Half", held)
    user_id = world.user("half")
    world.grant(user_id, WESTLINE, "Half")
    with pytest.raises(PermissionDeniedError):
        entry(world, user_id, WESTLINE)
    assert time_rows(world, WESTLINE) == []
    assert [e["permission_code"] for e in world.events(WESTLINE) if e["event_type"] == "Denied"] == [missing]


@pytest.mark.parametrize("field, value", [
    ("hours", ""), ("hours", "0"), ("hours", "-1"), ("hours", "eight"), ("hours", "nan"),
    ("wage_cents", "12.50"), ("wage_cents", "-1"), ("wage_cents", ""), ("burden_cents", "x"),
    ("contact_id", ""), ("contact_id", "abc"),
])
def test_time_entry_refuses_bad_values_and_writes_nothing(world, jamie, field, value):
    with pytest.raises(ValidationError):
        entry(world, jamie, SUMMIT, **{field: value})
    assert time_rows(world, SUMMIT) == []


def test_time_entry_for_a_vendor_contact_is_refused_logged_and_writes_nothing(world, jamie):
    [vendor] = world.rows(SUMMIT, "INSERT INTO contact (name, is_vendor, vendor_code) VALUES ('Supply Co', 1, 'VSU0001') "
                                  "RETURNING contact_id")
    before = audit_rows(world, SUMMIT)
    with pytest.raises(PermissionDeniedError) as caught:
        entry(world, jamie, SUMMIT, contact_id=vendor["contact_id"])
    assert str(caught.value) == time_entries.NOT_AN_EMPLOYEE
    assert time_rows(world, SUMMIT) == []
    assert audit_rows(world, SUMMIT) == before
    [denied] = [e for e in world.events(SUMMIT) if e["event_type"] == "Denied"]
    assert (denied["record_type"], denied["record_id"]) == ("contact", vendor["contact_id"])


def test_time_entry_for_a_missing_contact_is_refused(world, jamie):
    with pytest.raises(NotFoundError):
        entry(world, jamie, SUMMIT, contact_id=999999)
    assert time_rows(world, SUMMIT) == []


# --- Customer list: ar.view or customer.manage ------------------------------------------------------

def test_customer_list_follows_the_open_company(world, jamie):
    world.rows(WESTLINE, "INSERT INTO contact (name, is_customer, customer_code) VALUES ('Wren Co', 1, 'WR0001') "
                         "RETURNING contact_id")
    world.rows(WESTLINE, "INSERT INTO contact (name) VALUES ('Not a customer') RETURNING contact_id")
    assert contacts.list_customers(world.ctx(jamie, SUMMIT)) == []
    [row] = contacts.list_customers(world.ctx(jamie, WESTLINE))          # Viewer holds ar.view
    assert (row["name"], row["customer_code"], row["has_subscription"]) == ("Wren Co", "WR0001", False)


def test_customer_list_is_refused_without_either_code(world, jamie):
    user_id = world.user("nobody")
    world.grant(user_id, WESTLINE, "Nothing")
    with pytest.raises(PermissionDeniedError):
        contacts.list_customers(world.ctx(user_id, WESTLINE))
    assert [e["permission_code"] for e in world.events(WESTLINE) if e["event_type"] == "Denied"] == ["customer.manage"]


# --- Sidebar: pages and the role line come from the open company --------------------------------------

def test_pages_jamie_may_open_differ_by_company(world, jamie):
    summit, westline = world.ctx(jamie, SUMMIT), world.ctx(jamie, WESTLINE)
    for key in ("home", "customers.dashboard", "customers.list", "payroll"):
        assert nav_access_model.can_open(summit, key)
    assert nav_access_model.can_open(westline, "customers.list")
    assert not nav_access_model.can_open(westline, "payroll")
    with pytest.raises(PermissionDeniedError):
        nav_access_model.require_open(westline, "payroll")
    assert not nav_access_model.can_open(None, "payroll")


def test_role_line_names_the_role_in_the_open_company(world, jamie):
    assert nav_access_model.role_label(world.ctx(jamie, SUMMIT)) == "Admin"
    assert nav_access_model.role_label(world.ctx(jamie, WESTLINE)) == "Viewer"
    master = world.user("owner", master=True)
    assert nav_access_model.role_label(world.ctx(master, WESTLINE)) == "Master"
    world.revoke(jamie, WESTLINE)
    assert nav_access_model.role_label(world.ctx(jamie, WESTLINE)) == "No access"


def test_legacy_global_role_no_longer_opens_anything(world, jamie):
    with world._master() as c:                     # the old free-text role said Admin everywhere
        c.execute("UPDATE app_user SET role = 'Admin' WHERE user_id = ?", (jamie,))
    assert not nav_access_model.can_open(world.ctx(jamie, WESTLINE), "payroll")


# --- The app: sidebar items, point-of-use check, assistant ---------------------------------------------

@pytest.fixture(scope="module")
def app_module():
    loader = importlib.machinery.SourceFileLoader("app_strata_for_two_company_roles", str(APP))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_sidebar_lists_payroll_only_where_jamie_may_open_it(world, jamie, app_module):
    from modules.sidebar import visible_items
    keys = lambda company: [i.page_key for i in visible_items(  # noqa: E731
        app_module.NAV_ITEMS, lambda key: nav_access_model.can_open(world.ctx(jamie, company), key))]
    assert "payroll" in keys(SUMMIT)
    assert "payroll" not in keys(WESTLINE)
    assert {"billing", "customers.create"}.isdisjoint(keys(SUMMIT))      # switched off until Phase 3


def _stand_in(app_module, context, opened=None, errors=None):
    class StandIn:
        may_open = app_module.App.may_open
        action_context = app_module.App.action_context
        show_payroll_view = app_module.App.show_payroll_view
        switch_customers_view = app_module.App.switch_customers_view
        workspace_content = None

        def set_active_nav(self, key):
            pass

        def set_breadcrumb(self, *parts):
            pass

    stand_in = StandIn()
    stand_in.context = context
    return stand_in


def test_the_payroll_screen_refuses_westline_at_the_point_of_use(world, jamie, app_module, monkeypatch):
    opened, errors = [], []
    monkeypatch.setattr(app_module, "render_payroll_view", lambda *a: opened.append("payroll"))
    monkeypatch.setattr(app_module, "show_error", lambda parent, title, message: errors.append(message))
    _stand_in(app_module, world.ctx(jamie, WESTLINE), opened, errors).show_payroll_view()
    assert opened == [] and len(errors) == 1
    _stand_in(app_module, world.ctx(jamie, SUMMIT), opened, errors).show_payroll_view()
    assert opened == ["payroll"] and len(errors) == 1


def test_a_refusal_is_logged_at_the_time_it_happens(world, jamie, app_module, monkeypatch):
    monkeypatch.setattr(app_module, "render_payroll_view", lambda *a: None)
    monkeypatch.setattr(app_module, "show_error", lambda *a: None)
    opened_at = "2020-01-01T00:00:00+00:00"                 # the context kept from when the company opened
    from dataclasses import replace
    _stand_in(app_module, replace(world.ctx(jamie, WESTLINE), now=opened_at)).show_payroll_view()
    [denied] = [e for e in world.events(WESTLINE) if e["event_type"] == "Denied"]
    assert denied["occurred_at"] != opened_at


@pytest.mark.parametrize("view", ["Dashboard", "Master"])
def test_the_customer_screens_refuse_a_person_without_either_code(world, jamie, app_module, monkeypatch, view):
    user_id = world.user("nobody")
    world.grant(user_id, WESTLINE, "Nothing")
    drawn, errors = [], []
    monkeypatch.setattr(app_module, "render_dashboard_flight_deck", lambda *a: drawn.append("dashboard"))
    monkeypatch.setattr(app_module, "render_customer_master_registry", lambda *a: drawn.append("list"))
    monkeypatch.setattr(app_module, "show_error", lambda parent, title, message: errors.append(message))
    _stand_in(app_module, world.ctx(user_id, WESTLINE)).switch_customers_view(view)
    assert drawn == [] and len(errors) == 1


def test_create_customer_is_switched_off_and_draws_nothing(world, jamie, app_module, monkeypatch):
    shown = []
    monkeypatch.setattr(app_module, "show_info", lambda parent, title, message: shown.append(message))
    monkeypatch.setattr(app_module, "show_error", lambda *a: shown.append("error"))
    _stand_in(app_module, world.ctx(jamie, SUMMIT)).switch_customers_view("Create", edit_id=1)
    assert shown == [app_module.SWITCHED_OFF_CUSTOMER_EDIT]


def test_the_assistant_opens_no_screen(world, jamie, app_module, monkeypatch):
    opened, said = [], []
    for name, value in list(vars(app_module).items()):
        if callable(value) and (getattr(value, "__module__", "") or "").startswith("modules.views_"):
            monkeypatch.setattr(app_module, name, lambda *a, **k: opened.append(name))

    class Entry:
        def get(self, *args):
            return "make an invoice for this client"

        def delete(self, *args):
            pass

        def configure(self, **kwargs):
            pass

    class StandIn:
        process_ai_instruction = app_module.App.process_ai_instruction
        chat_entry = Entry()
        chat_attachments = []
        context = world.ctx(jamie, WESTLINE)

        def render_chat_attachments(self):
            pass

        def add_chat_message(self, text, role, status=None):
            said.append(role)

    StandIn().process_ai_instruction()
    assert opened == []
    assert said == ["user", "assistant"]


# --- Profile: own record only, through the users service -------------------------------------------------

def test_profile_saves_own_name_and_email(world, jamie):
    users.update_own_profile(world.session(jamie), " Jamie ", "Reyes", "jamie.r@x.test")
    assert users.own_profile(world.session(jamie)) == {
        "username": "jamie", "first_name": "Jamie", "last_name": "Reyes", "email": "jamie.r@x.test"}
    [audit] = world.master_rows("SELECT action FROM audit_log WHERE table_name = 'app_user' AND action = 'Update'")
    assert audit["action"] == "Update"


def test_profile_refuses_another_users_email_with_the_neutral_message(world, jamie):
    world.user("other", email="taken@x.test")
    before = world.master_rows("SELECT * FROM audit_log")
    with pytest.raises(ValidationError) as caught:
        users.update_own_profile(world.session(jamie), "J", "R", "TAKEN@x.test")
    assert str(caught.value) == users.NEUTRAL_EMAIL
    assert world.master_rows("SELECT * FROM audit_log") == before
    assert users.own_profile(world.session(jamie))["email"] == "jamie@x.test"


def test_profile_keeps_own_email_and_validates(world, jamie):
    users.update_own_profile(world.session(jamie), "J", "R", "JAMIE@x.test")     # own address, new case
    with pytest.raises(ValidationError):
        users.update_own_profile(world.session(jamie), "", "R", "jamie@x.test")
    with pytest.raises(ValidationError):
        users.update_own_profile(world.session(jamie), "J", "R", "not-an-email")


def test_profile_refuses_an_inactive_user(world, jamie):
    session = world.session(jamie)
    world.set_user_active(jamie, False)
    before = world.master_rows("SELECT * FROM audit_log")
    with pytest.raises(PermissionDeniedError):
        users.update_own_profile(session, "J", "R", "jamie@x.test")
    assert world.master_rows("SELECT * FROM audit_log") == before
    with pytest.raises(PermissionDeniedError):
        users.own_profile(session)
