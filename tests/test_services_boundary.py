"""Services-only boundary, build prompt B1 part B: the permission layer (owner decisions 2026-12-03 18:05, 12/03 03:05,
12/03 10:35, 12/02 14:40).

* Six new permission codes, with the 11/14 default roles: money.view, bank.rule_create, bank.import_edit, playbook.view,
  waiver.save, vendor_document.save. The assistant's stand-ins (cards, menu) check the new codes.
* authz.job_scope(context): the person's job scope, for anyone whose role scope is Assigned, with or without project.view.
* No DDL under the Agent stamp: a runtime refusal on the Agent's write connection, and the add-on guard generator (every
  add-on table gets the same Agent guards as a core table).
"""
import sqlite3
from pathlib import Path

import pytest

import modules.database as database
from modules.ai import cards, menu
from modules.services import authz, permissions as p, role_templates as rt, tx
from modules.services.errors import PermissionDeniedError, SaveFailedError
from tests.authz_world import world  # noqa: F401  (fixture)
from tests.test_addon_database import KEY, migrations  # noqa: F401
from tests.test_assistant_connection import DENY, unplaced
from tests.test_schema_ai_guards import as_agent, as_human  # noqa: F401

CO = "PARENT"
ROOT = Path(__file__).resolve().parent.parent

# --- the six codes and their default roles --------------------------------------------------------------------------

NEW_CODES = {
    "money.view": ("Reports", "See money amounts in reports and lists"),
    "bank.rule_create": ("Banking", "Create bank rules"),
    "bank.import_edit": ("Banking", "Edit or delete imported bank lines, and send items to the Capture inbox"),
    "playbook.view": ("AI", "View Playbook pages"),
    "waiver.save": ("Vendors / AP", "Save lien waivers and sub draws"),
    "vendor_document.save": ("Vendors / AP", "Save vendor documents (insurance, licences, W-9s)"),
}

# role -> the new codes it holds by default (the owner's 11/14 rule: money codes on for finance roles, off for sales,
# field, warehouse and viewer; the rest follow the closest existing code).
DEFAULTS = {
    "Controller": {"money.view", "bank.rule_create", "bank.import_edit", "playbook.view", "waiver.save",
                   "vendor_document.save"},
    "Accountant": {"money.view", "bank.rule_create", "bank.import_edit", "playbook.view", "waiver.save",
                   "vendor_document.save"},
    "AP Clerk": {"money.view", "playbook.view", "waiver.save", "vendor_document.save"},
    "AR Clerk": {"money.view", "playbook.view"},
    "General Manager": {"money.view", "playbook.view"},
    "Project Manager": {"money.view", "playbook.view"},
    "Warehouse": {"playbook.view"},
    "Foreman": {"playbook.view"},
    "Payroll": {"money.view", "playbook.view"},
    "Sales": {"playbook.view"},
    "Viewer": {"playbook.view"},
}


@pytest.mark.parametrize("code,expected", sorted(NEW_CODES.items()))
def test_a_new_code_is_in_the_registry_and_is_not_sensitive(code, expected):
    assert p.PERMISSIONS[code] == p.Permission(*expected, False)


@pytest.mark.parametrize("role", sorted(DEFAULTS))
def test_each_role_holds_exactly_its_default_new_codes(role):
    assert rt.permissions_for(role) & set(NEW_CODES) == DEFAULTS[role]


def test_the_default_table_names_every_starter_role():
    assert set(DEFAULTS) == set(rt.ROLES)


@pytest.mark.parametrize("role", ["Sales", "Foreman", "Warehouse", "Viewer"])
def test_money_view_is_off_for_sales_field_warehouse_and_viewer(role):
    assert "money.view" not in rt.permissions_for(role)


def test_only_controller_and_accountant_hold_the_bank_codes():
    """Owner 2026-12-03 20:00: bank.feed, bank.reconcile and bank.rule_create (and the line edit that came with the
    old import stand-in) are Controller and Accountant only; Admin and the Master keep every code."""
    for code in ("bank.feed", "bank.reconcile", "bank.rule_create", "bank.import_edit"):
        assert {r for r in rt.ROLES if code in rt.permissions_for(r)} == {"Controller", "Accountant"}, code


def test_payroll_keeps_import_run_but_not_the_bank_line_edit():
    assert "import.run" in rt.permissions_for("Payroll") and "bank.import_edit" not in rt.permissions_for("Payroll")


@pytest.mark.parametrize("role", sorted(DEFAULTS))
def test_every_role_reads_playbook(role):
    assert "playbook.view" in rt.permissions_for(role)


def test_the_registry_listed_codes_are_agent_allowed_only_where_the_assistant_reads_as_the_person():
    assert {"money.view", "playbook.view"} <= p.AGENT_ALLOWED
    for code in ("bank.rule_create", "bank.import_edit", "waiver.save", "vendor_document.save"):
        assert code not in p.AGENT_ALLOWED, code      # a click by the person, never the assistant's own write


def test_admin_holds_the_new_codes_in_a_fresh_company(fresh_company):
    conn = database.get_readonly_connection(fresh_company)
    try:
        held = {r[0] for r in conn.execute("SELECT permission_code FROM role_permission WHERE role_code = 'Admin'")}
    finally:
        conn.close()
    assert set(NEW_CODES) <= held


# --- the assistant's stand-ins point at the new codes ---------------------------------------------------------------

@pytest.mark.parametrize("kind,button,code", [
    ("propose_bank_line_change", "Apply change", "bank.import_edit"),
    ("propose_send_to_capture_inbox", "Send", "bank.import_edit"),
    ("propose_receipt", "Send to Capture inbox", "bank.import_edit"),
    ("propose_rule", "Save rule", "bank.rule_create"),
    ("propose_bill", "Save draft bill", "bill.create"),
    ("propose_vendor", "Save vendor", "vendor.manage"),
])
def test_a_card_button_checks_the_persons_new_code(kind, button, code):
    assert cards.CARDS[kind].actions[button].permission == code


def test_the_playbook_item_checks_the_playbook_view_code():
    assert menu.MENU["read_playbook_page"].permission == "playbook.view"


def test_no_stand_in_still_checks_import_run_or_ai_use_for_these_actions():
    stand_ins = {a.permission for card in cards.CARDS.values() for a in card.actions.values()}
    assert "import.run" not in stand_ins and "rules" not in stand_ins
    assert [name for name, item in menu.MENU.items() if item.name == "read_playbook_page"
            and item.permission == "ai.use"] == []


# --- authz.job_scope ------------------------------------------------------------------------------------------------

def scope_user(world, name="field", *, role_permissions=("time.enter",), scope="Assigned"):
    """A user whose only role is a custom role with the given scope (no project.view unless listed)."""
    user_id = world.user(name)
    world.role(CO, "R_" + name, role_permissions, scope=scope)
    world.grant(user_id, CO, "R_" + name)
    return user_id


def test_an_assigned_role_without_project_view_is_limited_to_its_jobs(world):
    user = scope_user(world)
    mine, other = world.project(CO), world.project(CO)
    world.assign(CO, user, mine)
    result = authz.job_scope(world.ctx(user, CO))
    assert result.limited is True and result.project_ids == (mine,)
    assert other not in result.project_ids


def test_an_assigned_role_with_project_view_is_limited_the_same_way(world):
    user = scope_user(world, role_permissions=("project.view",))
    mine = world.project(CO)
    world.assign(CO, user, mine)
    assert authz.job_scope(world.ctx(user, CO)) == authz.JobScope(True, (mine,))


def test_the_ids_are_sorted_and_follow_the_next_call(world):
    user = scope_user(world)
    first, second = world.project(CO), world.project(CO)
    world.assign(CO, user, second)
    assert authz.job_scope(world.ctx(user, CO)).project_ids == (second,)
    world.assign(CO, user, first)
    assert authz.job_scope(world.ctx(user, CO)).project_ids == (first, second)


def test_an_assigned_person_with_no_jobs_is_limited_to_none(world):
    assert authz.job_scope(world.ctx(scope_user(world), CO)) == authz.JobScope(True, ())


def test_a_role_with_scope_all_is_not_limited(world):
    user = scope_user(world, scope="All")
    assert authz.job_scope(world.ctx(user, CO)) == authz.JobScope(False, ())


def test_one_role_with_scope_all_among_assigned_roles_is_not_limited(world):
    user = scope_user(world)
    world.role(CO, "WIDE", ["ar.view"], scope="All")
    world.add_roles(user, CO, "R_field", "WIDE")
    assert authz.job_scope(world.ctx(user, CO)).limited is False


def test_an_inactive_all_role_does_not_widen_the_scope(world):
    user = scope_user(world)
    world.role(CO, "WIDE", ["ar.view"], scope="All", active=False)
    world.add_roles(user, CO, "R_field", "WIDE")
    assert authz.job_scope(world.ctx(user, CO)).limited is True


def test_admin_and_the_master_are_not_limited(world):
    admin = world.user("boss")
    world.grant(admin, CO, "Admin")
    master = world.user("owner", master=True)
    assert authz.job_scope(world.ctx(admin, CO)).limited is False
    assert authz.job_scope(world.ctx(master, CO)).limited is False


def test_no_access_fails_closed(world):
    stranger = world.user("stranger")
    assert authz.job_scope(world.ctx(stranger, CO)) == authz.JobScope(True, ())


def test_an_inactive_user_fails_closed(world):
    user = scope_user(world, scope="All")
    world.set_user_active(user, False)
    assert authz.job_scope(world.ctx(user, CO)) == authz.JobScope(True, ())


def test_the_assistants_context_gets_the_persons_scope(world):
    user = scope_user(world)
    mine = world.project(CO)
    world.assign(CO, user, mine)
    assert authz.job_scope(world.ctx(user, CO, origin="Agent")) == authz.job_scope(world.ctx(user, CO))


def test_job_scope_is_a_plain_read_that_logs_nothing(world):
    user = scope_user(world)
    world.assign(CO, user, world.project(CO))
    before = world.events(CO)
    authz.job_scope(world.ctx(user, CO))
    authz.job_scope(world.ctx(world.user("stranger"), CO))
    assert world.events(CO) == before


# --- no DDL under the Agent stamp: the runtime refusal --------------------------------------------------------------

def test_the_assistants_write_connection_refuses_every_kind_of_ddl(world):
    user = scope_user(world, scope="All")
    ctx = world.ctx(user, CO, origin="Agent")
    for ddl in ("CREATE TABLE zz_scratch (x)", "CREATE TEMP TABLE zz_temp (x)", "CREATE INDEX zz_i ON audit_context (id)",
                "CREATE VIEW zz_v AS SELECT 1", "ALTER TABLE contact ADD COLUMN zz_c TEXT",
                "DROP TRIGGER audit_contact_insert", "DROP TABLE agent_suggestion"):
        with pytest.raises(SaveFailedError):
            with tx.write_transaction(world.path(CO), ctx) as conn:
                conn.execute(ddl)
    names = {r["name"] for r in world.rows(CO, "SELECT name FROM sqlite_master")}
    assert "audit_contact_insert" in names and "agent_suggestion" in names and "zz_scratch" not in names


def test_the_assistants_write_connection_still_writes_what_the_guards_allow(world):
    user = scope_user(world, scope="All")
    ctx = world.ctx(user, CO, origin="Agent")
    with tx.write_transaction(world.path(CO), ctx) as conn:
        conn.execute("UPDATE entry_number_sequence SET last_number = last_number + 1 WHERE id = 1")
    assert world.rows(CO, "SELECT last_number FROM entry_number_sequence")[0]["last_number"] == 1


def test_a_persons_write_connection_keeps_its_ddl_free_of_the_refusal(world):
    """The refusal belongs to the Agent stamp only: a person's transaction is not wrapped in it (the baseline and the
    add-on runner open their own connections; nothing in services does DDL, so this only pins the scope)."""
    user = scope_user(world, scope="All")
    with tx.write_transaction(world.path(CO), world.ctx(user, CO)) as conn:
        conn.execute("CREATE TEMP TABLE zz_temp (x)")


GUARD = "contact_agent_denied_insert"


def _guard_present(world):
    return GUARD in {r["name"] for r in world.rows(CO, "SELECT name FROM sqlite_master WHERE type = 'trigger'")}


@pytest.mark.parametrize("table", ["sqlite_master", "sqlite_schema"])
def test_the_assistant_cannot_remove_a_guard_through_the_schema_table(world, table):
    ctx = world.ctx(scope_user(world, scope="All"), CO, origin="Agent")
    assert _guard_present(world)
    for statements in (("PRAGMA writable_schema = ON", f"DELETE FROM {table} WHERE name = '{GUARD}'"),
                       (f"DELETE FROM {table} WHERE name = '{GUARD}'",),
                       (f"UPDATE {table} SET sql = 'x' WHERE name = '{GUARD}'",),
                       (f"INSERT INTO {table} (type, name, tbl_name, rootpage, sql) VALUES ('table','zz','zz',0,'')",)):
        with pytest.raises(SaveFailedError):
            with tx.write_transaction(world.path(CO), ctx) as conn:
                for statement in statements:
                    conn.execute(statement)
    assert _guard_present(world)


@pytest.mark.parametrize("pragma", ["PRAGMA writable_schema", "PRAGMA writable_schema = ON",
                                    "PRAGMA writable_schema = OFF", "PRAGMA writable_schema = RESET"])
def test_the_assistant_cannot_touch_writable_schema_at_all(world, pragma):
    ctx = world.ctx(scope_user(world, scope="All"), CO, origin="Agent")
    with pytest.raises(SaveFailedError):
        with tx.write_transaction(world.path(CO), ctx) as conn:
            conn.execute(pragma)


@pytest.mark.parametrize("table", ["sqlite_master", "SQLITE_SCHEMA", "sqlite_temp_master", "sqlite_temp_schema"])
@pytest.mark.parametrize("action", [sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE])
def test_the_ddl_authorizer_denies_every_write_to_the_schema_tables_by_itself(action, table):
    """SQLite alone refuses these while writable_schema is off; the authorizer must not depend on that."""
    deny = database._refuse_ddl_authorizer
    assert deny(action, table, None, "main", None) == sqlite3.SQLITE_DENY
    assert deny(action, "contact", None, "main", None) == sqlite3.SQLITE_OK
    assert deny(sqlite3.SQLITE_READ, table, "sql", "main", None) == sqlite3.SQLITE_OK


def test_a_persons_connection_still_runs_the_pragmas_the_app_uses(world):
    user = scope_user(world, scope="All")
    with tx.write_transaction(world.path(CO), world.ctx(user, CO)) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        conn.execute("PRAGMA user_version")
        conn.execute("PRAGMA table_info(contact)").fetchall()
        assert conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] > 0


def test_job_scope_fails_closed_on_any_unexpected_error_and_logs_the_type_only(world, monkeypatch, caplog):
    user = scope_user(world, scope="All")
    mine = world.project(CO)

    def boom(*args, **kwargs):
        raise RuntimeError("secret-company-name.db is corrupt")
    monkeypatch.setattr(authz, "_decide", boom)
    with caplog.at_level("ERROR", logger="strataledger"):
        assert authz.job_scope(world.ctx(user, CO)) == authz.JobScope(True, ())
    lines = [r for r in caplog.records if "job_scope" in r.getMessage()]
    assert len(lines) == 1
    assert "RuntimeError" in lines[0].getMessage() and "secret" not in lines[0].getMessage()
    assert mine


# --- the add-on guard generator -------------------------------------------------------------------------------------

ADDON = {"demo_001.sql": "CREATE TABLE demo_a (a_id INTEGER PRIMARY KEY, label TEXT);\n"
                         "CREATE TABLE demo_b (n INTEGER);\n"
                         "INSERT INTO demo_a (label) VALUES ('seed');\n"}


def guard_names(table):
    return [f"{table}_agent_denied_{action}" for action in ("delete", "insert", "update")]


def company_triggers(company, table):
    conn = database.get_readonly_connection(company)
    try:
        return sorted(r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = ?", (table,)))
    finally:
        conn.close()


def dump(company):
    """The company's whole live schema as SQL text, for the coverage test."""
    conn = database.get_readonly_connection(company)
    try:
        return ";\n".join(r[0] for r in conn.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid"))
    finally:
        conn.close()


@pytest.fixture
def installed(fresh_company, tmp_path):
    database.apply_addon_migrations(fresh_company, KEY, migrations(tmp_path, ADDON))
    return fresh_company


@pytest.mark.parametrize("table", ["demo_a", "demo_b"])
def test_every_addon_table_gets_the_three_agent_guards(installed, table):
    assert set(guard_names(table)) <= set(company_triggers(installed, table))


@pytest.mark.parametrize("sql", ["INSERT INTO demo_a (label) VALUES ('x')", "UPDATE demo_a SET label = 'y'",
                                 "DELETE FROM demo_a"])
def test_the_assistant_cannot_write_an_addon_table(installed, sql):
    conn = database.get_connection(installed)
    try:
        as_agent(conn)
        with pytest.raises(sqlite3.DatabaseError, match=DENY):
            conn.execute(sql)
    finally:
        conn.close()


def test_a_person_still_writes_an_addon_table(installed):
    conn = database.get_connection(installed)
    try:
        as_human(conn)
        conn.execute("INSERT INTO demo_a (label) VALUES ('person')")
        conn.execute("UPDATE demo_a SET label = 'edited' WHERE label = 'person'")
        conn.execute("DELETE FROM demo_a WHERE label = 'edited'")
    finally:
        conn.close()


def test_the_coverage_test_sees_addon_tables_and_they_are_placed(installed):
    missing, stale = unplaced(dump(installed))
    assert missing == [] and stale == []


def test_the_coverage_test_reports_an_addon_table_that_lost_a_guard(installed):
    conn = database.get_connection(installed)
    conn.execute("DROP TRIGGER demo_b_agent_denied_delete")
    conn.commit()
    conn.close()
    assert unplaced(dump(installed))[0] == ["demo_b"]


def test_a_scratch_addon_table_without_guards_is_a_coverage_failure():
    schema = ("CREATE VIEW agent_writer AS SELECT 0 AS active; "
              "CREATE TABLE demo_c (x);")      # a scratch add-on table nothing guards
    assert unplaced(schema)[0] == ["demo_c"]


def test_a_later_migration_gives_a_new_table_its_guards_too(installed, tmp_path):
    more = dict(ADDON, **{"demo_002.sql": "CREATE TABLE demo_c (x INTEGER);\nALTER TABLE demo_a ADD COLUMN extra TEXT;\n"})
    database.apply_addon_migrations(installed, KEY, migrations(tmp_path, more))
    assert set(guard_names("demo_c")) <= set(company_triggers(installed, "demo_c"))
    assert set(guard_names("demo_a")) <= set(company_triggers(installed, "demo_a"))
    assert unplaced(dump(installed)) == ([], [])


def test_a_migration_that_drops_a_guard_gets_it_back(installed, tmp_path):
    more = dict(ADDON, **{"demo_002.sql": "DROP TRIGGER demo_a_agent_denied_insert;\n"})
    database.apply_addon_migrations(installed, KEY, migrations(tmp_path, more))
    assert "demo_a_agent_denied_insert" in company_triggers(installed, "demo_a")


def test_a_migration_cannot_swap_a_guard_for_its_own_trigger_body(installed, tmp_path):
    swapped = ("DROP TRIGGER demo_a_agent_denied_update;\n"
               "CREATE TRIGGER demo_a_agent_denied_update BEFORE UPDATE ON demo_a BEGIN SELECT 1; END;\n")
    with pytest.raises(database.AddonMigrationError):     # the runner puts the guard back right after the DROP
        database.apply_addon_migrations(installed, KEY, migrations(tmp_path, dict(ADDON, **{"demo_002.sql": swapped})))
    conn = database.get_connection(installed)
    try:
        as_agent(conn)
        with pytest.raises(sqlite3.DatabaseError, match=DENY):
            conn.execute("UPDATE demo_a SET label = 'z'")
    finally:
        conn.close()


def test_an_addon_installed_before_the_guards_gets_them_on_the_next_apply(installed, tmp_path):
    conn = database.get_connection(installed)
    for name in guard_names("demo_a") + guard_names("demo_b"):
        conn.execute(f"DROP TRIGGER {name}")
    conn.commit()
    conn.close()
    assert not set(guard_names("demo_a")) & set(company_triggers(installed, "demo_a"))
    assert database.apply_addon_migrations(installed, KEY, migrations(tmp_path, ADDON)) == []     # nothing pending
    assert set(guard_names("demo_a")) <= set(company_triggers(installed, "demo_a"))


# --- CLAUDE.md section 0 --------------------------------------------------------------------------------------------

AUTO_POST_SENTENCE = ("The AI never posts, except through the auto-post control: off by default, turned on by a person, "
                      "and limited to entries that pass all six checks in the posting service.")


def test_claude_md_section_0_carries_the_owners_auto_post_wording():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert AUTO_POST_SENTENCE in text
    assert "the AI never posts, approves or moves money" not in text
    assert len(text.splitlines()) <= 200          # MR7: the file stays at 200 lines or fewer


def test_a_guard_with_a_weakened_body_is_replaced_on_the_next_apply(installed, tmp_path):
    conn = database.get_connection(installed)
    conn.execute("DROP TRIGGER demo_a_agent_denied_delete")
    conn.execute("CREATE TRIGGER demo_a_agent_denied_delete BEFORE DELETE ON demo_a BEGIN SELECT 1; END")
    conn.commit()
    conn.close()
    database.apply_addon_migrations(installed, KEY, migrations(tmp_path, ADDON))
    conn = database.get_connection(installed)
    try:
        as_agent(conn)
        with pytest.raises(sqlite3.DatabaseError, match=DENY):
            conn.execute("DELETE FROM demo_a")
    finally:
        conn.close()
