"""The placement review (2026-12-05, owner 12/05 12:50): area sub-phases, links, permission shapes, writes, per_document.

The registry's planned rows come from the repo copy of the page map through scripts/convert_page_map.py; these tests
hold the result to the owner's answers, so a wrong placement fails here instead of when its area builds.
"""
import importlib.util
import re
import uuid
from pathlib import Path

import pytest

from modules.api import planned_actions
from modules.api.dispatcher import Dispatcher
from modules.api.registry import SPECIAL_PERMISSIONS, SUB_PHASES, Action, build, default_registry, sub_phase_order
from modules.services import authz
from modules.services.permissions import AGENT_ALLOWED, APPROVE_PERMISSION, PERMISSIONS
from tests.api_envelope import result_of
from tests.authz_world import PASSWORD, world  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent
MAP = ROOT / "docs" / "phase3" / "page_action_map_sectionB.md"


def converter():
    spec = importlib.util.spec_from_file_location("convert_page_map", ROOT / "scripts" / "convert_page_map.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REGISTRY = default_registry()


# --- sub-phases -----------------------------------------------------------------------------------------------------

def test_each_pages_own_area_actions_are_no_later_than_the_page():
    """A page calls only actions of its own or an earlier sub-phase; a button into a later area is a link (LINKS)."""
    late = []
    for action in REGISTRY.actions.values():
        for page in action.pages:
            if sub_phase_order(action.sub_phase) > sub_phase_order(REGISTRY.page_sub_phases[page]):
                late.append((page, action.name, action.sub_phase, REGISTRY.page_sub_phases[page]))
    assert late == []


def test_a_link_is_a_button_for_a_later_area_and_never_a_call():
    links = planned_actions.LINKS
    assert len(links) == len(set(links)) and links
    for page, name, until in links:
        action = REGISTRY.get(name)
        assert action is not None and page in REGISTRY.page_sub_phases, (page, name)
        assert until == action.sub_phase, (page, name)
        assert sub_phase_order(until) > sub_phase_order(REGISTRY.page_sub_phases[page]), (page, name)
        assert page not in action.pages, (page, name)             # it is a link: the page never calls the action


def test_every_area_has_a_sub_phase_and_every_override_names_a_registered_action():
    script = converter()
    areas = {name.partition(".")[0] for name in REGISTRY.actions}
    assert areas - {"session", "task", "company"} <= set(script.AREA_SUB_PHASE) | {"task"}
    assert set(script.ACTION_SUB_PHASE) <= set(REGISTRY.actions)
    assert set(script.AREA_SUB_PHASE.values()) | set(script.ACTION_SUB_PHASE.values()) <= set(SUB_PHASES)


def placement_rows(heading):
    """The (name, from, to) rows of one table under '### Placements (2026-12-05)' in the page map."""
    text = MAP.read_text(encoding="utf-8").replace("\r\n", "\n")
    block = text.split("### Placements (2026-12-05)", 1)[1].split("\n### ", 1)[0]
    table = block.split(heading, 1)[1].split("\n\n", 1)[0] if heading else block
    return [tuple(c.strip(" `") for c in line.strip().strip("|").split("|")[:3])
            for line in table.splitlines() if line.startswith("| ") and not line.startswith("| ---")]


def test_the_maps_action_placements_are_the_registry_sub_phases():
    moves = placement_rows("| Action | From | To | Why |")
    assert len(moves) == 47
    assert [(n, t) for n, _, t in moves if REGISTRY.get(n).sub_phase != t] == []


def test_the_maps_page_placements_are_the_registry_sub_phases():
    for page, _, to in placement_rows("| Page | From | To | Why |"):
        if to == "dropped":
            assert page not in REGISTRY.page_sub_phases
        else:
            assert REGISTRY.page_sub_phases[page] == to


@pytest.mark.parametrize("page, sub_phase", [
    ("jobs.html", "3.3"), ("inventory-item.html", "3.11"), ("service-job.html", "3.12b"),
    ("service-quote-sign.html", "3.12b"), ("service-settings.html", "3.12b")])
def test_the_moved_pages(page, sub_phase):
    assert REGISTRY.page_sub_phases[page] == sub_phase


def test_a_non_product_page_is_dropped():
    assert "dashboard-builder.html" not in REGISTRY.page_sub_phases
    assert all("dashboard-builder.html" not in a.pages for a in REGISTRY.actions.values())
    assert len(planned_actions.PAGES) == 147


def test_jobs_page_has_the_minimal_job_record_in_3_3():
    on_jobs = {a.name: a.sub_phase for a in REGISTRY.actions_for_page("jobs.html")}
    assert on_jobs == {"job.create": "3.3", "job.export": "3.3", "job.list": "3.3", "job.update": "3.3"}
    assert {(p, n) for p, n, _ in planned_actions.LINKS if p == "jobs.html"} == {
        ("jobs.html", "pay_app.create"), ("jobs.html", "change_order.pco_create")}


def test_period_lock_can_reopen_and_unlock_in_3_4():
    names = {a.name for a in REGISTRY.actions_for_page("period-lock.html")}
    assert {"period.reopen", "period.unlock_area"} <= names
    assert REGISTRY.get("period.reopen").sub_phase == REGISTRY.get("period.unlock_area").sub_phase == "3.4"
    assert "period.reopen" in {a.name for a in REGISTRY.actions_for_page("close.html")}      # close.html keeps them


def test_an_early_pages_button_does_not_pull_an_action_forward():
    assert REGISTRY.get("invoice.save_draft").sub_phase == "3.6"             # customers.html's "+ New invoice"
    assert REGISTRY.get("estimate.create").sub_phase == "3.12b"
    assert ("customers.html", "invoice.save_draft", "3.6") in planned_actions.LINKS


# --- permissions ------------------------------------------------------------------------------------------------------

def test_every_planned_permission_is_one_registry_code_or_a_special_value():
    bad = [(row[0], row[1]) for row in planned_actions.PLANNED
           if row[1] not in PERMISSIONS and row[1] not in SPECIAL_PERMISSIONS]
    assert bad == [], "report.consolidated lands with the company group merge; every other code is on main"
    assert set(SPECIAL_PERMISSIONS) == {"-", "signed_in", "own", "master", "per_document"}


@pytest.mark.parametrize("name, permission", [
    ("period.lock_save", "period.lock"), ("reclass.post", "je.reclassify"), ("invoice.reclass_job", "je.reclassify"),
    ("sub_pay_app.list", "payapp.subcontractor.view"), ("sub_pay_app.get", "payapp.subcontractor.view"),
    ("sub_pay_app.save_draft", "waiver.save"), ("sub_pay_app.submit", "waiver.save"),
    ("pay_app.waiver_request", "waiver.save"), ("bank_feed.rules", "bank.rule_create"),
    ("bank_account.undo_added", "bank.import_edit"), ("vendor.certificate_add", "vendor_document.save"),
    ("vendor.certificate_verify", "vendor_document.save"), ("playbook.list", "playbook.view"),
    ("playbook.get", "playbook.view"), ("company.backup_all", "master"), ("company.list", "signed_in"),
    ("company.open", "signed_in"), ("company.creation_options", "signed_in"), ("company.create", "company.create"),
    ("approval.list", "per_document"), ("approval.approve", "per_document"), ("approval.reject", "per_document"),
    ("report.ap_aging", "report.financial"), ("report.ar_aging", "report.financial"), ("audit.export", "audit.view"),
    ("bank_account.details_get", "view.bank_details"), ("bank_account.details_set", "account.manage")])
def test_the_permission_corrections(name, permission):
    assert REGISTRY.get(name).permission == permission


def test_the_group_backup_is_backup_run_not_the_masters_backup_all():
    assert "company-group.html" in REGISTRY.get("backup.run").pages
    assert REGISTRY.get("company.backup_all").pages == ("console-backups.html",)


def test_a_list_export_or_print_uses_the_pages_view_code_and_report_export_stays_on_report_pages():
    on_report_export = {a.name: sorted(a.pages) for a in REGISTRY.actions.values() if a.permission == "report.export"}
    assert list(on_report_export) == ["report.export"]
    assert REGISTRY.get("bill.export").permission == "ap.view"
    assert REGISTRY.get("customer.export").permission == "ar.view"
    assert REGISTRY.get("customer_refund.print").permission == "ar.view"
    # the pages that run it are report pages
    assert set(on_report_export["report.export"]) <= {
        "ap-aging.html", "ar-aging.html", "balance-sheet.html", "cash-flow.html", "gl-detail.html", "pipeline-reports.html",
        "pl-ytd.html", "pm-reports.html", "reports.html", "trial-balance.html"}


def test_capture_confirm_and_attach_to_are_refused_for_agent_origin(world):
    ann = world.user("ann", master=True)
    agent = world.ctx(ann, "PARENT", origin="Agent")
    human = world.ctx(ann, "PARENT")
    for name in ("capture.confirm", "capture.attach_to"):
        code = REGISTRY.get(name).permission
        assert code in PERMISSIONS and code != "capture.draft" and code not in AGENT_ALLOWED
        assert authz.is_allowed(agent, code) is False
        assert authz.is_allowed(human, code) is True
    for name in ("capture.list", "capture.upload", "capture.edit", "capture.change_type"):
        assert REGISTRY.get(name).permission == "capture.draft"            # the assistant files scans, never confirms


def test_every_sensitive_planned_code_is_off_the_agents_list():
    assert not {a.permission for a in REGISTRY.actions.values() if a.permission in PERMISSIONS
                and PERMISSIONS[a.permission].is_sensitive} & AGENT_ALLOWED


# --- per_document ------------------------------------------------------------------------------------------------------

def test_per_document_is_a_special_permission_of_an_open_company():
    row = dict(name="approval.list", service="s", permission="per_document", sub_phase="3.2", writes=False,
               input={}, output={}, handler=lambda c, p: {})
    build([], [Action(**row, scope="company")], {"approvals.html": "3.2"})
    with pytest.raises(ValueError):
        build([], [Action(**row, scope="session")], {})


def test_session_capabilities_asks_the_service_for_a_per_document_action(world):
    approvals = Action(name="approval.list", service="approvals.list_pending", permission="per_document",
                       sub_phase="3.2", writes=False, scope="company", input={}, output={}, handler=lambda c, p: {},
                       pages=("approvals.html",))
    from modules.api.actions import BUILT
    registry = build([], [*BUILT, approvals], {"app.html": "3.1", "approvals.html": "3.2"})
    ann, bob = world.user("ann", master=True), world.user("bob")
    for username, user_id, expected in (("ann", ann, True), ("bob", bob, False)):
        api = Dispatcher(world.master, registry)
        try:
            signed_in = api.call("session.signin", {"username": username, "password": PASSWORD}, uuid.uuid4().hex)
            assert result_of(signed_in)["username"] == username
            api.holder.open_company(world.ctx(user_id, "PARENT"))
            data = result_of(api.call("session.capabilities", {"page": "approvals.html"}))
            assert ("approval.list" in data["allowed_actions"]) is expected
        finally:
            api.shutdown()
    assert set(APPROVE_PERMISSION.values()) <= set(PERMISSIONS)


# --- writes ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["item.count", "job.status_update", "pm_home.status_update", "lead.save_view",
                                  "period.check_mode_set", "import.preview", "bank_account.details_set",
                                  "backup.export_all"])
def test_these_read_looking_actions_write(name):
    assert REGISTRY.get(name).writes is True


@pytest.mark.parametrize("name", ["settings.index", "import.types", "import.template", "import.errors_file",
                                  "field.errors_file", "item.labels", "deposit.slip", "company.group_overview",
                                  "dashboard.home", "pm_home.home", "lead.home", "field.board", "job.calendar",
                                  "report.pl", "report.cash_flow", "report.run", "report.job_reports",
                                  "report.records_run", "statement.build", "pay_app.bills_in_payapp",
                                  "bank_account.details_get"])
def test_these_reads_do_not_take_the_writer_lock(name):
    assert REGISTRY.get(name).writes is False


# --- the API-layer table and the page names --------------------------------------------------------------------------------

def test_the_maps_api_layer_actions_are_the_built_ones_every_page_calls():
    text = MAP.read_text(encoding="utf-8").replace("\r\n", "\n")
    block = text.split("### API-layer actions", 1)[1].split("\n### ", 1)[0]
    named = re.findall(r"^\| `([a-z_.]+)` \|", block, re.M)
    assert named == ["session.capabilities", "task.cancel"]
    assert all(REGISTRY.get(n).built and REGISTRY.get(n).permission == "-" for n in named)


def test_the_host_page_is_app_html_and_no_contents_page_remains():
    from modules.api.registry import HOST_PAGES
    assert HOST_PAGES == {"app.html": "3.1"}
    assert (ROOT / "app" / "web" / "app.html").is_file() and not (ROOT / "app" / "web" / "index.html").exists()
    assert "index.html" not in REGISTRY.page_sub_phases


# --- the converter's own checks ----------------------------------------------------------------------------------------------

MAP_HEAD = "## B. Actions\n\n### Wave 1 Setup\n\n#### customers.html: Customers\n\n| Action | Permission | Service | Status | Mockup |\n|---|---|---|---|---|\n"


def row(name, permission="ar.view", mark=""):
    return f"| `{name}`{mark} | {permission} | svc | exists | x.html:1:1 |\n"


def test_the_converter_stops_on_an_unmarked_row_for_a_later_area():
    script = converter()
    with pytest.raises(ValueError, match="mark the row"):
        script.parse(MAP_HEAD + row("invoice.save_draft", "invoice.create"))


def test_the_converter_stops_on_a_link_mark_that_is_not_later_or_wrong():
    script = converter()
    with pytest.raises(ValueError, match="marked a link"):
        script.parse(MAP_HEAD + row("customer.list", mark=" (link, hidden until 3.6)"))
    with pytest.raises(ValueError, match="marked a link"):
        script.parse(MAP_HEAD + row("invoice.save_draft", "invoice.create", " (link, hidden until 3.5)"))


def test_the_converter_keeps_a_link_out_of_the_actions_pages_and_lists_it():
    script = converter()
    actions, pages, links = script.parse(MAP_HEAD + row("customer.list") + row("invoice.save_draft", "invoice.create",
                                                                              " (link, hidden until 3.6)"))
    assert actions["customer.list"][3] == {"customers.html"} and actions["invoice.save_draft"][3] == set()
    assert links == {("customers.html", "invoice.save_draft"): "3.6"}


def test_the_converter_refuses_two_permissions_for_one_action():
    script = converter()
    with pytest.raises(ValueError, match="two permissions"):
        script.parse(MAP_HEAD + row("customer.list") + "\n#### vendors.html: Vendors\n\n" + row("customer.list", "ap.view"))


@pytest.mark.parametrize("text", ["ap.view + report.financial", "company access", "(each document's approve code)"])
def test_the_converter_refuses_a_permission_that_is_not_one_code(text):
    with pytest.raises(ValueError, match="single code"):
        converter().clean_permission("x.y", text)


def test_the_converter_drops_the_sensitive_mark_and_skips_non_product_pages():
    script = converter()
    assert script.clean_permission("x.y", "je.approve (sensitive)") == "je.approve"
    text = (MAP_HEAD + row("customer.list") + "\n#### dashboard-builder.html: Dup\n\n" + row("dashboard.save", "report.financial")
            + "\n### Non-product pages that carry rows\n\n| Page | Class | Why |\n|---|---|---|\n| dashboard-builder.html | duplicate | x |\n")
    actions, pages, links = script.parse(text)
    assert "dashboard.save" not in actions and "dashboard-builder.html" not in pages


def test_the_converter_refuses_an_area_without_a_sub_phase():
    with pytest.raises(ValueError, match="no sub-phase"):
        converter().action_sub_phase("nowhere.do_it")


def test_the_converter_writes_override_wins_over_the_verb_guess():
    script = converter()
    assert script.writes("item.count") is True and script.writes("report.run") is False
    assert script.writes("bill.post") is True and script.writes("company.list") is False
