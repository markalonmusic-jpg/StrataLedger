"""Security Phase 1 hand check, service layer (owner v105: no desktop screen is built for settings).

Every sign-in type: the Master and each company role. Summit is the world's PARENT file, Westline the unrelated
OTHER file. Starter roles come from role_templates; "Sales Rep" and "Operations" use the nearest starter roles
(Sales, Warehouse) because the templates have no role of those exact names. No password in this file is a real one.
"""
import pytest

from modules.services import auth, companies, company_settings as cs, contacts, ledger, role_templates, time_entries, users
from modules.services.errors import AuthenticationError, PermissionDeniedError
from tests.authz_world import PASSWORD, world  # noqa: F401  (fixture)

SUMMIT, WESTLINE = "PARENT", "OTHER"
NEW = "a brand new passphrase"
ROLES = {"Admin": "Admin", "Accountant": "Accountant", "Sales Rep": "Sales", "Operations": "Warehouse",
         "Viewer": "Viewer"}


def install_role(world, company, code):
    if world.rows(company, "SELECT 1 FROM role WHERE role_code = ?", (code,)):    # the baseline seeds Admin
        return
    permissions = () if code == "Admin" else sorted(role_templates.permissions_for(code))
    world.role(company, code, permissions)


@pytest.fixture
def person(world):
    """Build a user with `label`'s role in Summit and no access to Westline."""
    def make(label, username=None):
        code = ROLES[label]
        install_role(world, SUMMIT, code)
        user_id = world.user(username or label.lower().replace(" ", "_"))
        world.grant(user_id, SUMMIT, code)
        return user_id
    return make


def denied(world, company):
    return [e for e in world.events(company) if e["event_type"] == "Denied"]


# --- 2. Settings across two companies in one session ------------------------------------------------------------

def test_admin_in_summit_saves_a_setting_and_the_same_person_as_viewer_in_westline_is_refused(world):
    world.settings(SUMMIT)
    world.settings(WESTLINE)
    install_role(world, SUMMIT, "Admin")
    install_role(world, WESTLINE, "Viewer")
    user_id = world.user("jamie")
    world.grant(user_id, SUMMIT, "Admin")
    world.grant(user_id, WESTLINE, "Viewer")
    session = world.session(user_id)

    summit = companies.open_company(session, world.company_id(SUMMIT))
    cs.update_setting(summit, "require_separate_approver", True)
    assert world.rows(SUMMIT, "SELECT require_separate_approver FROM company_settings")[0][
        "require_separate_approver"] == 1

    westline = companies.open_company(session, world.company_id(WESTLINE))      # same session, new company
    before_settings = world.rows(WESTLINE, "SELECT * FROM company_settings")
    before_audit = world.rows(WESTLINE, "SELECT * FROM audit_log")
    with pytest.raises(PermissionDeniedError):
        cs.update_setting(westline, "require_separate_approver", True)
    assert world.rows(WESTLINE, "SELECT * FROM company_settings") == before_settings
    assert world.rows(WESTLINE, "SELECT * FROM audit_log") == before_audit
    assert [e["permission_code"] for e in denied(world, WESTLINE)] == ["company.settings"]


# --- 3. Every sign-in type ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("label", list(ROLES))
def test_role_signs_in_and_a_wrong_password_is_refused(world, person, label):
    user_id = person(label)
    session = auth.login(world.master, label.lower().replace(" ", "_"), PASSWORD)
    assert (session.user_id, session.is_master) == (user_id, False)
    with pytest.raises(AuthenticationError):
        auth.login(world.master, label.lower().replace(" ", "_"), "not the password!!")


def test_master_signs_in_and_a_wrong_password_is_refused(world):
    user_id = world.user("owner", master=True)
    assert auth.login(world.master, "owner", PASSWORD).is_master
    with pytest.raises(AuthenticationError):
        auth.login(world.master, "owner", "not the password!!")
    assert user_id


@pytest.mark.parametrize("label", list(ROLES))
def test_role_changes_its_password(world, person, label):
    name = label.lower().replace(" ", "_")
    auth.change_password(world.session(person(label)), PASSWORD, NEW)
    auth.login(world.master, name, NEW)
    with pytest.raises(AuthenticationError):
        auth.login(world.master, name, PASSWORD)


def test_master_changes_its_password_with_the_recovery_code(world):
    created = auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    auth.change_master_password(auth.login(world.master, "owner", PASSWORD), PASSWORD, created.recovery_code, NEW)
    auth.login(world.master, "owner", NEW)


@pytest.mark.parametrize("label", [r for r in ROLES if r != "Admin"])
def test_company_admin_resets_a_role_and_the_master_resets_anyone(world, person, label):
    target = person(label)
    admin = world.user("boss")
    install_role(world, SUMMIT, "Admin")
    world.grant(admin, SUMMIT, "Admin")
    owner = world.user("owner", master=True)
    first = users.reset_password(world.session(admin), target)
    assert auth.login(world.master, label.lower().replace(" ", "_"), first.temporary_password).must_change_password
    second = users.reset_password(world.session(owner), target)
    assert auth.login(world.master, label.lower().replace(" ", "_"), second.temporary_password).must_change_password


def test_only_the_master_resets_an_admin(world, person):
    target = person("Admin")
    other = person("Accountant")
    with pytest.raises(PermissionDeniedError):
        users.reset_password(world.session(other), target)
    users.reset_password(world.session(world.user("owner", master=True)), target)


def test_master_recovery_code_resets_the_master_password(tmp_path):
    master = tmp_path / "m.db"
    created = auth.create_first_master(master, "owner", PASSWORD, "Ann", "Owner", "ann@x.test")
    auth.recover_master(master, created.recovery_code, NEW)
    auth.login(master, "owner", NEW)
    with pytest.raises(AuthenticationError):
        auth.login(master, "owner", PASSWORD)


@pytest.mark.parametrize("label", list(ROLES))
def test_role_opens_its_company_and_is_refused_one_it_does_not_belong_to(world, person, label):
    user_id = person(label)
    session = world.session(user_id)
    assert companies.open_company(session, world.company_id(SUMMIT)).company_id == world.company_id(SUMMIT)
    with pytest.raises(PermissionDeniedError):
        companies.open_company(session, world.company_id(WESTLINE))
    assert [e["user_id"] for e in denied(world, WESTLINE)] == [user_id]


def test_master_opens_every_company(world):
    session = world.session(world.user("owner", master=True))
    for company in (SUMMIT, WESTLINE):
        assert companies.open_company(session, world.company_id(company)).company_id == world.company_id(company)


@pytest.mark.parametrize("first,second", [("Admin", "Viewer"), ("Viewer", "Admin"), ("Accountant", "Sales Rep"),
                                          ("Operations", "Accountant")])
def test_switching_companies_in_one_session_picks_up_the_new_role(world, first, second):
    install_role(world, SUMMIT, ROLES[first])
    install_role(world, WESTLINE, ROLES[second])
    user_id = world.user("jamie")
    world.grant(user_id, SUMMIT, ROLES[first])
    world.grant(user_id, WESTLINE, ROLES[second])
    session = world.session(user_id)
    for company, label in ((SUMMIT, first), (WESTLINE, second), (SUMMIT, first)):
        context = companies.open_company(session, world.company_id(company))
        world.settings(company)
        try:
            cs.update_setting(context, "require_separate_approver", True)
            allowed = True
        except PermissionDeniedError:
            allowed = False
        assert allowed == (label == "Admin"), (company, label)


# --- 5. Viewer denials on the clean tree -----------------------------------------------------------------------------

def test_viewer_is_refused_payroll_customer_creation_and_journal_posting(world, person):
    viewer = person("Viewer")
    context = world.ctx(viewer, SUMMIT)
    [employee] = world.rows(SUMMIT, "INSERT INTO contact (name, is_employee) VALUES ('Pat', 1) RETURNING contact_id")
    before = {t: world.rows(SUMMIT, f"SELECT * FROM {t}") for t in ("time_entry", "contact", "journal_entry",
                                                                    "audit_log")}
    with pytest.raises(PermissionDeniedError):
        time_entries.create_time_entry(context, contact_id=employee["contact_id"], hours="8", wage_cents="20000",
                                       burden_cents="3000")
    with pytest.raises(PermissionDeniedError):
        contacts.create_contact(context, "New Customer", is_customer=True)
    with pytest.raises(PermissionDeniedError):
        ledger.post_journal_entry(context, 1)
    for table, rows in before.items():
        assert world.rows(SUMMIT, f"SELECT * FROM {table}") == rows, table
    assert {e["permission_code"] for e in denied(world, SUMMIT)} >= {"time.enter"}
    assert len(denied(world, SUMMIT)) == 3
