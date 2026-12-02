"""Slice "AI and vendor enablers", part 4: repo enablers (owner 2026-12-01 20:40; Playbook rules switch 2026-11-13).

- ServiceContext.as_agent(): a person's context for one assistant run, with the run id;
- one narrow permission to write Capture inbox drafts, on the agent's allowed list;
- invoice.create, bill.create, je.create and credit_memo.create off the agent's allowed list;
- "Playbook rules: create and change", a per-user switch an Admin or the Master turns on (off for everyone else).
"""
import pytest

import modules.database as database
from modules.services import permissions as p
from modules.services import role_templates as rt
from modules.services.context import ServiceContext
from modules.services.errors import ValidationError


def person(origin="Human"):
    return ServiceContext(user_id=5, company_id=1, origin=origin, company_db_path="c.db", master_db_path="m.db",
                          now="2026-12-02T09:00:00+00:00")


def test_as_agent_makes_the_persons_context_for_one_run():
    context = person()
    agent = context.as_agent(42)
    assert (agent.origin, agent.agent_run_id) == ("Agent", 42)
    assert (agent.user_id, agent.company_id, agent.now, agent.company_db_path) == (5, 1, context.now, "c.db")
    assert (context.origin, context.agent_run_id) == ("Human", None)  # the person's own context is unchanged


@pytest.mark.parametrize("run_id", [None, 0, -1, True, "42", 4.2])
def test_as_agent_needs_a_run_id(run_id):
    with pytest.raises(ValidationError):
        person().as_agent(run_id)


@pytest.mark.parametrize("origin", ["System", "Import", "Agent"])
def test_only_a_persons_context_starts_a_run(origin):
    with pytest.raises(ValidationError):
        person(origin).as_agent(42)


def test_an_agent_context_still_cannot_act_as_the_system():
    with pytest.raises(ValidationError):
        person().as_agent(42).as_system()


def test_the_capture_draft_code_is_narrow_and_agent_allowed():
    perm = p.PERMISSIONS["capture.draft"]
    assert not perm.is_sensitive and perm.description == "Write Capture inbox drafts"
    assert "capture.draft" in p.AGENT_ALLOWED
    # owner 12/02 07:15: every role that can sign in holds it, Viewer included; posting rights are unchanged
    assert [role for role in rt.ROLES if "capture.draft" not in rt.permissions_for(role)] == []
    assert "capture.draft" in rt.permissions_for("Viewer") and "je.post" not in rt.permissions_for("Viewer")


@pytest.mark.parametrize("code", ["invoice.create", "bill.create", "je.create", "credit_memo.create"])
def test_the_four_create_codes_are_off_the_agents_list(code):
    assert code in p.PERMISSIONS and code not in p.AGENT_ALLOWED


def test_the_playbook_rules_switch_is_in_the_registry_and_off_by_default():
    perm = p.PERMISSIONS["playbook.rules"]
    assert perm.description == "Create and change Playbook rules"
    assert "playbook.rules" not in p.AGENT_ALLOWED
    assert not [role for role in rt.ROLES if "playbook.rules" in rt.permissions_for(role)]  # only Admin, or a grant


def test_admin_holds_both_new_codes(fresh_company):
    conn = database.get_connection(fresh_company)
    try:
        held = {r[0] for r in conn.execute("SELECT permission_code FROM role_permission WHERE role_code = 'Admin'")}
        assert {"capture.draft", "playbook.rules"} <= held
    finally:
        conn.close()
