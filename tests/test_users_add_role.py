"""users.add_role: one more role in a company (owner 12/04 21:22, seed re-extract part 4). It follows set_role's
rules: company.users.manage in the target company, never the Master, an unknown or inactive role refused, the Admin
role only from the Master, the privilege ceiling, an archived company refused; an audit row names the added role,
user and company; a role already held is a no-op with no audit row."""
import json

import pytest

from modules.services import authz, permissions, users
from modules.services.errors import NotFoundError, PermissionDeniedError, ValidationError
from tests.authz_world import world  # noqa: F401  (fixture)
from tests.test_users_access import can, org  # noqa: F401  (fixture)


def role_rows(world, user_id, company_id):
    return sorted(r["role_code"] for r in world.master_rows(
        "SELECT role_code FROM user_company_role WHERE user_id = ? AND company_id = ?", (user_id, company_id)))


def roles(world, user_id, company):
    return authz.current_access(world.ctx(user_id, company)).role_codes


def snapshot(world):
    """Everything add_role could write."""
    return [world.master_rows(f"SELECT * FROM {table} ORDER BY rowid")
            for table in ("user_company_role", "user_company_access", "audit_log")]


def role_audit(world):
    return [dict(json.loads(r["new_value"]), actor=r["user_id"]) for r in world.master_rows(
        "SELECT user_id, new_value FROM audit_log WHERE table_name = 'user_company_role' AND action = 'Insert' "
        "ORDER BY log_id")]


# --- A second role: both are present -----------------------------------------------------------------------

def test_a_second_role_keeps_the_first_and_both_take_effect(world, org):
    parent = org["cid"]("PARENT")
    assert users.add_role(org["s"]("master"), org["staff"], parent, "Broad") == {"added_roles": ["Broad"]}
    assert role_rows(world, org["staff"], parent) == ["Broad", "Viewer"]
    assert roles(world, org["staff"], "PARENT") == ("Broad", "Viewer")
    assert can(world, org["staff"], "PARENT", "je.post") and can(world, org["staff"], "PARENT", "ledger.view")
    grant = world.master_rows("SELECT role_code, access_mode FROM user_company_access WHERE user_id = ? "
                              "AND company_id = ?", (org["staff"], parent))
    assert grant == [{"role_code": "Viewer", "access_mode": "Grant"}]                 # the Grant row is unchanged


def test_a_third_role_adds_one_row(world, org):
    parent = org["cid"]("PARENT")
    users.add_role(org["s"]("master"), org["staff"], parent, "Broad")
    users.add_role(org["s"]("master"), org["staff"], parent, "UserMgr")
    assert role_rows(world, org["staff"], parent) == ["Broad", "UserMgr", "Viewer"]
    assert [a["role_code"] for a in role_audit(world)] == ["Broad", "Viewer", "UserMgr"]


def test_a_user_manager_may_add_a_role_its_roles_cover(world, org):
    users.add_role(org["s"]("mgr"), org["staff"], org["cid"]("PARENT"), "Same")
    assert roles(world, org["staff"], "PARENT") == ("Same", "Viewer")


# --- Each refusal, with nothing written ------------------------------------------------------------------------

def _archived(world, org):
    world.set_company_active("PARENT", False)
    return org["s"]("master"), org["staff"], org["cid"]("PARENT"), "Broad"


REFUSALS = {
    "the Master as the target": (ValidationError,
                                 lambda w, o: (o["s"]("master"), o["master"], o["cid"]("PARENT"), "Viewer")),
    "Admin from an Admin": (PermissionDeniedError,
                            lambda w, o: (o["s"]("admin"), o["staff"], o["cid"]("PARENT"), "Admin")),
    "a broader role than the granter's": (PermissionDeniedError,
                                          lambda w, o: (o["s"]("mgr"), o["staff"], o["cid"]("PARENT"), "Broad")),
    "an archived company": (PermissionDeniedError, _archived),
    "an unknown role": (NotFoundError, lambda w, o: (o["s"]("master"), o["staff"], o["cid"]("PARENT"), "Nope")),
    "a role of another company": (NotFoundError,
                                  lambda w, o: (o["s"]("master"), o["client"], o["cid"]("OTHER"), "UserMgr")),
    "an inactive role": (ValidationError, lambda w, o: (w.set_role_active("PARENT", "Broad", False),
                                                        (o["s"]("master"), o["staff"], o["cid"]("PARENT"),
                                                         "Broad"))[1]),
    "no users.manage": (PermissionDeniedError,
                        lambda w, o: (o["s"]("staff"), o["admin2"], o["cid"]("PARENT"), "Viewer")),
    "outside the Admin's companies": (PermissionDeniedError,
                                      lambda w, o: (o["s"]("admin"), o["client"], o["cid"]("OTHER"), "Viewer")),
    "no Grant row": (NotFoundError, lambda w, o: (o["s"]("master"), o["admin2"], o["cid"]("PARENT"), "Viewer")),
    "a Deny row": (NotFoundError, lambda w, o: (w.grant(o["admin2"], "PARENT", None, mode="Deny"),
                                                (o["s"]("master"), o["admin2"], o["cid"]("PARENT"), "Viewer"))[1]),
}


@pytest.mark.parametrize("case", REFUSALS, ids=REFUSALS.keys())
def test_each_refusal_writes_nothing(world, org, case):
    error, arrange = REFUSALS[case]
    args = arrange(world, org)
    before = snapshot(world)
    with pytest.raises(error):
        users.add_role(*args)
    assert snapshot(world) == before


@pytest.mark.parametrize("case", ["Admin from an Admin", "a broader role than the granter's", "the Master as the target",
                                  "an unknown role", "no Grant row"])
def test_set_role_refuses_the_same_cases(world, org, case):
    """The refusals are set_role's own (the Master: set_role finds no Grant row for it)."""
    error, arrange = REFUSALS[case]
    args = arrange(world, org)
    with pytest.raises(PermissionDeniedError if error is PermissionDeniedError else (NotFoundError, ValidationError)):
        users.set_role(*args)


def test_only_the_master_adds_the_admin_role(world, org):
    users.add_role(org["s"]("master"), org["staff"], org["cid"]("PARENT"), "Admin")
    assert can(world, org["staff"], "PARENT", "company.settings")


# --- The audit row ------------------------------------------------------------------------------------------

def test_the_audit_row_names_the_added_role_user_and_company_and_the_actor(world, org):
    parent = org["cid"]("PARENT")
    world.add_roles(org["staff"], "PARENT", "Viewer")                     # already a role row: one row written
    users.add_role(org["s"]("admin"), org["staff"], parent, "Broad")
    [row] = role_audit(world)[-1:]
    assert (row["role_code"], row["user_id"], row["company_id"], row["actor"]) == (
        "Broad", org["staff"], parent, org["admin"])
    assert row["granted_by"] == org["admin"] and row["granted_at"]


def test_the_first_added_role_also_writes_the_grant_role_as_a_row(world, org):
    """MR2: once a user has role rows they are the roles, so the Grant row's role becomes a row too, logged."""
    users.add_role(org["s"]("admin"), org["staff"], org["cid"]("PARENT"), "Broad")
    assert sorted(a["role_code"] for a in role_audit(world)) == ["Broad", "Viewer"]
    assert {a["actor"] for a in role_audit(world)} == {org["admin"]}


# --- A role already held is a no-op -------------------------------------------------------------------------

@pytest.mark.parametrize("as_a_row", [False, True], ids=["the Grant row's role", "a role row"])
def test_adding_a_role_already_held_writes_nothing(world, org, as_a_row):
    if as_a_row:
        world.add_roles(org["staff"], "PARENT", "Viewer", "Broad")
    before = snapshot(world)
    assert users.add_role(org["s"]("master"), org["staff"], org["cid"]("PARENT"), "Viewer") == {"added_roles": []}
    assert snapshot(world) == before


# --- The Agent ----------------------------------------------------------------------------------------------

def test_users_manage_is_not_an_agent_code(world, org):
    assert users.USERS_MANAGE not in permissions.AGENT_ALLOWED
    with pytest.raises(PermissionDeniedError):
        authz.authorize(world.ctx(org["admin"], "PARENT", origin="Agent"), users.USERS_MANAGE)


@pytest.mark.parametrize("service", ["set_role", "add_role"])
def test_the_agent_cannot_call_it_any_more_than_set_role(world, org, service):
    """The user services take a signed-in session, which the assistant never has; an Agent context is refused by
    both, with nothing written."""
    before = snapshot(world)
    with pytest.raises(AttributeError):
        getattr(users, service)(world.ctx(org["admin"], "PARENT", origin="Agent"), org["staff"],
                                org["cid"]("PARENT"), "Broad")
    assert snapshot(world) == before
