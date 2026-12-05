"""Services-only boundary B2: posting and approvals as the person (owner decisions 12/02 14:40, 12/03 03:05, 18:05,
20:00 open item 7, 23:40 and 23:55; docs/services_boundary_map.md section 4).

1. The Agent's write connection: ATTACH and DETACH refused, only the listed PRAGMAs (case ignored), no write naming
   sqlite_sequence; AUTOINCREMENT inserts still work; a person's connection is unchanged.
2. The six auto-post checks inside the posting service (ledger.auto_post_entry), and the review list.
3. An import the assistant starts stops at review; the accept runs as the person (imports.py).
4. An approved bank-line change is applied by the approver, from change_json (bank_lines.py).
5. The delivery-ticket confirm runs as the person (receiving.py).
6. Editing a draft whose request is Approved cancels it, with a message (ledger.update_entry).
7. The Codex approval clear goes through the AI settings service, audit-logged (ai_settings.py).
8. The CLAUDE.md section 0 bullet.
9 to 12. Follow-ups 2 to 5: verifier findings and owner answers (12/04 01:55 to 17:20).
"""
import ast
import dataclasses
import importlib
import json
import re
import sqlite3
import types
from pathlib import Path

import pytest

import modules.database as database
from modules.services import (
    ai_settings, approvals, bank_lines, imports, ledger, periods, permissions, receiving, role_templates, tx,
)
from modules.services.authz import authorize
from modules.services.errors import (
    AutoPostRefusedError, PeriodClosedError, PermissionDeniedError, SaveFailedError, ValidationError,
)
from tests import ledger_helpers as lh
from tests.authz_world import world  # noqa: F401  (fixture)
from tests.test_ledger_posting import (  # noqa: F401  (fixtures and helpers)
    NOW, TODAY, A, agent_may_create, entry_row, env, keyed, lines,
)

ROOT = Path(__file__).resolve().parent.parent
CO = "PARENT"


def ctx_of(env, user, origin="Human"):
    return dataclasses.replace(env.ctx(user, CO, origin), now=NOW, today=TODAY)


def person(env):
    return ctx_of(env, env.user_id)


def agent(env, user=None):
    return ctx_of(env, user or env.user_id, "Agent")


def raw(env, sql, params=()):
    with env._company(CO) as c:
        return c.execute(sql, params).fetchall()


def audit_rows(env, table):
    return env.rows(CO, "SELECT * FROM audit_log WHERE table_name = ? ORDER BY log_id", (table,))


# --- 1. The Agent's write connection --------------------------------------------------------------------------------

def agent_tx(env):
    return tx.write_transaction(env.path(CO), agent(env))


def test_attach_of_the_master_file_is_refused_and_the_master_is_unchanged(env):
    before = env.master_rows("SELECT * FROM app_user ORDER BY user_id")
    master = str(env.master).replace("'", "''")
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(f"ATTACH '{master}' AS m")
            conn.execute("UPDATE m.app_user SET is_master = 1")
    assert env.master_rows("SELECT * FROM app_user ORDER BY user_id") == before


@pytest.mark.parametrize("statement", ["ATTACH ':memory:' AS scratch", "attach database ':memory:' as scratch",
                                       "DETACH scratch", "DETACH DATABASE main"])
def test_attach_and_detach_are_refused_in_any_case(env, statement):
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(statement)


REFUSED_PRAGMAS = [
    "PRAGMA ignore_check_constraints = ON", "PRAGMA ignore_check_constraints", "PRAGMA IGNORE_CHECK_CONSTRAINTS = 1",
    "PRAGMA schema_version", "PRAGMA schema_version = 1", "PRAGMA Schema_Version = 99",
    "PRAGMA recursive_triggers = ON", "PRAGMA RECURSIVE_TRIGGERS = ON", "PRAGMA recursive_triggers",
    "PRAGMA trusted_schema = ON", "PRAGMA Trusted_Schema = 1", "PRAGMA trusted_schema",
    "PRAGMA writable_schema", "PRAGMA WRITABLE_SCHEMA = ON", "PRAGMA Writable_Schema = on",
    "PRAGMA wRiTaBlE_sChEmA = RESET", "PRAGMA main.WRITABLE_SCHEMA = ON",
    "PRAGMA foreign_keys = OFF", "PRAGMA FOREIGN_KEYS = 0", "PRAGMA defer_foreign_keys = ON",
    "PRAGMA journal_mode = DELETE", "PRAGMA query_only = OFF", "PRAGMA busy_timeout = 1",
    "PRAGMA cell_size_check = OFF", "PRAGMA case_sensitive_like = ON", "PRAGMA user_version = 7",
]


@pytest.mark.parametrize("pragma", REFUSED_PRAGMAS)
def test_every_pragma_off_the_list_is_refused_in_any_case(env, pragma):
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(pragma)


def test_ignore_check_constraints_cannot_open_a_bad_row(env):
    """The route the 23:40 entry names: with the PRAGMA refused, a CHECK still holds."""
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute("PRAGMA ignore_check_constraints = ON")
            conn.execute("UPDATE entry_number_sequence SET last_number = -5 WHERE id = 1")
    assert env.rows(CO, "SELECT last_number FROM entry_number_sequence")[0]["last_number"] == 0


ALLOWED_READS = sorted(database.AGENT_WRITE_READ_PRAGMAS)
ALLOWED_ARGUMENTS = {
    "table_info": "contact", "table_xinfo": "contact", "index_list": "contact",
    "index_info": "idx_import_batch_bank_account_id", "index_xinfo": "idx_import_batch_bank_account_id",
    "foreign_key_list": "contact", "foreign_key_check": "contact", "integrity_check": "1", "quick_check": "1",
}


@pytest.mark.parametrize("name", ALLOWED_READS)
def test_every_allowed_read_pragma_still_runs(env, name):
    with agent_tx(env) as conn:
        conn.execute(f"PRAGMA {name}").fetchall()
        conn.execute(f"PRAGMA {name.upper()}").fetchall()          # names compare without case


@pytest.mark.parametrize("name", sorted(database.AGENT_WRITE_ARGUMENT_PRAGMAS))
def test_every_allowed_argument_pragma_still_runs(env, name):
    with agent_tx(env) as conn:
        conn.execute(f"PRAGMA {name}({ALLOWED_ARGUMENTS[name]})").fetchall()


def test_the_argument_list_is_fully_tested():
    assert set(ALLOWED_ARGUMENTS) == set(database.AGENT_WRITE_ARGUMENT_PRAGMAS)


def test_the_allow_list_is_the_read_connections_list_without_schema_version():
    assert database.AGENT_WRITE_READ_PRAGMAS == database.ASSISTANT_READ_PRAGMAS - {"schema_version"}
    assert database.AGENT_WRITE_ARGUMENT_PRAGMAS == database.ASSISTANT_ARGUMENT_PRAGMAS
    for refused in ("writable_schema", "ignore_check_constraints", "schema_version", "recursive_triggers",
                    "trusted_schema"):
        assert refused not in database.AGENT_WRITE_READ_PRAGMAS | database.AGENT_WRITE_ARGUMENT_PRAGMAS


@pytest.mark.parametrize("statement", [
    "UPDATE sqlite_sequence SET seq = 0", "DELETE FROM sqlite_sequence",
    "INSERT INTO sqlite_sequence (name, seq) VALUES ('zz', 1)", "UPDATE SQLITE_SEQUENCE SET seq = 0",
    "DELETE FROM main.Sqlite_Sequence WHERE name = 'import_batch'",
])
def test_no_write_names_sqlite_sequence(env, statement):
    env.grant_permission(CO, "POSTER", "import.run")
    imports.stage_import(person(env), "Bills", [{"txn_type": "Bill", "amount_cents": 100}])
    before = env.rows(CO, "SELECT * FROM sqlite_sequence ORDER BY name")
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(statement)
    assert env.rows(CO, "SELECT * FROM sqlite_sequence ORDER BY name") == before


def test_the_agent_still_reads_sqlite_sequence(env):
    with agent_tx(env) as conn:
        conn.execute("SELECT name, seq FROM sqlite_sequence").fetchall()


def test_autoincrement_inserts_the_agent_makes_still_work(env):
    env.grant_permission(CO, "POSTER", "import.run")
    def seq(table):
        rows = env.rows(CO, "SELECT seq FROM sqlite_sequence WHERE name = ?", (table,))
        return rows[0]["seq"] if rows else 0
    batch_before, stage_before = seq("import_batch"), seq("staged_transaction")
    first = imports.stage_import(agent(env), "Bills", [{"txn_type": "Bill", "amount_cents": 100},
                                                       {"txn_type": "Bill", "amount_cents": 200}])
    second = imports.stage_import(agent(env), "Bills", [{"txn_type": "Bill", "amount_cents": 300}])
    assert second == first + 1
    assert seq("import_batch") == batch_before + 2 and seq("staged_transaction") == stage_before + 3


def test_a_persons_connection_is_unchanged(env):
    with tx.write_transaction(env.path(CO), person(env)) as conn:
        assert conn.execute("PRAGMA schema_version").fetchone()[0] > 0
        conn.execute("PRAGMA recursive_triggers")
        conn.execute("PRAGMA trusted_schema")
        conn.execute("PRAGMA busy_timeout = 4000")
        conn.execute("SELECT * FROM sqlite_sequence").fetchall()


@pytest.mark.parametrize("action,arg1", [(sqlite3.SQLITE_ATTACH, "x.db"), (sqlite3.SQLITE_DETACH, "m")])
def test_the_authorizer_alone_denies_attach_and_detach(action, arg1):
    assert database._refuse_ddl_authorizer(action, arg1, None, None, None) == sqlite3.SQLITE_DENY


def test_the_authorizer_alone_compares_pragma_names_without_case():
    deny = database._refuse_ddl_authorizer
    assert deny(sqlite3.SQLITE_PRAGMA, "WRITABLE_SCHEMA", "ON", None, None) == sqlite3.SQLITE_DENY
    assert deny(sqlite3.SQLITE_PRAGMA, "Foreign_Keys", None, None, None) == sqlite3.SQLITE_OK
    assert deny(sqlite3.SQLITE_PRAGMA, "Foreign_Keys", "OFF", None, None) == sqlite3.SQLITE_DENY
    assert deny(sqlite3.SQLITE_PRAGMA, "TABLE_INFO", "contact", None, None) == sqlite3.SQLITE_OK
    assert deny(sqlite3.SQLITE_UPDATE, "SQLITE_SEQUENCE", "seq", "main", None) == sqlite3.SQLITE_DENY
    assert deny(sqlite3.SQLITE_READ, "sqlite_sequence", "seq", "main", None) == sqlite3.SQLITE_OK


# --- 2. The six auto-post checks ------------------------------------------------------------------------------------

def ai(env, *, on=1, limit=50000):
    raw(env, "UPDATE ai_setting SET assistant_auto_post = ?, assistant_auto_post_limit_cents = ? WHERE id = 1",
        (on, limit))


def company(env, **values):
    for name, value in values.items():
        raw(env, f"UPDATE company_settings SET {name} = ? WHERE id = 1", (value,))


def agent_draft(env, amount=24000, *, bill=True, **kwargs):
    """The assistant's draft. bill=True (default): a vendor bill it read, the only kind that may auto-post (owner
    12/04 01:15 answer 2). No service drafts an Agent bill yet (that comes with the read-to-bill service), so the
    test saves the draft through create_entry and marks it as the Bill entry that service will save."""
    kwargs.setdefault("entry_date", "2026-03-15")
    entry_lines = kwargs.pop("entry_lines", None) or lines(env, amount)
    entry_id = ledger.create_entry(agent(env), lines=entry_lines, **kwargs)
    if bill:
        raw(env, "UPDATE journal_entry SET source = 'Bill', lock_area_code = 'bills_vendor_credits' "
                 "WHERE entry_id = ?", (entry_id,))
    return entry_id


def bill_approval(env, on=1):
    raw(env, "UPDATE document_approval_setting SET requires_approval = ? WHERE document_type = 'Bill'", (on,))


def postable(env, entry_id):
    conn = database.get_readonly_connection(env.path(CO))
    try:
        return ledger._postable(conn, entry_id)
    finally:
        conn.close()


def refusal(env, entry_id, *, overrides=None, **changes):
    """auto_post_refusal on the stored draft, with `changes` to its row (for checks no stored draft can reach)."""
    conn = database.get_readonly_connection(env.path(CO))
    try:
        entry, _, rows, debits, stored = ledger._postable(conn, entry_id)
        return ledger.auto_post_refusal(conn, dict(entry, **changes), entry["period_id"], rows, debits,
                                        stored if overrides is None else overrides, today=TODAY)
    finally:
        conn.close()


def auto(env, entry_id, user=None, read_checks_passed=True):
    return ledger.auto_post_entry(agent(env, user), entry_id, read_checks_passed=read_checks_passed)


def refused(env, entry_id, sentence, user=None, error=AutoPostRefusedError, **kwargs):
    with pytest.raises(error) as caught:
        auto(env, entry_id, user, **kwargs)
    if sentence is not None:
        assert str(caught.value) == sentence
    row = entry_row(env, entry_id)
    assert row["is_posted"] == 0 and row["entry_number"] is None              # stays a draft
    assert env.rows(CO, "SELECT last_number FROM entry_number_sequence")[0]["last_number"] == 0
    waiting = ledger.assistant_review_list(person(env))["waiting"]
    assert entry_id in [e["entry_id"] for e in waiting]                       # shows in the review list
    return caught.value


pytestmark_agent = pytest.mark.usefixtures("agent_may_create")


@pytestmark_agent
def test_a_240_entry_with_every_check_passing_posts_by_itself(env):
    ai(env)
    entry_id = agent_draft(env, 24000)
    result = auto(env, entry_id)
    row = entry_row(env, entry_id)
    assert result["entry_number"] == 1 and row["is_posted"] == 1
    assert row["origin"] == "Agent" and row["posted_by"] == env.user_id and row["approved_by"] is None
    review = ledger.assistant_review_list(person(env))
    assert [e["entry_id"] for e in review["posted"]] == [entry_id] and review["waiting"] == []
    post = [r for r in audit_rows(env, "journal_entry") if r["action"] in ("Post", "Update")][-1]
    assert post["origin"] == "Agent" and post["agent_run_id"] == 1 and post["user_id"] == env.user_id


@pytestmark_agent
def test_check_1_the_control_off_refuses(env):
    ai(env, on=0)
    refused(env, agent_draft(env), ledger.AUTO_CONTROL_OFF)


@pytestmark_agent
def test_check_2_a_read_with_something_to_check_refuses(env):
    ai(env)
    entry_id = agent_draft(env)
    refused(env, entry_id, ledger.AUTO_READ_CHECKS, read_checks_passed=False)
    refused(env, entry_id, ledger.AUTO_READ_CHECKS, read_checks_passed=1)        # exactly True, nothing else


@pytestmark_agent
def test_check_2_a_date_warning_refuses(env):
    ai(env)
    refused(env, agent_draft(env, entry_date="2026-06-15"), ledger.AUTO_DATE_CHECK)     # 87 days ahead (30 warn)


@pytestmark_agent
def test_check_2_a_line_to_a_controlled_account_refuses(env):
    """A5's override is a manual line's, and only a bill reaches this check, so it is pinned on the function."""
    ai(env)
    entry_lines = lines(env, 24000, debit="ar", debit_extra={"contact_id": env.customer})
    manual = agent_draft(env, entry_lines=entry_lines, bill=False)
    overrides = postable(env, manual)[4]
    assert overrides
    assert refusal(env, manual, source="Bill", overrides=overrides) == ledger.AUTO_CONTROLLED


@pytestmark_agent
def test_check_2_an_approval_request_refuses(env):
    ai(env)
    company(env, manual_entry_approval=1, manual_entry_approval_threshold_cents=None)
    entry_id = agent_draft(env)
    ledger.submit_entry_for_approval(agent(env), entry_id)
    refused(env, entry_id, ledger.AUTO_REQUEST)


@pytestmark_agent
def test_check_3_a_closed_period_refuses(env):
    ai(env)
    entry_id = agent_draft(env)
    period_id = entry_row(env, entry_id)["period_id"]
    with env._company(CO) as c:
        lh.set_period_closed(c, period_id, True)
    refused(env, entry_id, None, error=PeriodClosedError)


@pytestmark_agent
@pytest.mark.parametrize("kind", ["Area", "Account"])
def test_check_3_a_locked_area_or_account_refuses(env, kind):
    ai(env)
    entry_id = agent_draft(env)
    period_id = entry_row(env, entry_id)["period_id"]
    raw(env, "INSERT INTO period_lock (period_id, kind, area_code, account_id, locked_by, locked_at, lock_reason) "
             "VALUES (?, ?, ?, ?, 1, ?, 'Locked for the audit')",
        (period_id, kind, "bills_vendor_credits" if kind == "Area" else None,
         A(env, "cash") if kind == "Account" else None, NOW))
    refused(env, entry_id, ledger.AUTO_LOCKED)


@pytestmark_agent
def test_check_4_the_matrix_requiring_approval_refuses(env):
    ai(env)
    bill_approval(env)
    refused(env, agent_draft(env, 24000), ledger.AUTO_NEEDS_APPROVAL)            # bill approval on: $240 waits


@pytestmark_agent
@pytest.mark.parametrize("amount, expected", [(61000, ledger.AUTO_OVER_LIMIT), (50000, None)])
def test_check_4_approvals_on_the_limit_applies(env, monkeypatch, amount, expected):
    """Approvals on for bills: the $500.00 per-entry limit applies. A bill's approval has no threshold today, so the
    matrix itself holds every bill first; the limit is pinned with the matrix out of the way."""
    ai(env, limit=50000)
    bill_approval(env)
    entry_id = agent_draft(env, amount)
    monkeypatch.setattr(ledger, "approval_document_type", lambda *args: None)
    assert refusal(env, entry_id) == expected


@pytestmark_agent
def test_check_4_with_approvals_off_the_service_sets_no_dollar_limit(env):
    """Owner 12/03 03:05 item 7: with approvals off, no dollar limit. The service's own checks pass a $610.00 entry
    with the limit at $500.00. OWNER? item 1: the baseline trigger journal_entry_post_agent_over_limit still applies
    the limit whatever the approvals, so the save itself is refused until the schema lane changes the trigger.

    PINS THE OLD TRIGGER. Owner 12/04 01:15 answer 1: the per-entry limit applies only when approvals are on
    (approvals off, limit $500, a $610 bill the assistant read auto-posts). The trigger changes in the company group
    schema rebuild; this test then flips to assert that the $610 bill posts."""
    ai(env, limit=50000)
    entry_id = agent_draft(env, 61000)
    conn = database.get_readonly_connection(env.path(CO))
    try:
        entry, _, rows, debits, overrides = ledger._postable(conn, entry_id)
        assert ledger.auto_post_refusal(conn, entry, entry["period_id"], rows, debits, overrides,
                                        today=TODAY) is None
    finally:
        conn.close()
    refused(env, entry_id, None, error=SaveFailedError)                    # the baseline's limit (OWNER? item 1)


@pytestmark_agent
def test_check_4_with_approvals_off_a_large_entry_posts_once_the_trigger_allows_it(env):
    ai(env, limit=10 ** 9)                         # the trigger's limit out of the way: the service adds none of its own
    assert auto(env, agent_draft(env, 5_000_000))["entry_number"] == 1


@pytestmark_agent
@pytest.mark.parametrize("source", ["Payment", "Payroll", "Import"])
def test_check_5_never_a_payment_pay_run_or_import(env, source):
    ai(env)
    entry_id = agent_draft(env)
    conn = database.get_readonly_connection(env.path(CO))
    try:
        entry, _, rows, debits, overrides = ledger._postable(conn, entry_id)
        entry = dict(entry, source=source)
        assert ledger.auto_post_refusal(conn, entry, entry["period_id"], rows, debits, overrides,
                                        today=TODAY) == ledger.AUTO_PAYMENT
    finally:
        conn.close()


@pytestmark_agent
def test_check_5_the_assistant_never_approves(env):
    company(env, manual_entry_approval=1, manual_entry_approval_threshold_cents=None)
    entry_id = agent_draft(env)
    request_id = ledger.submit_entry_for_approval(agent(env), entry_id)
    with pytest.raises(PermissionDeniedError):
        approvals.approve(agent(env), request_id)


@pytestmark_agent
def test_an_agent_manual_entry_never_auto_posts(env):
    """Owner 12/04 01:15 answer 2: an assistant-drafted $200 manual adjustment always waits for a person."""
    ai(env)
    entry_id = agent_draft(env, 20000, bill=False, source="Adjustment")
    refused(env, entry_id, ledger.AUTO_NOT_A_READ_BILL)
    waiting = ledger.assistant_review_list(person(env))["waiting"]
    assert [(e["entry_id"], e["reason"]) for e in waiting] == [(entry_id, ledger.AUTO_NOT_A_READ_BILL)]
    refused(env, agent_draft(env, 20000, bill=False), ledger.AUTO_NOT_A_READ_BILL)          # no source


@pytestmark_agent
@pytest.mark.parametrize("source", [None, "Manual", "Adjustment", "Invoice", "Deferral", "Completion", "Conversion",
                                    "Deposit", "Transfer", "Reconciliation adjustment"])
def test_only_a_bill_passes_the_kind_check(env, source):
    ai(env)
    entry_id = agent_draft(env)
    assert refusal(env, entry_id) is None
    assert refusal(env, entry_id, source=source) == ledger.AUTO_NOT_A_READ_BILL


@pytestmark_agent
def test_a_bill_the_caller_does_not_vouch_for_as_read_waits(env):
    ai(env)
    refused(env, agent_draft(env), ledger.AUTO_READ_CHECKS, read_checks_passed=None)


def test_the_ai_lane_refuses_the_same_kinds():
    """The posting service and the AI lane's may_assistant_post agree: only a vendor bill read posts by itself."""
    from modules.ai import assistant_post as AP
    from tests.ai.test_ai_assistant_post import CLEAR, ON, bill
    assert AP.may_assistant_post(bill(), ON, books=CLEAR) == (True, "")
    assert AP.may_assistant_post(object(), ON, books=CLEAR) == (False, AP.NOT_A_DOCUMENT)


@pytestmark_agent
def test_check_6_a_bank_or_card_line_refuses(env):
    ai(env)
    raw(env, "INSERT INTO bank_account (account_id, bank_name) VALUES (?, 'First Bank')", (A(env, "cash"),))
    refused(env, agent_draft(env), ledger.AUTO_BANK)


@pytestmark_agent
def test_an_enabled_addon_refuses_since_addons_never_run_for_the_assistant(env):
    ai(env)
    raw(env, "INSERT INTO company_addon (addon_key, enabled) VALUES ('demo', 1)")
    refused(env, agent_draft(env), ledger.AUTO_ADDON)


@pytestmark_agent
def test_the_person_must_hold_je_post_themselves(env):
    ai(env)
    env.role(CO, "DRAFTER", ["je.create", "ledger.view"])
    drafter = env.user("drafter")
    env.grant(drafter, CO, "DRAFTER")
    entry_id = ledger.create_entry(agent(env, drafter), entry_date="2026-03-15", lines=lines(env, 24000))
    with pytest.raises(PermissionDeniedError):
        auto(env, entry_id, user=drafter)
    assert entry_row(env, entry_id)["is_posted"] == 0


@pytestmark_agent
def test_a_person_cannot_use_the_auto_post_path(env):
    ai(env)
    entry_id = agent_draft(env)
    with pytest.raises(ValidationError):
        ledger.auto_post_entry(person(env), entry_id, read_checks_passed=True)


def test_a_persons_own_entry_is_never_auto_posted(env):
    ai(env)
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000))
    with pytest.raises(AutoPostRefusedError, match="Only the assistant's own entry"):
        auto(env, entry_id)


def test_the_agent_still_cannot_call_the_persons_posting(env):
    ai(env)
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000))
    with pytest.raises(PermissionDeniedError):
        ledger.post_journal_entry(agent(env), entry_id)


def test_agent_auto_post_is_only_for_je_post_and_an_agent(env):
    with pytest.raises(ValueError):
        authorize(agent(env), "je.create", agent_auto_post=True)
    with pytest.raises(ValueError):
        authorize(person(env), "je.post", agent_auto_post=True)


def auto_post_users(text_by_file):
    """Files that pass agent_auto_post: as a keyword, or as a string key built any way (a dict spread, a subscript,
    a concatenation or an f-string); B2 follow-up 2, verifier P3."""
    users = set()
    for name, text in text_by_file.items():
        tree = ast.parse(text)
        if any(isinstance(node, ast.keyword) and node.arg == "agent_auto_post" for node in ast.walk(tree)) \
                or "agent_auto_post" in source_strings(tree) or defaults_writers(tree):
            users.add(name)
    return sorted(users)


def test_only_the_posting_service_passes_agent_auto_post():
    files = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
             for p in sorted((ROOT / "modules").rglob("*.py"))}
    assert auto_post_users(files) == ["modules/services/ledger.py"]


@pytest.mark.parametrize("text", [
    'authorize(c, "je.post", agent_auto_post=True)',
    'authorize(c, "je.post", **{"agent_auto_post": True})',
    "authorize(c, 'je.post', **{'agent_auto_post': True})",
    'authorize(c, "je.post", **dict(agent_auto_post=True))',
    'kw = {}\nkw["agent_auto_post"] = True\nauthorize(c, "je.post", **kw)',
    'authorize(c, "je.post", **{"agent_" + "auto_post": True})',
    'authorize(c, "je.post", **{f"agent_{\'auto_post\'}": True})',
    'KEY = "agent_auto_post"\nauthorize(c, "je.post", **{KEY: True})',
    'def post(c, auto=False):\n    pass\npost.__defaults__ = (True,)',                       # owner 12/04 06:40
    'def post(c, *, auto=False):\n    pass\npost.__kwdefaults__ = {"auto": True}',
    'def post(c, *, auto=False):\n    pass\npost.__kwdefaults__["auto"] = True',
    'setattr(post, "__kwdefaults__", {"auto": True})',
    'def post(c, *, auto=False):\n    pass\npost.__kwdefaults__.update({"auto": True})',      # owner 12/04 15:12
    'def post(c, *, auto=False):\n    pass\npost.__kwdefaults__.update(auto=True)',
    'def post(c, auto=False):\n    pass\npost.__setattr__("__defaults__", (True,))',
])
def test_the_auto_post_scan_finds_every_spelling(text):
    assert auto_post_users({"modules/ai/ports.py": text}) == ["modules/ai/ports.py"]


@pytestmark_agent
def test_the_review_list_names_why_each_draft_waits(env):
    ai(env, on=0)
    entry_id = agent_draft(env)
    waiting = ledger.assistant_review_list(person(env))["waiting"]
    assert [(e["entry_id"], e["reason"]) for e in waiting] == [(entry_id, ledger.AUTO_CONTROL_OFF)]


# --- 3. An assistant-started import stops at review ------------------------------------------------------------------

ROWS = [{"txn_type": "Card purchase", "txn_date": "2026-03-10", "vendor_name": "Fuel Co", "amount_cents": 4210}]


@pytest.fixture
def reviewer(env):
    env.role(CO, "IMPORTREVIEW", ["import.approve", "ledger.view"])
    env.reviewer = env.user("reviewer")
    env.grant(env.reviewer, CO, "IMPORTREVIEW")
    env.grant_permission(CO, "POSTER", "import.run")
    return env


def test_the_assistant_stages_an_import_for_review_and_nothing_else(reviewer):
    env = reviewer
    batch_id = imports.stage_import(agent(env), "Card transactions", ROWS)
    batch = env.rows(CO, "SELECT * FROM import_batch WHERE batch_id = ?", (batch_id,))[0]
    rows = env.rows(CO, "SELECT * FROM staged_transaction WHERE batch_id = ?", (batch_id,))
    assert batch["status"] == "In review" and batch["origin"] == "Agent" and batch["entry_id"] is None
    assert [(r["status"], r["origin"], r["approved_by"]) for r in rows] == [("New", "Agent", None)]
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM journal_entry")[0]["n"] == 0


def test_the_assistant_cannot_accept_its_import(reviewer):
    env = reviewer
    batch_id = imports.stage_import(agent(env), "Card transactions", ROWS)
    events = len(env.events(CO))
    with pytest.raises(PermissionDeniedError, match="Only a person can accept an import"):
        imports.accept_import(agent(env, env.reviewer), batch_id)
    assert env.rows(CO, "SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,))[0]["status"] == "In review"
    assert len(env.events(CO)) == events + 1


def test_the_accept_runs_as_the_person(reviewer):
    env = reviewer
    batch_id = imports.stage_import(agent(env), "Card transactions", ROWS)
    assert imports.accept_import(ctx_of(env, env.reviewer), batch_id) == 1
    batch = env.rows(CO, "SELECT * FROM import_batch WHERE batch_id = ?", (batch_id,))[0]
    rows = env.rows(CO, "SELECT * FROM staged_transaction WHERE batch_id = ?", (batch_id,))
    assert batch["status"] == "Approved"
    assert [(r["status"], r["approved_by"], r["approved_at"]) for r in rows] == [("Approved", env.reviewer, NOW)]
    accept = audit_rows(env, "import_batch")[-1]
    assert (accept["origin"], accept["user_id"], accept["agent_run_id"]) == ("Human", env.reviewer, None)


def test_a_person_without_the_import_approval_cannot_accept(reviewer):
    env = reviewer
    batch_id = imports.stage_import(agent(env), "Card transactions", ROWS)
    with pytest.raises(PermissionDeniedError):
        imports.accept_import(person(env), batch_id)
    assert env.rows(CO, "SELECT status FROM import_batch WHERE batch_id = ?", (batch_id,))[0]["status"] == "In review"


def test_an_accepted_import_is_not_accepted_twice(reviewer):
    env = reviewer
    batch_id = imports.stage_import(agent(env), "Card transactions", ROWS)
    imports.accept_import(ctx_of(env, env.reviewer), batch_id)
    with pytest.raises(ValidationError, match="not waiting for review"):
        imports.accept_import(ctx_of(env, env.reviewer), batch_id)


# --- 4. An approved bank-line change is applied by the approver -----------------------------------------------------

@pytest.fixture
def bank(env):
    env.role(CO, "BANKAPPROVER", ["import.approve", "bank.import_edit", "ledger.view"])
    env.limit(CO, "BANKAPPROVER", "Import batch", 10 ** 12)
    env.approver = env.user("bankapprover")
    env.grant(env.approver, CO, "BANKAPPROVER")
    env.role(CO, "IMPORTONLY", ["import.approve", "ledger.view"])
    env.limit(CO, "IMPORTONLY", "Import batch", 10 ** 12)
    env.import_only = env.user("importonly")
    env.grant(env.import_only, CO, "IMPORTONLY")
    env.grant_permission(CO, "POSTER", "import.run")
    raw(env, "INSERT INTO bank_account (account_id, bank_name) VALUES (?, 'First Bank')", (A(env, "cash"),))
    bank_id = env.rows(CO, "SELECT bank_account_id FROM bank_account")[0]["bank_account_id"]
    with tx.write_transaction(env.path(CO), person(env)) as conn:          # a line the person imported
        env.line = conn.execute(
            "INSERT INTO bank_statement_line (bank_account_id, source, posted_date, description, amount_cents, "
            "fingerprint) VALUES (?, 'File', '2026-03-15', 'FUEL 1234', -1000, 'p1') RETURNING statement_line_id",
            (bank_id,)).fetchone()[0]
    return env


def line(env):
    return env.rows(CO, "SELECT * FROM bank_statement_line WHERE statement_line_id = ?", (env.line,))[0]


def test_the_assistants_request_holds_old_and_new_and_changes_nothing(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    request = env.rows(CO, "SELECT * FROM approval_request WHERE request_id = ?", (request_id,))[0]
    assert request["status"] == "Pending" and request["agent_run_id"] == 1
    assert json.loads(request["change_json"]) == {
        "old": {"description": "FUEL 1234"}, "new": {"description": "Fuel, truck 3"}, "row_version": 1,
        "line": {"posted_date": "2026-03-15", "description": "FUEL 1234", "amount_cents": -1000, "payee_text": None,
                 "check_number": None}}
    assert line(env)["description"] == "FUEL 1234"


def test_the_approvers_approval_applies_the_change_as_the_approver(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3",
                                                                       "amount_cents": -1050})
    assert bank_lines.approve_line_change(ctx_of(env, env.approver), request_id) == {"status": "Approved",
                                                                                      "notice": None}
    assert (line(env)["description"], line(env)["amount_cents"]) == ("Fuel, truck 3", -1050)
    change = audit_rows(env, "bank_statement_line")[-1]
    assert (change["action"], change["origin"], change["user_id"], change["agent_run_id"]) == \
        ("Update", "Human", env.approver, None)


def test_the_assistant_cannot_apply_the_change(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    with pytest.raises(PermissionDeniedError, match="Only a person can approve a bank line change"):
        bank_lines.approve_line_change(agent(env, env.approver), request_id)        # the service's own refusal
    with pytest.raises(PermissionDeniedError):
        approvals.approve(agent(env, env.approver), request_id)                     # and the approvals layer's
    assert line(env)["description"] == "FUEL 1234"
    assert env.rows(CO, "SELECT status FROM approval_request WHERE request_id = ?",
                    (request_id,))[0]["status"] == "Pending"


def test_an_approver_without_the_bank_line_code_cannot_apply_it(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    with pytest.raises(PermissionDeniedError):
        bank_lines.approve_line_change(ctx_of(env, env.import_only), request_id)
    assert line(env)["description"] == "FUEL 1234"


def test_a_line_changed_since_the_request_is_not_overwritten(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    with tx.write_transaction(env.path(CO), person(env)) as conn:
        conn.execute("UPDATE bank_statement_line SET description = 'FUEL 1234 STN' WHERE statement_line_id = ?",
                     (env.line,))
    with pytest.raises(ValidationError, match="changed after this request"):
        bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)
    assert line(env)["description"] == "FUEL 1234 STN"
    assert env.rows(CO, "SELECT status FROM approval_request WHERE request_id = ?",
                    (request_id,))[0]["status"] == "Pending"           # the approval rolled back with it


def test_the_requests_change_and_run_stay_fixed_for_a_person_too(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    for sql in ("UPDATE approval_request SET change_json = '{\"old\":{},\"new\":{\"description\":\"x\"}}' "
                "WHERE request_id = ?", "UPDATE approval_request SET agent_run_id = 2 WHERE request_id = ?"):
        with pytest.raises(SaveFailedError):
            with tx.write_transaction(env.path(CO), ctx_of(env, env.approver)) as conn:
                conn.execute(sql, (request_id,))


@pytest.mark.parametrize("new", [{}, {"status": "Posted"}, {"amount_cents": "10.50"}, {"bank_account_id": 2}])
def test_only_the_editable_fields_can_be_asked_for(bank, new):
    with pytest.raises(ValidationError):
        bank_lines.request_line_change(agent(bank), bank.line, new)


# --- 5. The delivery-ticket confirm runs as the person --------------------------------------------------------------

@pytest.fixture
def po(env):
    env.job = env.project(CO)
    env.role(CO, "FOREMAN", ["receiving.jobsite"], scope="Assigned")
    env.foreman = env.user("foreman")
    env.grant(env.foreman, CO, "FOREMAN")
    env.assign(CO, env.foreman, env.job)
    with env._company(CO) as c:
        cost_code = c.execute("INSERT INTO cost_code (code, name, cost_type_label) VALUES ('100', 'Materials', 'Wire') "
                              "RETURNING cost_code_id").fetchone()[0]
        material = c.execute("INSERT INTO material_code (code, description, unit_id, cost_code_id) "
                             "VALUES ('MAT-001', 'Wire 12 AWG', 2, ?) RETURNING material_id", (cost_code,)).fetchone()[0]
        env.po = c.execute("INSERT INTO purchase_order (po_type, vendor_id, project_id, status) "
                           "VALUES ('Materials', ?, ?, 'Sent') RETURNING po_id", (env.vendor, env.job)).fetchone()[0]
        env.po_line = c.execute(
            "INSERT INTO purchase_order_line (po_id, line_no, line_type, material_id, quantity, "
            "unit_cost_hundredth_cents, amount_cents, project_id, cost_code_id, match_type) "
            "VALUES (?, 1, 'Item', ?, 500, 3850, 19250, ?, ?, 'Three-way') RETURNING po_line_id",
            (env.po, material, env.job, cost_code)).fetchone()[0]
    return env


def confirm(env, ctx, project=None):
    return receiving.confirm_delivery_ticket(ctx, env.po, project_id=project or env.job, received_on="2026-03-18",
                                             lines=[{"po_line_id": env.po_line, "quantity": 200}])


def test_the_foreman_confirms_and_the_receipt_is_theirs(po):
    env = po
    receipt_id = confirm(env, ctx_of(env, env.foreman))
    receipt = env.rows(CO, "SELECT * FROM goods_receipt WHERE receipt_id = ?", (receipt_id,))[0]
    assert (receipt["kind"], receipt["received_by"], receipt["status"], receipt["project_id"]) == \
        ("Job site", env.foreman, "Posted", env.job)
    receipt_line = env.rows(CO, "SELECT * FROM goods_receipt_line WHERE receipt_id = ?", (receipt_id,))[0]
    assert (receipt_line["unit_cost_hundredth_cents"], receipt_line["amount_cents"]) == (3850, 7700)  # 200 ft @ $0.385
    made = audit_rows(env, "goods_receipt")[-1]
    assert (made["origin"], made["user_id"], made["agent_run_id"]) == ("Human", env.foreman, None)


def test_someone_without_the_receiving_code_cannot_confirm(po):
    env = po
    with pytest.raises(PermissionDeniedError):
        confirm(env, person(env))
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM goods_receipt")[0]["n"] == 0


def test_the_assistant_cannot_confirm_even_for_the_foreman(po):
    env = po
    with pytest.raises(PermissionDeniedError, match="Only a person can confirm"):
        confirm(env, agent(env, env.foreman))
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM goods_receipt")[0]["n"] == 0


def test_a_foreman_cannot_confirm_for_a_job_not_theirs(po):
    env = po
    other = env.project(CO)
    with pytest.raises(PermissionDeniedError):
        confirm(env, ctx_of(env, env.foreman), project=other)
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM goods_receipt")[0]["n"] == 0


def test_a_line_from_another_po_is_refused_and_nothing_is_saved(po):
    env = po
    with pytest.raises(ValidationError):
        receiving.confirm_delivery_ticket(ctx_of(env, env.foreman), env.po, project_id=env.job,
                                          received_on="2026-03-18", lines=[{"po_line_id": 999, "quantity": 1}])
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM goods_receipt")[0]["n"] == 0


# --- 6. Editing a draft whose request is Approved forces a cancel --------------------------------------------------

@pytest.fixture
def approving(env):
    company(env, manual_entry_approval=1, manual_entry_approval_threshold_cents=None, require_separate_approver=0)
    env.role(CO, "JEAPPROVER", ["je.approve", "ledger.view"])
    env.limit(CO, "JEAPPROVER", "Journal entry", 10 ** 12)
    env.approver = env.user("jeapprover")
    env.grant(env.approver, CO, "JEAPPROVER")
    return env


def test_editing_an_approved_draft_cancels_its_request_and_says_so(approving):
    env = approving
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000))
    request_id = ledger.submit_entry_for_approval(person(env), entry_id)
    assert approvals.approve(ctx_of(env, env.approver), request_id) == "Approved"
    result = ledger.update_entry(person(env), entry_id, lines=lines(env, 25000))
    assert result == {"approval_cancelled": True, "message": ledger.APPROVAL_CANCELLED_BY_EDIT["Approved"]}
    assert "approval was cancelled" in result["message"] and "Send it for approval again" in result["message"]
    assert env.rows(CO, "SELECT status FROM approval_request WHERE request_id = ?",
                    (request_id,))[0]["status"] == "Cancelled"
    with pytest.raises(Exception, match="approval was cancelled because the entry was changed"):
        ledger.post_journal_entry(person(env), entry_id, confirm=True)
    new_request = ledger.submit_entry_for_approval(person(env), entry_id)       # the edited draft needs a new one
    assert new_request != request_id


def test_editing_a_pending_draft_cancels_it_with_its_own_message(approving):
    env = approving
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000))
    ledger.submit_entry_for_approval(person(env), entry_id)
    result = ledger.update_entry(person(env), entry_id, description="Changed")
    assert result == {"approval_cancelled": True, "message": ledger.APPROVAL_CANCELLED_BY_EDIT["Pending"]}


def test_a_save_that_changes_nothing_keeps_the_approval(approving):
    env = approving
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000), description="x")
    request_id = ledger.submit_entry_for_approval(person(env), entry_id)
    approvals.approve(ctx_of(env, env.approver), request_id)
    assert ledger.update_entry(person(env), entry_id, description="x") == {"approval_cancelled": False,
                                                                          "message": None}
    assert env.rows(CO, "SELECT status FROM approval_request WHERE request_id = ?",
                    (request_id,))[0]["status"] == "Approved"


def test_an_edit_with_no_request_says_nothing(env):
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000))
    assert ledger.update_entry(person(env), entry_id, description="y") == {"approval_cancelled": False,
                                                                          "message": None}


# --- 7. The Codex approval clear ------------------------------------------------------------------------------------

def tick(env):
    raw(env, "UPDATE ai_setting SET warning_acknowledged_by = ?, warning_acknowledged_at = ? WHERE id = 1",
        (env.user_id, NOW))


def ai_row(env):
    return env.rows(CO, "SELECT * FROM ai_setting WHERE id = 1")[0]


def test_the_assistants_gate_clears_the_codex_tick_through_the_service_logged(env):
    env.grant_permission(CO, "POSTER", "ai.use")
    tick(env)
    assert ai_settings.clear_codex_approval(agent(env)) is True
    row = ai_row(env)
    assert (row["warning_acknowledged_by"], row["warning_acknowledged_at"]) == (None, None)
    logged = audit_rows(env, "ai_setting")[-1]
    assert (logged["action"], logged["origin"], logged["user_id"], logged["agent_run_id"]) == \
        ("Update", "System", env.user_id, 1)
    assert json.loads(logged["old_value"])["warning_acknowledged_by"] == env.user_id
    assert json.loads(logged["new_value"])["warning_acknowledged_by"] is None


def test_a_person_clears_it_the_same_way(env):
    env.grant_permission(CO, "POSTER", "ai.use")
    tick(env)
    assert ai_settings.clear_codex_approval(person(env)) is True
    assert ai_row(env)["warning_acknowledged_by"] is None
    assert audit_rows(env, "ai_setting")[-1]["origin"] == "System"


def test_with_no_tick_nothing_is_written(env):
    env.grant_permission(CO, "POSTER", "ai.use")
    before = audit_rows(env, "ai_setting")
    assert ai_settings.clear_codex_approval(agent(env)) is False
    assert audit_rows(env, "ai_setting") == before


def test_the_clear_needs_the_ai_permission(env):
    tick(env)
    with pytest.raises(PermissionDeniedError):
        ai_settings.clear_codex_approval(agent(env))
    assert ai_row(env)["warning_acknowledged_by"] == env.user_id


def test_the_assistant_still_cannot_write_ai_settings_directly(env):
    tick(env)
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute("UPDATE ai_setting SET warning_acknowledged_by = NULL, warning_acknowledged_at = NULL")
    assert ai_row(env)["warning_acknowledged_by"] == env.user_id


def test_the_fail_safe_stamp_is_refused_for_system_and_import(env):
    for origin in ("System", "Import"):
        with pytest.raises(ValidationError):
            ctx_of(env, env.user_id, origin).as_system_for_fail_safe()


# The two static scans below (ai_setting writers, agent_auto_post users) and their limit (owner 12/04 06:40, planning
# reading): they catch the spellings tested here, which include SQL comments anywhere in a statement, quoted and
# bracketed names with a schema prefix, strings built by +, %, .format() or an f-string, and any write to a
# function's __defaults__ or __kwdefaults__. Out of scope, by decision: reversed strings, "".join of fragments,
# bytes .decode(), .replace, %(name)s dict formatting and names imported from other modules. The scans are a review
# aid; the real control is the database guard (the Agent stamp's baseline triggers and the write connection's
# authorizer), which no spelling gets past.
# B2 follow-up 4 (owner 12/04 15:12): the defaults scan also catches a mutating method call on __kwdefaults__ or
# __defaults__ (f.__kwdefaults__.update(...)) and f.__setattr__("__defaults__", ...). Known false positives, kept as
# they are by that decision: getattr(f, "__defaults__") and hasattr(f, "__defaults__") (a read naming the attribute
# as a string), and a docstring or other string mentioning UPDATE ai_setting.

AI_SETTING_WORDS = ("warning_acknowledged", "as_system_for_fail_safe")
DEFAULTS_ATTRIBUTES = frozenset({"__defaults__", "__kwdefaults__"})
MUTATING_METHODS = frozenset({"update", "setdefault", "pop", "popitem", "clear", "__setitem__", "__delitem__",
                              "__ior__", "__init__"})
SETATTR_METHODS = frozenset({"__setattr__", "__delattr__"})


_SLOT = "\x00"          # a part of a built string the scan cannot read (a parameter, a call)
_WRITE = r"\b(?:UPDATE(?:\s+OR\s+\w+)?|INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|DELETE\s+FROM)\s+"
_OPEN, _CLOSE = r"[\"'`\[]", r"[\"'`\]]"     # double, single and back quotes, [brackets]
_SCHEMA = rf"(?:{_OPEN}?\w+{_CLOSE}?\s*\.\s*)?"    # main., "main"., [temp]. or any schema name
AI_SETTING_SQL = re.compile(_WRITE + _SCHEMA + _OPEN + r"?ai_setting\b", re.I)
SLOT_TABLE_SQL = re.compile(_WRITE + r"(?:\S*\.)?" + _OPEN + "?" + _SLOT, re.I)
SQL_COMMENT = re.compile(r"/\*.*?(?:\*/|$)|--[^\n]*", re.S)


def without_comments(sql):
    """The statement with every SQL comment (/* */ and --) made a space, as SQLite reads it."""
    return SQL_COMMENT.sub(" ", sql)


def defaults_writers(tree):
    """True when the module writes a function's __defaults__ or __kwdefaults__ (assignment, augmented assignment,
    del, a subscript store, or setattr with the name as a string): B2 follow-up 3, owner 12/04 06:40. Also a mutating
    method call on either (f.__kwdefaults__.update(...)) and f.__setattr__("__defaults__", ...): follow-up 4, 15:12."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in MUTATING_METHODS and isinstance(node.func.value, ast.Attribute) \
                and node.func.value.attr in DEFAULTS_ATTRIBUTES:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SETATTR_METHODS \
                and any(isinstance(a, ast.Constant) and a.value in DEFAULTS_ATTRIBUTES for a in node.args):
            return True
        if isinstance(node, ast.Attribute) and node.attr in DEFAULTS_ATTRIBUTES \
                and isinstance(node.ctx, (ast.Store, ast.Del)):
            return True
        if isinstance(node, (ast.Subscript,)) and isinstance(node.ctx, (ast.Store, ast.Del)) \
                and isinstance(node.value, ast.Attribute) and node.value.attr in DEFAULTS_ATTRIBUTES:
            return True
        if isinstance(node, ast.Call) and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) \
                and node.args[1].value in DEFAULTS_ATTRIBUTES:
            return True
    return False


def source_strings(tree):
    """Every string the module builds, as far as it can be read: constants, f-strings, + and % joins, .format(), and
    names assigned a constant string; a part it cannot read becomes _SLOT."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            names.update({t.id: node.value.value for t in node.targets if isinstance(t, ast.Name)})
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):          # def f(table="ai_setting")
            args = node.args.args[len(node.args.args) - len(node.args.defaults):] if node.args.defaults else []
            names.update({a.arg: d.value for a, d in zip(args, node.args.defaults)
                          if isinstance(d, ast.Constant) and isinstance(d.value, str)})

    def text(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return names.get(node.id)
        if isinstance(node, ast.JoinedStr):
            return "".join(text(v) or _SLOT for v in node.values)
        if isinstance(node, ast.FormattedValue):
            return text(node.value) or _SLOT
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = text(node.left), text(node.right)
            return None if left is None and right is None else (left or _SLOT) + (right or _SLOT)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and text(node.left) is not None:
            parts = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
            out = text(node.left)
            for part in parts:
                out = out.replace("%s", text(part) or _SLOT, 1)
            return out
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format" \
                and text(node.func.value) is not None:
            values = iter(text(a) or _SLOT for a in node.args)
            return re.sub(r"\{[^{}]*\}", lambda m: next(values, _SLOT), text(node.func.value))
        return None

    found = set()
    for node in ast.walk(tree):
        value = text(node)
        if value is not None:
            found.add(value)
    return found


def ai_setting_writers(text_by_file):
    """Files that write ai_setting or use the fail-safe stamp. Catches spacing, line breaks, main.ai_setting, quoted
    names, REPLACE INTO and INSERT OR REPLACE, and a table name built by +, %, .format() or an f-string; a write to a
    table the scan cannot read counts when the file names ai_setting at all (B2 follow-up 2, verifier P3)."""
    writers = set()
    for name, text in text_by_file.items():
        if any(word in text.lower() for word in AI_SETTING_WORDS):
            writers.add(name)
            continue
        tree = ast.parse(text)
        if defaults_writers(tree):
            writers.add(name)
            continue
        strings = [without_comments(value) for value in source_strings(tree)]
        if any(AI_SETTING_SQL.search(value) for value in strings) or (
                "ai_setting" in text.lower() and any(SLOT_TABLE_SQL.search(value) for value in strings)):
            writers.add(name)
    return sorted(writers)


def test_only_the_ai_settings_service_writes_ai_setting_or_uses_the_fail_safe_stamp():
    files = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
             for p in [*sorted((ROOT / "modules").rglob("*.py")), ROOT / "app_strata.pyw"]}
    allowed = {"modules/services/ai_settings.py", "modules/services/context.py"}
    assert set(ai_setting_writers(files)) - allowed == set()
    assert "modules/services/ai_settings.py" in ai_setting_writers(files)


@pytest.mark.parametrize("text", [
    "conn.execute('update AI_SETTING set provider = NULL')",
    'conn.execute("UPDATE  ai_setting SET provider = NULL")',
    'conn.execute("UPDATE main.ai_setting SET provider = NULL")',
    'conn.execute("UPDATE \\"main\\".\\"ai_setting\\" SET provider = NULL")',
    'conn.execute("""UPDATE\n    ai_setting\n    SET provider = NULL""")',
    'conn.execute("UPDATE\\tai_setting SET provider = NULL")',
    'table = "ai_setting"\nconn.execute(f"UPDATE {table} SET provider = NULL")',
    'conn.execute(f"UPDATE {\'ai_setting\'} SET provider = NULL")',
    'conn.execute("UPDATE " + "ai_setting" + " SET provider = NULL")',
    'conn.execute("UPDATE ai_" + "setting SET provider = NULL")',
    'conn.execute("UPDATE %s SET provider = NULL" % "ai_setting")',
    'conn.execute("UPDATE {} SET provider = NULL".format("ai_setting"))',
    'def clear(conn, table="ai_setting"):\n    conn.execute(f"UPDATE {table} SET provider = NULL")',
    'def clear(conn, table):\n    conn.execute(f"UPDATE {table} SET provider = NULL")\nclear(c, "ai_setting")',
    'conn.execute("REPLACE INTO ai_setting (id) VALUES (1)")',
    'conn.execute("INSERT OR REPLACE INTO ai_setting (id) VALUES (1)")',
    'conn.execute("insert into ai_setting (id) values (1)")',
    'conn.execute("DELETE FROM ai_setting")',
    'conn.execute("UPDATE /* x */ ai_setting SET provider = NULL")',                  # owner 12/04 06:40
    'conn.execute("""UPDATE -- x\nai_setting SET provider = NULL""")',
    'conn.execute("UPDATE main./**/ai_setting SET provider = NULL")',
    'conn.execute("DELETE/* x */FROM/* y */ai_setting")',
    "conn.execute(\"UPDATE 'ai_setting' SET provider = NULL\")",
    'conn.execute("UPDATE [ai_setting] SET provider = NULL")',
    'conn.execute(\'UPDATE "ai_setting" SET provider = NULL\')',
    'conn.execute("UPDATE [main].[ai_setting] SET provider = NULL")',
    "conn.execute(\"DELETE FROM 'main'.'ai_setting'\")",
    'conn.execute("DELETE FROM temp . ai_setting")',
    'def clear(conn, table="contact"):\n    pass\nclear.__defaults__ = ("ai_setting",)',
    'def clear(conn, *, table="contact"):\n    pass\nclear.__kwdefaults__ = {"table": "ai_setting"}',
    'setattr(clear, "__defaults__", ("ai_setting",))',
    'def clear(conn, *, table="contact"):\n    pass\nclear.__kwdefaults__.update({"table": "ai_setting"})',
    'def clear(conn, table="contact"):\n    pass\nclear.__setattr__("__defaults__", ("ai_setting",))',
])
def test_the_writer_scan_finds_every_spelling(text):
    assert ai_setting_writers({"modules/ai/ports.py": text}) == ["modules/ai/ports.py"]


def test_the_writer_scan_lets_a_read_through():
    assert ai_setting_writers({"modules/ai/ports.py": 'conn.execute("SELECT provider FROM ai_setting")'}) == []
    assert ai_setting_writers({"modules/ai/ports.py": 'conn.execute("SELECT 1 -- UPDATE ai_setting")'}) == []
    assert ai_setting_writers({"modules/ai/ports.py": 'x = f.__defaults__'}) == []
    assert ai_setting_writers({"modules/ai/ports.py": 'x = f.__kwdefaults__.get("table")'}) == []


# --- 9. B2 follow-up 2 (verifier findings; owner 12/04 01:55, 02:55, 03:00) ----------------------------------------

def edit_line(env, **values):
    """A person's edit of the bank line, as a service makes it (row_version up by one)."""
    assignments = ", ".join(f"{name} = ?" for name in values)
    with tx.write_transaction(env.path(CO), person(env)) as conn:
        conn.execute(f"UPDATE bank_statement_line SET {assignments}, row_version = row_version + 1 "
                     "WHERE statement_line_id = ?", (*values.values(), env.line))


def request_status(env, request_id):
    return env.rows(CO, "SELECT status FROM approval_request WHERE request_id = ?", (request_id,))[0]["status"]


@pytest.mark.parametrize("who", ["import_only", "approver"])
def test_the_approvals_page_never_approves_a_bank_line_change(bank, who):
    """Verifier P2: approvals.approve refuses a bank line request, so none ends Approved with its change unapplied."""
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    with pytest.raises(ValidationError, match="from Bank lines"):
        approvals.approve(ctx_of(env, getattr(env, who)), request_id)
    assert request_status(env, request_id) == "Pending" and line(env)["description"] == "FUEL 1234"
    assert bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)["status"] == "Approved"
    assert line(env)["description"] == "Fuel, truck 3"


def test_approve_and_apply_is_only_for_a_request_its_service_applies(env):
    company(env, manual_entry_approval=1, manual_entry_approval_threshold_cents=None, require_separate_approver=0)
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000))
    request_id = ledger.submit_entry_for_approval(person(env), entry_id)
    with pytest.raises(ValueError):
        approvals.approve_and_apply(person(env), request_id, on_approved=lambda conn, row: None)
    assert request_status(env, request_id) == "Pending"


def approve_and_apply_users(text_by_file):
    """Files that reach approve_and_apply other than approvals.py, which defines it: as an attribute, an import by name
    (any alias), a bare name, or the name as a string (getattr); B2 follow-up 3, O1."""
    users = set()
    for name, text in text_by_file.items():
        for node in ast.walk(ast.parse(text)):
            if (isinstance(node, ast.Attribute) and node.attr == "approve_and_apply") \
                    or (isinstance(node, ast.ImportFrom) and any(a.name == "approve_and_apply" for a in node.names)) \
                    or (isinstance(node, ast.Name) and node.id == "approve_and_apply") \
                    or (isinstance(node, ast.Constant) and node.value == "approve_and_apply"):
                users.add(name)
    return sorted(users - {"modules/services/approvals.py"})


def test_only_bank_lines_calls_approve_and_apply():
    files = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
             for p in sorted((ROOT / "modules").rglob("*.py"))}
    assert approve_and_apply_users(files) == ["modules/services/bank_lines.py"]


@pytest.mark.parametrize("text", [
    "from modules.services.approvals import approve_and_apply\napprove_and_apply(c, 1, on_approved=f)",
    "from modules.services.approvals import approve_and_apply as go\ngo(c, 1, on_approved=f)",
    "from modules.services import approvals as a\na.approve_and_apply(c, 1, on_approved=f)",
    'from modules.services import approvals\ngetattr(approvals, "approve_and_apply")(c, 1, on_approved=f)',
])
def test_the_caller_scan_finds_every_spelling(text):
    assert approve_and_apply_users({"modules/ai/ports.py": text}) == ["modules/ai/ports.py"]


def apply_approved_change(conn, request, *, seen_version):     # bank_lines' name, but not its function
    """A do-nothing stand-in with the same name and signature."""


@pytest.mark.parametrize("stand_in", [lambda conn, row, **kw: None, apply_approved_change],
                         ids=["do-nothing", "same-name"])
def test_approve_and_apply_takes_only_bank_lines_own_apply_function(bank, stand_in):
    """B2 follow-up 3, O1: a module passing any other function (a do-nothing one, or one named like bank_lines') is
    refused before anything is recorded; the request stays Pending and the line unchanged."""
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    actions = len(audit_rows(env, "approval_action"))
    with pytest.raises(ValueError, match="its own function"):
        approvals.approve_and_apply(ctx_of(env, env.approver), request_id, on_approved=stand_in,
                                    apply_args={"seen_version": line(env)["row_version"]})
    assert request_status(env, request_id) == "Pending" and line(env)["description"] == "FUEL 1234"
    assert len(audit_rows(env, "approval_action")) == actions
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM approval_action WHERE request_id = ?", (request_id,))[0]["n"] == 0


def test_another_field_changed_since_filing_is_applied_with_a_notice(bank):
    """Owner 12/04 01:55 / 03:00: the change is applied and the approver is told what changed, in the audit row too."""
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    edit_line(env, amount_cents=-1050, payee_text="Shell")
    notice = ("The amount changed from −$10.00 to −$10.50 after this request was filed. "
              'The payee changed from blank to "Shell" after this request was filed.')
    assert bank_lines.line_change_notice(ctx_of(env, env.approver), request_id) == notice
    result = bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)
    assert result == {"status": "Approved", "notice": notice}
    assert (line(env)["description"], line(env)["amount_cents"], line(env)["payee_text"]) == \
        ("Fuel, truck 3", -1050, "Shell")
    approved = [r for r in audit_rows(env, "approval_action") if json.loads(r["new_value"])["decision"] == "Approve"]
    assert json.loads(approved[-1]["new_value"])["reason"] == notice and approved[-1]["user_id"] == env.approver


def test_a_change_to_no_listed_field_still_gives_a_notice(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    edit_line(env, external_id="T-77")
    assert bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)["notice"] == \
        bank_lines.SOMETHING_CHANGED


def test_an_edit_to_a_field_the_request_changes_still_makes_it_out_of_date(bank):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"amount_cents": -1200})
    edit_line(env, amount_cents=-1100)
    with pytest.raises(ValidationError, match="changed after this request"):
        bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)
    assert line(env)["amount_cents"] == -1100 and request_status(env, request_id) == "Pending"


@pytest.fixture
def small_approver(bank):
    env = bank
    env.role(CO, "SMALLBANK", ["import.approve", "bank.import_edit", "ledger.view"])
    env.limit(CO, "SMALLBANK", "Import batch", 50000)                   # $500.00
    env.small = env.user("smallbank")
    env.grant(env.small, CO, "SMALLBANK")
    return env


def test_the_limit_is_checked_against_the_amount_on_the_line_now(small_approver):
    """Owner 12/04 03:00: filed on a −$10.00 line now −$9,999.99, an approver with a $500 limit is refused and the
    request stays open for someone with a higher limit."""
    env = small_approver
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    edit_line(env, amount_cents=-999999)
    with pytest.raises(PermissionDeniedError, match="over your approval limit"):
        bank_lines.approve_line_change(ctx_of(env, env.small), request_id)
    assert request_status(env, request_id) == "Pending" and line(env)["description"] == "FUEL 1234"
    result = bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)
    assert result == {"status": "Approved",
                      "notice": "The amount changed from −$10.00 to −$9,999.99 after this request was filed."}
    assert line(env)["description"] == "Fuel, truck 3"


def test_within_the_limit_the_small_approver_applies_it(small_approver):
    env = small_approver
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    edit_line(env, amount_cents=-50000)
    assert bank_lines.approve_line_change(ctx_of(env, env.small), request_id)["status"] == "Approved"


def test_the_requested_amount_is_the_one_checked_when_the_request_changes_it(small_approver):
    env = small_approver
    request_id = bank_lines.request_line_change(person(env), env.line, {"amount_cents": -60000})
    with pytest.raises(PermissionDeniedError, match="over your approval limit"):
        bank_lines.approve_line_change(ctx_of(env, env.small), request_id)
    assert line(env)["amount_cents"] == -1000


def test_a_line_changed_while_approving_is_not_overwritten(bank, monkeypatch):
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    real = bank_lines.check_approval_limit

    def edit_meanwhile(*args, **kwargs):
        real(*args, **kwargs)
        edit_line(env, amount_cents=-2000)
    monkeypatch.setattr(bank_lines, "check_approval_limit", edit_meanwhile)
    with pytest.raises(ValidationError, match="changed while you were approving"):
        bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)
    assert line(env)["description"] == "FUEL 1234" and request_status(env, request_id) == "Pending"


def test_the_change_is_applied_only_after_the_last_approver(bank):
    """Verifier M5: on_approved runs only on the final Approved status, never on a partial approval."""
    env = bank
    env.role(CO, "BANKSECOND", ["import.approve", "bank.import_edit", "ledger.view"])
    env.limit(CO, "BANKSECOND", "Import batch", 10 ** 12)
    second = env.user("banksecond")
    env.grant(second, CO, "BANKSECOND")
    env.grant_permission(CO, "POSTER", "company.roles.manage")
    approvals.create_policy(person(env), "Two-step bank changes", "Import batch", 0, None,
                            [(1, "BANKAPPROVER", 1), (2, "BANKSECOND", 1)])
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    assert bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)["status"] == "Pending"
    assert line(env)["description"] == "FUEL 1234" and line(env)["row_version"] == 1
    assert bank_lines.approve_line_change(ctx_of(env, second), request_id)["status"] == "Approved"
    assert line(env)["description"] == "Fuel, truck 3"


def other_job_po(env, *, header_job, line_job):
    with env._company(CO) as c:
        po = c.execute("INSERT INTO purchase_order (po_type, vendor_id, project_id, status) "
                       "VALUES ('Materials', ?, ?, 'Sent') RETURNING po_id", (env.vendor, header_job)).fetchone()[0]
        po_line = c.execute(                                         # the fixture's line, on this PO and job
            "INSERT INTO purchase_order_line (po_id, line_no, line_type, material_id, quantity, "
            "unit_cost_hundredth_cents, amount_cents, project_id, cost_code_id, match_type) "
            "SELECT ?, 1, line_type, material_id, quantity, unit_cost_hundredth_cents, amount_cents, ?, cost_code_id, "
            "match_type FROM purchase_order_line WHERE po_line_id = ? RETURNING po_line_id",
            (po, line_job, env.po_line)).fetchone()[0]
    return po, po_line


@pytest.mark.parametrize("on", ["header", "line", "both"])
def test_a_foreman_cannot_receive_another_jobs_po_by_naming_their_own(po, on):
    """Verifier P2: a foreman on job A names job A for job B's PO."""
    env = po
    job_b = env.project(CO)
    po_id, po_line = other_job_po(env, header_job=job_b if on in ("header", "both") else env.job,
                                  line_job=job_b if on in ("line", "both") else env.job)
    with pytest.raises(ValidationError, match="for another job"):
        receiving.confirm_delivery_ticket(ctx_of(env, env.foreman), po_id, project_id=env.job,
                                          received_on="2026-03-18", lines=[{"po_line_id": po_line, "quantity": 1}])
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM goods_receipt")[0]["n"] == 0


def test_a_po_with_no_job_is_not_received_at_a_job_site(po):
    env = po
    po_id, po_line = other_job_po(env, header_job=None, line_job=None)
    with pytest.raises(ValidationError, match="isn't for a job"):
        receiving.confirm_delivery_ticket(ctx_of(env, env.foreman), po_id, project_id=env.job,
                                          received_on="2026-03-18", lines=[{"po_line_id": po_line, "quantity": 1}])


def test_a_po_whose_lines_name_the_job_is_received(po):
    env = po
    po_id, po_line = other_job_po(env, header_job=None, line_job=env.job)
    assert receiving.confirm_delivery_ticket(ctx_of(env, env.foreman), po_id, project_id=env.job,
                                             received_on="2026-03-18", lines=[{"po_line_id": po_line, "quantity": 1}])


def analyzed(env):
    """A person's ANALYZE, which makes sqlite_stat1 (and sqlite_stat4 where SQLite has it)."""
    with env._company(CO) as c:
        c.execute("ANALYZE")
    return env.rows(CO, "SELECT * FROM sqlite_stat1 ORDER BY tbl, idx")


@pytest.mark.parametrize("statement", [
    "INSERT INTO sqlite_stat1 (tbl, idx, stat) VALUES ('contact', NULL, '9')", "DELETE FROM sqlite_stat1",
    "UPDATE sqlite_stat1 SET stat = '1'", "DELETE FROM main.SQLITE_STAT1",
    "INSERT INTO Sqlite_Stat1 VALUES ('a', 'b', '1')",
])
def test_the_agent_never_writes_the_planner_statistics(env, statement):
    """Verifier P3: sqlite_stat1 (and every sqlite_stat* table) is never written by the Agent."""
    before = analyzed(env)
    assert before
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(statement)
    assert env.rows(CO, "SELECT * FROM sqlite_stat1 ORDER BY tbl, idx") == before


@pytest.mark.parametrize("table", ["sqlite_stat1", "sqlite_stat2", "sqlite_stat3", "sqlite_stat4", "SQLITE_STAT4"])
def test_the_authorizer_alone_denies_every_stat_table(table):
    for action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
        assert database._refuse_ddl_authorizer(action, table, None, "main", None) == sqlite3.SQLITE_DENY
    assert database._refuse_ddl_authorizer(sqlite3.SQLITE_READ, table, "stat", "main", None) == sqlite3.SQLITE_OK


def test_the_agent_still_reads_the_planner_statistics(env):
    analyzed(env)
    with agent_tx(env) as conn:
        conn.execute("SELECT * FROM sqlite_stat1").fetchall()


@pytest.mark.parametrize("name", ["load_extension", "LOAD_EXTENSION", "Load_Extension"])
def test_the_agents_write_connection_refuses_load_extension(env, name):
    """Verifier M1: the denial is the authorizer's. WHERE 0 means the function is never called, so only the authorizer
    (at prepare) can refuse it; Python's own extension-loading switch never gets the chance."""
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(f"SELECT {name}('x') WHERE 0")
    assert database._refuse_ddl_authorizer(sqlite3.SQLITE_FUNCTION, None, name, None, None) == sqlite3.SQLITE_DENY


def test_the_read_credit_wording():
    assert ledger.AUTO_NOT_A_READ_BILL == "Only bills and credits the assistant read can post automatically."


# --- 10. B2 follow-up 3 (re-verify O2, O3; owner 12/04 06:40) -------------------------------------------------------

def test_the_change_is_applied_only_after_the_third_approval_of_three(bank):
    """Re-verify O2: a three-step chain; nothing changes after the 1st or 2nd approval, only after the 3rd."""
    env = bank
    env.grant_permission(CO, "POSTER", "company.roles.manage")
    steps = [(1, "BANKAPPROVER", 1)]
    users = [env.approver]
    for number, code in ((2, "BANKSECOND"), (3, "BANKTHIRD")):
        env.role(CO, code, ["import.approve", "bank.import_edit", "ledger.view"])
        env.limit(CO, code, "Import batch", 10 ** 12)
        users.append(env.user(code.lower()))
        env.grant(users[-1], CO, code)
        steps.append((number, code, 1))
    approvals.create_policy(person(env), "Three-step bank changes", "Import batch", 0, None, steps)
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    for user in users[:2]:
        assert bank_lines.approve_line_change(ctx_of(env, user), request_id)["status"] == "Pending"
        assert line(env)["description"] == "FUEL 1234" and line(env)["row_version"] == 1
        assert request_status(env, request_id) == "Pending"
    assert bank_lines.approve_line_change(ctx_of(env, users[2]), request_id)["status"] == "Approved"
    assert line(env)["description"] == "Fuel, truck 3" and line(env)["row_version"] == 2


@pytest.fixture
def mixed_po(po):
    """Re-verify O3: one PO (no job on the header) with a line for job A (the foreman's) and a line for job B."""
    env = po
    env.job_b = env.project(CO)
    env.mixed, env.line_a = other_job_po(env, header_job=None, line_job=env.job)
    with env._company(CO) as c:
        env.line_b = c.execute(
            "INSERT INTO purchase_order_line (po_id, line_no, line_type, material_id, quantity, "
            "unit_cost_hundredth_cents, amount_cents, project_id, cost_code_id, match_type) "
            "SELECT po_id, 2, line_type, material_id, quantity, unit_cost_hundredth_cents, amount_cents, ?, "
            "cost_code_id, match_type FROM purchase_order_line WHERE po_line_id = ? RETURNING po_line_id",
            (env.job_b, env.line_a)).fetchone()[0]
    return env


def receive_mixed(env, *po_lines):
    return receiving.confirm_delivery_ticket(ctx_of(env, env.foreman), env.mixed, project_id=env.job,
                                             received_on="2026-03-18",
                                             lines=[{"po_line_id": i, "quantity": 1} for i in po_lines])


def test_a_mixed_job_po_receives_only_job_a_lines_under_job_a(mixed_po):
    """Planning reading of 12/04 04:45: only the lines being received are checked, so job A's line is received under
    job A although the PO also has a line for job B."""
    env = mixed_po
    receipt = receive_mixed(env, env.line_a)
    assert [r["po_line_id"] for r in env.rows(CO, "SELECT po_line_id FROM goods_receipt_line WHERE receipt_id = ?",
                                              (receipt,))] == [env.line_a]


@pytest.mark.parametrize("which", ["b_only", "a_and_b"])
def test_a_job_b_line_is_never_received_under_job_a(mixed_po, which):
    env = mixed_po
    with pytest.raises(ValidationError, match="for another job"):
        receive_mixed(env, *([env.line_b] if which == "b_only" else [env.line_a, env.line_b]))
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM goods_receipt")[0]["n"] == 0


def bens_statistics(env):
    """Ben runs Optimize database (ANALYZE) as a person. One row is then set as if the data had grown since, so an
    ANALYZE that ran again would rewrite it; the test can see whether the assistant's ANALYZE ran."""
    analyzed(env)
    raw(env, "UPDATE sqlite_stat1 SET stat = '987654 3' WHERE rowid = (SELECT MIN(rowid) FROM sqlite_stat1)")
    return env.rows(CO, "SELECT * FROM sqlite_stat1 ORDER BY tbl, idx")


@pytest.mark.parametrize("statement", ["ANALYZE", "analyze main", "ANALYZE contact", "Analyze main.contact"])
def test_the_agents_analyze_is_refused_after_a_persons_and_keeps_his_statistics(env, statement):
    """Owner 12/04 06:40: after Ben runs Optimize database, the assistant's ANALYZE is refused and sqlite_stat1 keeps
    Ben's statistics."""
    before = bens_statistics(env)
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(statement)
    assert env.rows(CO, "SELECT * FROM sqlite_stat1 ORDER BY tbl, idx") == before


def test_the_agents_analyze_is_refused_on_a_file_never_analyzed(env):
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute("ANALYZE")
    assert env.rows(CO, "SELECT COUNT(*) AS n FROM sqlite_master WHERE name LIKE 'sqlite_stat%'")[0]["n"] == 0


@pytest.mark.parametrize("statement", ["REINDEX", "reindex contact", "REINDEX main.contact"])
def test_the_agents_reindex_is_refused(env, statement):
    with pytest.raises(SaveFailedError):
        with agent_tx(env) as conn:
            conn.execute(statement)


def test_a_persons_analyze_and_reindex_still_work(env):
    with tx.write_transaction(env.path(CO), person(env)) as conn:
        conn.execute("ANALYZE")
        conn.execute("REINDEX")
        assert conn.execute("SELECT COUNT(*) FROM sqlite_stat1").fetchone()[0] > 0


@pytest.mark.parametrize("action", [sqlite3.SQLITE_ANALYZE, sqlite3.SQLITE_REINDEX])
def test_the_authorizer_alone_denies_analyze_and_reindex(action):
    assert database._refuse_ddl_authorizer(action, "contact", None, "main", None) == sqlite3.SQLITE_DENY


# --- 11. B2 follow-up 4 (re-verify svv5; owner 12/04 15:12) ---------------------------------------------------------

def test_rebinding_the_apply_function_after_import_changes_nothing_bank_lines_applies(bank, monkeypatch):
    """Bank lines applies its own apply step, captured at import: a module that rebinds
    bank_lines.apply_approved_change to a do-nothing function cannot make an approval end Approved unapplied."""
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    monkeypatch.setattr(bank_lines, "apply_approved_change", lambda conn, request, **kwargs: None)
    assert bank_lines.approve_line_change(ctx_of(env, env.approver), request_id)["status"] == "Approved"
    assert line(env)["description"] == "Fuel, truck 3"


def test_the_rebound_function_is_refused_by_approve_and_apply(bank, monkeypatch):
    """The rebound module attribute is not the captured apply step, so approve_and_apply refuses it too."""
    env = bank
    request_id = bank_lines.request_line_change(agent(env), env.line, {"description": "Fuel, truck 3"})
    monkeypatch.setattr(bank_lines, "apply_approved_change", lambda conn, request, **kwargs: None)
    with pytest.raises(ValueError, match="its own function"):
        approvals.approve_and_apply(ctx_of(env, env.approver), request_id,
                                    on_approved=bank_lines.apply_approved_change,
                                    apply_args={"seen_version": line(env)["row_version"]})
    assert request_status(env, request_id) == "Pending" and line(env)["description"] == "FUEL 1234"


# The scan below flags, from any other module, a change to a modules.services module or a name imported from one:
# a store, del or setattr on its attribute (plain and augmented assignment, del, setattr/delattr and
# __setattr__/__delattr__); and (B2 follow-up 5, owner 12/04 17:20) a subscript store or del on one of its tables, a
# mutating method call on one (update, setdefault, pop, popitem, clear, append, extend, insert, remove, discard, add),
# and a write through vars(m) or m.__dict__. The module may be reached by import, from-import, an alias, a dotted
# path or a relative import. Out of scope by planning reading (12/04 17:20, under 06:40): sys.modules and importlib
# lookups, and a module passed in as an argument. Those are deliberate evasion, and the read-only tables (below) cover
# their effect on the tables. Like the scans above, it is a review aid.

SERVICES = "modules.services"
TABLE_MUTATORS = frozenset({"update", "setdefault", "pop", "popitem", "clear", "append", "extend", "insert", "remove",
                            "discard", "add", "__setitem__", "__delitem__"})


def _dotted_module(path):
    """"modules/services/bank_lines.py" -> "modules.services.bank_lines"; a package's __init__ -> the package."""
    parts = path.rsplit(".", 1)[0].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def service_module_rebinders(text_by_file):
    """Files that store, delete or setattr an attribute of a modules.services module other than their own."""
    found = set()
    for name, text in text_by_file.items():
        own = _dotted_module(name)
        package = own if name.endswith("__init__.py") else own.rsplit(".", 1)[0]
        tree = ast.parse(text)
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    aliases[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".")
                    parts = parts[:len(parts) - (node.level - 1)]
                    base = ".".join(parts + ([node.module] if node.module else []))
                for a in node.names:
                    aliases[a.asname or a.name] = f"{base}.{a.name}"

        def dotted(node):
            if isinstance(node, ast.Name):
                return aliases.get(node.id)
            if isinstance(node, ast.Attribute) and node.attr != "__dict__":     # m.__dict__: the namespace rule
                head = dotted(node.value)
                return head and f"{head}.{node.attr}"
            return None

        def is_other_service(node):
            path = dotted(node)
            return path is not None and (path == SERVICES or path.startswith(SERVICES + ".")) \
                and path != own and not path.startswith(own + ".")

        def table_of(node):
            """The object a subscript chain starts from: m.TABLE["a"]["b"] -> m.TABLE."""
            while isinstance(node, ast.Subscript):
                node = node.value
            return node

        def is_namespace(node):
            """vars(m) or m.__dict__, for a services module m other than this one."""
            node = table_of(node)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "vars" \
                    and len(node.args) == 1:
                return is_other_service(node.args[0])
            return isinstance(node, ast.Attribute) and node.attr == "__dict__" and is_other_service(node.value)

        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)) \
                    and is_other_service(node.value):
                found.add(name)
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)) \
                    and is_other_service(table_of(node)):                         # m.TABLE["x"] = ..., del ...
                found.add(name)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in TABLE_MUTATORS and is_other_service(table_of(node.func.value)):
                found.add(name)                                                    # m.TABLE.update(...)
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)) \
                    and is_namespace(node.value):                                  # vars(m)["x"] = ...
                found.add(name)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in TABLE_MUTATORS and is_namespace(node.func.value):
                found.add(name)                                                    # m.__dict__.update(...)
            elif isinstance(node, ast.Call) and node.args and (
                    (isinstance(node.func, ast.Name) and node.func.id in ("setattr", "delattr")
                     and is_other_service(node.args[0]))
                    or (isinstance(node.func, ast.Attribute) and node.func.attr in SETATTR_METHODS
                        and (is_other_service(node.func.value) or is_other_service(node.args[0])))):
                found.add(name)
    return sorted(found)


def test_no_module_rebinds_an_attribute_of_a_service_module():
    files = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
             for p in [*sorted((ROOT / "modules").rglob("*.py")), ROOT / "app_strata.pyw"]}
    assert service_module_rebinders(files) == []


@pytest.mark.parametrize("text", [
    "from modules.services import bank_lines\nbank_lines.apply_approved_change = noop",
    'from modules.services import bank_lines\nsetattr(bank_lines, "apply_approved_change", noop)',
    "from modules.services import bank_lines\ndel bank_lines.apply_approved_change",
    "from modules.services import bank_lines as bl\nbl.apply_approved_change = noop",
    "import modules.services.bank_lines as bl\nbl.x = 1",
    "import modules.services.bank_lines\nmodules.services.bank_lines.apply_approved_change = noop",
    "from modules import services\nservices.bank_lines._APPLY = noop",
    'from modules.services import bank_lines\ndelattr(bank_lines, "_APPLY")',
    'from modules.services import bank_lines\nobject.__setattr__(bank_lines, "_APPLY", noop)',
    "from modules.services import approvals\napprovals.APPLIED_BY_ITS_SERVICE = {}",
    "from modules.services import money\nmoney.LIMIT += 1",
    "from modules.services.bank_lines import approve_line_change\napprove_line_change.__wrapped__ = noop",
    # B2 follow-up 5 (owner 12/04 17:20): a table changed in place, and writes through vars() and __dict__.
    'from modules.services import approvals\napprovals.APPLIED_BY_ITS_SERVICE["x"] = "noop"',
    'from modules.services import approvals\ndel approvals.APPLIED_BY_ITS_SERVICE["bank_statement_line"]',
    'import modules.services.role_templates as rt\nrt.ROLES["Viewer"]["sensitive"] = ("je.approve",)',
    'from modules.services.permissions import APPROVE_PERMISSION\nAPPROVE_PERMISSION["Bill"] = "ai.use"',
    *[f"from modules.services import approvals\napprovals.APPLIED_BY_ITS_SERVICE.{call}"
      for call in ('update(x=1)', 'setdefault("x", 1)', 'pop("bank_statement_line")', "popitem()", "clear()")],
    *[f"from modules.services import permissions as p\np.AGENT_ALLOWED.{call}"
      for call in ('add("je.post")', 'discard("ai.use")', 'remove("ai.use")')],
    *[f"from modules.services import role_templates\nrole_templates.ROLES['Viewer']['extra'].{call}"
      for call in ('append("je.post")', 'extend(["je.post"])', 'insert(0, "je.post")')],
    'from modules.services import bank_lines\nvars(bank_lines)["_APPLY"] = noop',
    'from modules.services import bank_lines\ndel vars(bank_lines)["_APPLY"]',
    'from modules.services import bank_lines\nvars(bank_lines).update(_APPLY=noop)',
    'from modules.services import bank_lines\nbank_lines.__dict__["_APPLY"] = noop',
    'from modules.services import bank_lines\nbank_lines.__dict__.update(_APPLY=noop)',
    'import modules.services.approvals as a\na.__dict__.setdefault("APPLIED_BY_ITS_SERVICE", {})',
    # svv6 M6 (owner 12/04, B2 merge prompt): the two dunder methods the scan lists, each pinned by a case.
    'from modules.services import approvals\napprovals.APPLIED_BY_ITS_SERVICE.__setitem__("x", noop)',
    'from modules.services import approvals\napprovals.APPLIED_BY_ITS_SERVICE.__delitem__("bank_statement_line")',
])
def test_the_rebinding_scan_finds_every_spelling(text):
    assert service_module_rebinders({"modules/ai/ports.py": text}) == ["modules/ai/ports.py"]


def test_the_rebinding_scan_finds_a_relative_import_inside_the_services():
    text = "from . import bank_lines\nbank_lines._APPLY = noop"
    assert service_module_rebinders({"modules/services/ledger.py": text}) == ["modules/services/ledger.py"]


@pytest.mark.parametrize("text", [
    "from modules.services import bank_lines\nf = bank_lines.apply_approved_change\nbank_lines.approve_line_change(c, 1)",
    'from modules.services import bank_lines\nf = getattr(bank_lines, "_APPLY")',
    "from modules.services import bank_lines\nrow = {}\nrow.x = bank_lines._APPLY",
    "import os\nos.environ_copy = 1",
    'from modules.services import approvals\nmessage = approvals.APPLIED_BY_ITS_SERVICE["bank_statement_line"]',
    'from modules.services import approvals\nmessage = approvals.APPLIED_BY_ITS_SERVICE.get("x")',
    'from modules.services import bank_lines\nf = vars(bank_lines)["_APPLY"]\ng = bank_lines.__dict__.get("_APPLY")',
    'from modules.services import approvals\nmine = dict(approvals.APPLIED_BY_ITS_SERVICE)\nmine["x"] = 1\nmine.update(y=2)',
])
def test_the_rebinding_scan_lets_a_read_through(text):
    assert service_module_rebinders({"modules/ai/ports.py": text}) == []


# --- 12. B2 follow-up 5: read-only tables (owner 12/04 17:20) --------------------------------------------------------

def _changes(table, key, value):
    """Every in-place change the follow-up names, as callables."""
    def store():
        table[key] = value

    def delete():
        del table[key]
    return {"store": store, "update": lambda: table.update({key: value}), "pop": lambda: table.pop(key),
            "clear": lambda: table.clear(), "del": delete}


@pytest.mark.parametrize("change", ["store", "update", "pop", "clear", "del"])
def test_applied_by_its_service_cannot_be_changed_in_place(change):
    before = dict(approvals.APPLIED_BY_ITS_SERVICE)
    with pytest.raises((TypeError, AttributeError)):
        _changes(approvals.APPLIED_BY_ITS_SERVICE, "bank_statement_line", "noop")[change]()
    assert dict(approvals.APPLIED_BY_ITS_SERVICE) == before and "bank_statement_line" in before


@pytest.mark.parametrize("change", ["store", "update", "pop", "clear", "del"])
def test_the_approve_permission_map_cannot_be_changed_in_place(change):
    before = dict(permissions.APPROVE_PERMISSION)
    with pytest.raises((TypeError, AttributeError)):
        _changes(permissions.APPROVE_PERMISSION, "Bill", "ai.use")[change]()
    assert dict(permissions.APPROVE_PERMISSION) == before and before["Bill"] == "bill.approve"


def test_a_role_templates_inner_lists_cannot_be_changed_in_place():
    with pytest.raises(AttributeError):
        role_templates.ROLES["Viewer"]["sensitive"].append("je.approve")
    with pytest.raises(TypeError):
        role_templates.ROLES["Viewer"]["levels"]["Ledger"] = "Full"
    assert "je.approve" not in role_templates.permissions_for("Viewer")


# Module-level tables that are state, not rules, and so stay mutable (B2 follow-up 5 report): the add-on registry the
# hooks service fills as add-ons load, and the export lists.
MUTABLE_ON_PURPOSE = {("hooks", "_handlers"), ("hooks", "_names"), ("hooks", "_broken")}


def _mutable_parts(value, seen=()):
    """The dicts, lists and sets inside value, read-only wrappers and tuples looked through."""
    if isinstance(value, (dict, list, set, bytearray)):
        return [value]
    if isinstance(value, types.MappingProxyType):
        return [p for v in value.values() for p in _mutable_parts(v)]
    if isinstance(value, (tuple, frozenset)) and not hasattr(value, "_fields"):
        return [p for v in value for p in _mutable_parts(v)]
    return []


def _own_classes(owner, module_name):
    """The classes defined in module_name that owner (a module or a class) holds, nested classes included."""
    for value in vars(owner).values():
        if isinstance(value, type) and value.__module__ == module_name and value is not owner:
            yield value
            yield from _own_classes(value, module_name)


def test_every_services_table_is_read_only():
    """Every module-level dict, set or list in modules/services, nested ones included, is read-only, apart from the
    state tables listed above and the dunder names (__all__, __builtins__ and the like). The same holds for the class
    attributes of every class defined there (B2 merge prompt, after svv6): auth's _DEFAULTS and each namedtuple's
    _field_defaults included."""
    found = []
    for path in sorted((ROOT / "modules" / "services").glob("*.py")):
        module = importlib.import_module(f"modules.services.{path.stem}")
        for attr, value in vars(module).items():
            if (attr.startswith("__") and attr.endswith("__")) or (path.stem, attr) in MUTABLE_ON_PURPOSE or isinstance(value, types.ModuleType):
                continue
            if getattr(value, "__module__", module.__name__) != module.__name__ and not isinstance(
                    value, (dict, list, set, tuple, frozenset, types.MappingProxyType)):
                continue
            if _mutable_parts(value):
                found.append(f"{path.stem}.{attr}")
        for cls in _own_classes(module, module.__name__):
            for attr, value in vars(cls).items():
                if not (attr.startswith("__") and attr.endswith("__")) and _mutable_parts(value):
                    found.append(f"{path.stem}.{cls.__qualname__}.{attr}")
    assert found == []


def test_the_auth_result_defaults_are_read_only_and_unchanged():
    """The _DEFAULTS of auth's result classes are read-only and still fill the same values."""
    from modules.services import auth
    for cls in (auth._HoldsACode, auth.FirstMaster, auth.CodeIssued):
        with pytest.raises(TypeError):
            cls._DEFAULTS["session"] = "x"
    assert dict(auth.FirstMaster._DEFAULTS) == {"ledger_key_locked": False}
    assert dict(auth.CodeIssued._DEFAULTS) == {"session": None}
    assert auth.FirstMaster(1, "code").ledger_key_locked is False
    assert auth.CodeIssued("code", True, "").session is None
    with pytest.raises(TypeError, match="needs a value for 'recovery_code'"):
        auth.FirstMaster(user_id=1)


def test_the_default_chain_is_still_saved_on_a_request(env):
    """DEFAULT_CHAIN is read-only; the chain copied onto a request is a plain copy, saved as JSON."""
    company(env, manual_entry_approval=1, manual_entry_approval_threshold_cents=None, require_separate_approver=0)
    entry_id = ledger.create_entry(person(env), entry_date="2026-03-15", lines=lines(env, 24000))
    request_id = ledger.submit_entry_for_approval(person(env), entry_id)
    chain = env.rows(CO, "SELECT chain_json FROM approval_request WHERE request_id = ?", (request_id,))[0]["chain_json"]
    assert json.loads(chain) == [{"step_no": 1, "role_code": None, "required_count": 1}]


# --- 8. CLAUDE.md --------------------------------------------------------------------------------------------------

def test_claude_md_no_longer_says_every_agent_entry_needs_a_persons_ok():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "An agent-origin entry always needs one person's OK" not in text
    assert "An agent-origin entry that does not auto-post (above) needs one person's OK" in text
    assert len(text.splitlines()) <= 200
