"""Patch 14 role codes (owner 12/04 06:35; sensitivity owner 12/05 01:50): period.lock and je.reclassify are
sensitive (never the assistant's, a person's own sign-in); payapp.subcontractor.view is not."""
import pytest

from modules.services import authz, permissions, role_templates as rt
from modules.services.errors import PermissionDeniedError
from tests.authz_world import world  # noqa: F401  (fixture)

NEW_CODES = {
    "period.lock": ("Periods", True, {"Controller"}),
    "je.reclassify": ("Ledger", True, {"Controller", "Accountant"}),
    "payapp.subcontractor.view": ("Pay applications", False, {"Controller", "AP Clerk", "Project Manager"}),
}
SENSITIVE_NEW = sorted(code for code, (_, sensitive, _) in NEW_CODES.items() if sensitive)


def test_the_registry_holds_exactly_92_codes():
    assert len(permissions.PERMISSIONS) == 92


@pytest.mark.parametrize("code", sorted(NEW_CODES))
def test_each_code_exists_with_its_module_and_sensitivity(code):
    module, sensitive, _ = NEW_CODES[code]
    assert permissions.PERMISSIONS[code].module == module
    assert permissions.PERMISSIONS[code].is_sensitive is sensitive


@pytest.mark.parametrize("code", sorted(NEW_CODES))
def test_each_code_is_held_by_exactly_its_starter_roles(code):
    _, _, holders = NEW_CODES[code]
    assert {role for role in rt.ROLES if code in rt.permissions_for(role)} == holders


@pytest.mark.parametrize("code", SENSITIVE_NEW)
def test_the_sensitive_codes_come_from_the_roles_sensitive_lists(code):
    _, _, holders = NEW_CODES[code]
    assert {role for role, data in rt.ROLES.items() if code in data["sensitive"]} == holders
    for levels in rt.MODULE_LEVELS.values():
        assert not any(code in codes for codes in levels.values())


@pytest.mark.parametrize("code", SENSITIVE_NEW)
def test_the_sensitive_codes_are_refused_to_the_agent_with_a_logged_denial(world, code):
    master = world.user("owner", master=True)
    admin = world.user("admin")
    world.grant(admin, "PARENT", "Admin")
    assert code not in permissions.AGENT_ALLOWED
    for user_id in (master, admin):
        with pytest.raises(PermissionDeniedError):
            authz.authorize(world.ctx(user_id, "PARENT", origin="Agent"), code)
    events = world.events("PARENT")
    assert [(e["actor_type"], e["event_type"], e["permission_code"], e["origin"]) for e in events] == [
        ("Agent", "Denied", code, "Agent")] * 2
    # the same person signed in themselves is allowed
    authz.authorize(world.ctx(admin, "PARENT"), code)


def test_payapp_subcontractor_view_is_not_sensitive_and_follows_the_view_rule(world):
    assert not permissions.PERMISSIONS["payapp.subcontractor.view"].is_sensitive
    # every non-sensitive *.view code is agent-allowed (test_permissions_registry), when the person holds it
    assert "payapp.subcontractor.view" in permissions.AGENT_ALLOWED
    clerk = world.user("clerk")
    world.role("PARENT", "AP Clerk", sorted(rt.permissions_for("AP Clerk")))
    world.grant(clerk, "PARENT", "AP Clerk")
    authz.authorize(world.ctx(clerk, "PARENT", origin="Agent"), "payapp.subcontractor.view")
    with pytest.raises(PermissionDeniedError):
        authz.authorize(world.ctx(clerk, "PARENT"), "je.reclassify")
