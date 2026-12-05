"""The early sample-company build: counts and amounts against the extracted data, invariants, repeatability,
sign-in off, and the month shift (Lane B)."""
import os
from collections import Counter
from datetime import date

import pytest

from modules.sample_company import builder, dates, survey
from modules.services import auth, companies, ledger_verify
from modules.services.errors import AuthenticationError
from tests.sample_company_world import (MASTER_PASSWORD, MASTER_USER, build_into, extracted, manual_entries,
                                        point_services_at)

MOCKUP_DAY = date(2026, 11, 12)
OTHER_DAY = date(2027, 3, 3)
LEAP_DAY = date(2028, 2, 29)


@pytest.fixture(scope="module")
def mockup(tmp_path_factory):
    built = build_into(tmp_path_factory.mktemp("sample_mockup_day"), MOCKUP_DAY)
    built.print_at_build = fingerprint(built)         # taken now: later tests read the books and the audit log grows
    return built


@pytest.fixture(scope="module")
def mockup_again(tmp_path_factory):
    built = build_into(tmp_path_factory.mktemp("sample_mockup_day_2"), MOCKUP_DAY)
    built.print_at_build = fingerprint(built)
    return built


@pytest.fixture(scope="module")
def leap(tmp_path_factory):
    return build_into(tmp_path_factory.mktemp("sample_leap_day"), LEAP_DAY)


@pytest.fixture(scope="module")
def other(tmp_path_factory):
    return build_into(tmp_path_factory.mktemp("sample_other_day"), OTHER_DAY)


def trial_balance(built, code):
    rows = built.rows(code, "SELECT a.code, SUM(l.debit_cents) - SUM(l.credit_cents) AS net FROM journal_line l "
                            "JOIN journal_entry e ON e.entry_id = l.entry_id JOIN account a ON a.account_id = l.account_id "
                            "WHERE e.is_posted = 1 GROUP BY a.code")
    return {r["code"]: r["net"] for r in rows}


def extracted_balance(entries, opening=True):
    """What the books must hold: the mockup's opening balances plus every buildable entry."""
    balance = {o["account"]: o["cents"] for o in extracted("opening_balances")} if opening else {}
    for e in entries:
        for ln in e["lines"]:
            balance[ln[0]] = balance.get(ln[0], 0) + ln[1] - ln[2]
    return {k: v for k, v in balance.items() if v}


# --- counts and amounts match the extracted data ------------------------------------------------------------------

def test_three_companies_one_group(mockup):
    mock = extracted("companies")
    assert [c["code"] for c in mock] == ["WSB", "WSBAZ", "WEQ"]
    registry = mockup.master_rows("SELECT company_code, legal_name, parent_company_id FROM company_registry ORDER BY company_id")
    assert [r["legal_name"] for r in registry] == [c["name"] for c in mock]
    assert [r["company_code"] for r in registry] == ["WSB", "WSBAZ", "WEQ"]        
    assert registry[0]["parent_company_id"] is None and {r["parent_company_id"] for r in registry[1:]} == {1}


def test_chart_of_accounts_matches_the_extracted_chart(mockup):
    mock = extracted("accounts")
    for code in ("WSB", "WSBAZ", "WEQ"):
        rows = {r["code"]: r for r in mockup.rows(code, "SELECT code, name FROM account")}
        assert len(rows) == len(mock) + 1                                            # plus Opening balance equity
        for a in mock:
            assert rows[a["no"]]["name"] == a["name"]
    assert mockup.result.counts["WSB"]["accounts"] == 39


def test_customers_match_the_extracted_customers(mockup):
    mock = {c["code"]: c for c in extracted("customers")}
    rows = {r["customer_code"]: r for r in mockup.rows(
        "WSB", "SELECT customer_code, name, email, phone, address FROM contact WHERE is_customer = 1 AND name NOT IN (?, ?)",
        tuple(builder.PLACEHOLDER_NAMES.values()))}
    assert set(rows) == set(mock) and len(rows) == mockup.result.counts["WSB"]["customers"] == 10
    for code, c in mock.items():
        assert (rows[code]["name"], rows[code]["email"], rows[code]["phone"], rows[code]["address"]) == \
               (c["name"], c["email"], c["phone"], c["bill"])


def test_vendors_match_the_extracted_vendors_apart_from_one_gap_in_the_mockup_numbers(mockup):
    mock = extracted("vendors")
    rows = mockup.rows("WSB", "SELECT vendor_code, name FROM contact WHERE is_vendor = 1 AND name NOT IN (?, ?) ORDER BY contact_id",
                      tuple(builder.PLACEHOLDER_NAMES.values()))
    assert len(rows) == len(mock) == mockup.result.counts["WSB"]["vendors"] == 14
    assert [r["name"] for r in rows] == [v["Vendor"].split(" | ")[0] for v in sorted(mock, key=lambda v: int(v["code"][3:]))]
    # The mockup numbers its vendors 1 to 12 and gives 14 twice (Cascade Ready-Mix VCA0014, then Shell VSH0014). The
    # service assigns the number and takes none, so Cascade is 13 and Shell keeps 14: the id map names Cascade, and every
    # other vendor and customer keeps the mockup's own code (owner 20:45; patch 14 renumbers Cascade in the mockups).
    id_map = extracted("_id_map")
    assert id_map == {"VCA0014": "VCA0013"} == mockup.result.id_map
    expected = [id_map.get(v["code"], v["code"]) for v in sorted(mock, key=lambda v: int(v["code"][3:]))]
    assert [r["vendor_code"] for r in rows] == expected


def test_built_entries_match_the_extracted_entries_line_for_line(mockup):
    mock = manual_entries()
    assert len(mock) == 9 == mockup.result.counts["WSB"]["journal_entries"]
    rows = mockup.rows("WSB", "SELECT entry_id, reference, description, source, entry_date, is_posted FROM journal_entry "
                              "WHERE reference <> 'OPENING' ORDER BY entry_number")
    assert [r["reference"] for r in rows] == [e["no"] for e in sorted(mock, key=lambda e: (dates.parse_time(e["posted_at"]), e["no"]))]
    for e in mock:
        row = next(r for r in rows if r["reference"] == e["no"])
        assert row["is_posted"] == 1 and row["description"] == e["memo"]
        assert row["entry_date"] == dates.parse_date(e["date"]).isoformat()          # as_of 2026-11-12: the mockup's own date
        lines = mockup.rows("WSB", "SELECT a.code, l.debit_cents, l.credit_cents, l.memo, l.external_ref FROM journal_line l "
                                   "JOIN account a ON a.account_id = l.account_id WHERE l.entry_id = ? ORDER BY l.line_id",
                            (row["entry_id"],))
        assert [(x["code"], x["debit_cents"], x["credit_cents"], x["memo"] or "", x["external_ref"] or "") for x in lines] == \
               [(ln[0], ln[1], ln[2], ln[4], ln[3]) for ln in e["lines"]]


def test_trial_balance_of_what_was_built_ties_to_the_extracted_figures(mockup):
    built = trial_balance(mockup, "WSB")
    assert {k: v for k, v in built.items() if v} == extracted_balance(manual_entries())
    assert sum(built.values()) == 0
    # The WIP entry (JE-000407) alone: the mockups' own lines, whatever the text figures say.
    wip = next(e for e in manual_entries() if e["no"] == "JE-000407")
    opening_1200 = next(o["cents"] for o in extracted("opening_balances") if o["account"] == "1200")
    assert sum(ln[1] - ln[2] for ln in wip["lines"] if ln[0] == "1200") + opening_1200 == built["1200"]


def test_period_closed_as_in_the_mockup(mockup):
    closed = mockup.rows("WSB", "SELECT name, start_date, end_date FROM fiscal_period WHERE is_closed = 1")
    assert [(r["start_date"], r["end_date"]) for r in closed] == [("2026-09-01", "2026-09-30")]
    assert mockup.result.counts["WSB"]["periods_closed"] == 1


def test_people_are_the_extracted_people(mockup):
    people = extracted("people")
    names = {(f"{r['first_name']} {r['last_name']}") for r in mockup.master_rows("SELECT first_name, last_name FROM app_user WHERE is_master = 0")}
    wanted = {p["name"] for p in people}
    assert names == wanted
    dana = mockup.master_rows("SELECT is_master FROM app_user WHERE username = 'dreyes'")[0]
    assert dana["is_master"] == 0                                                    # the mockups' Master, a sample Admin
    roles = {r["username"]: r["role_code"] for r in mockup.master_rows(
        "SELECT u.username, a.role_code FROM user_company_access a JOIN app_user u ON u.user_id = a.user_id "
        "WHERE a.company_id = 1")}
    assert roles["csingh"] == "Admin" and roles["dreyes"] == "Admin"
    assert sample_roles(mockup, "dortiz")["WSB"] == ["Admin", "Controller"]          # Dana Ortiz and Dana Reyes: two people


def test_approvals_and_the_audit_log_apply(mockup):
    audited = mockup.rows("WSB", "SELECT COUNT(*) AS n FROM audit_log")[0]["n"]
    assert audited > 0
    posted_by = {r["posted_by"] for r in mockup.rows("WSB", "SELECT posted_by FROM journal_entry WHERE is_posted = 1")}
    dreyes = mockup.master_rows("SELECT user_id FROM app_user WHERE username = 'dreyes'")[0]["user_id"]
    assert posted_by == {dreyes}


# --- invariants on all three companies ----------------------------------------------------------------------------

@pytest.mark.parametrize("code", ["WSB", "WSBAZ", "WEQ"])
def test_accounting_invariants_hold(mockup, code):
    # INV-GL1: every posted entry balances, and every posted entry has lines.
    unbalanced = mockup.rows(code, "SELECT e.entry_id FROM journal_entry e JOIN journal_line l ON l.entry_id = e.entry_id "
                                   "WHERE e.is_posted = 1 GROUP BY e.entry_id HAVING SUM(l.debit_cents) <> SUM(l.credit_cents)")
    assert unbalanced == []
    # INV-GL2: assets = liabilities + equity (earnings included) is the trial balance summing to zero.
    assert sum(trial_balance(mockup, code).values()) == 0
    # Integer cents: no line holds a fraction.
    assert mockup.rows(code, "SELECT COUNT(*) AS n FROM journal_line WHERE typeof(debit_cents) <> 'integer' "
                             "OR typeof(credit_cents) <> 'integer'")[0]["n"] == 0
    # The chain seals every posted entry and verifies.
    with point_services_at(mockup.folder):
        context = companies.open_company(mockup.master_session, mockup.result.companies[code]["company_id"])
        assert ledger_verify.verify_ledger(context, mode="full")["status"] == "OK"
    # Nothing is posted into a closed period (the opening entry went in before September closed). Judged by audit row
    # order, not by time: a post and a close can share the same second (re-verifier, 12/04 02:46).
    assert posts_into_closed_periods(mockup, code) == []


def posts_into_closed_periods(built, code):
    """The posted entries whose period was closed when they were posted: for each entry's Post audit row, the period's
    state is the last is_closed change logged before it (a close, or a reopen)."""
    changes = built.rows(code, "SELECT log_id, record_id, json_extract(new_value, '$.is_closed') AS closed FROM audit_log "
                               "WHERE table_name = 'fiscal_period' AND action = 'Update' "
                               "AND json_extract(old_value, '$.is_closed') IS NOT json_extract(new_value, '$.is_closed') "
                               "ORDER BY log_id")
    posts = built.rows(code, "SELECT e.entry_id, e.period_id, (SELECT MIN(a.log_id) FROM audit_log a WHERE "
                             "a.table_name = 'journal_entry' AND a.action = 'Post' AND a.record_id = e.entry_id) AS post_log "
                             "FROM journal_entry e WHERE e.is_posted = 1")
    assert all(p["post_log"] is not None for p in posts), "a posted entry has no Post audit row"
    closed_now = {r["period_id"] for r in built.rows(code, "SELECT period_id FROM fiscal_period WHERE is_closed = 1")}
    assert closed_now <= {c["record_id"] for c in changes if c["closed"] == 1}, "a closed period has no close audit row"
    late = []
    for p in posts:
        state = [c["closed"] for c in changes if c["record_id"] == p["period_id"] and c["log_id"] < p["post_log"]]
        if state and state[-1] == 1:
            late.append(p["entry_id"])
    return late


def test_the_subsidiaries_copy_the_parents_chart_and_roles(mockup):
    parent = {r["code"] for r in mockup.rows("WSB", "SELECT code FROM account")}
    for code in ("WSBAZ", "WEQ"):
        assert {r["code"] for r in mockup.rows(code, "SELECT code FROM account")} == parent


# --- repeatable ---------------------------------------------------------------------------------------------------

def fingerprint(built):
    """Everything a person sees, in the order it was written, nothing sorted here. Left out: the seal (chain_hash), which
    differs from one file to the next, and the real clock times (posted_at, logged_at, created_at), which are never
    backdated (owner 12/04 00:22)."""
    out = {}
    for code in ("WSB", "WSBAZ", "WEQ"):
        out[code] = dict(
            accounts=built.rows(code, "SELECT code, name, control_type, normal_balance FROM account ORDER BY code"),
            contacts=built.rows(code, "SELECT customer_code, vendor_code, name, email, phone, address FROM contact ORDER BY contact_id"),
            entries=built.rows(code, "SELECT entry_number, entry_date, reference, description, source, created_by, posted_by "
                                     "FROM journal_entry ORDER BY entry_id"),
            audit=built.rows(code, "SELECT user_id, table_name, record_id, action FROM audit_log ORDER BY log_id"),
            lines=built.rows(code, "SELECT entry_id, account_id, debit_cents, credit_cents, memo, external_ref FROM journal_line "
                                   "ORDER BY line_id"),
            periods=built.rows(code, "SELECT name, start_date, end_date, is_closed FROM fiscal_period ORDER BY period_id"))
    out["users"] = built.master_rows("SELECT username, first_name, last_name, email FROM app_user ORDER BY user_id")
    out["access"] = built.master_rows("SELECT user_id, company_id, role_code FROM user_company_access ORDER BY rowid")   # the order the grants were written
    out["counts"] = built.result.counts
    return out


def test_two_builds_with_the_same_as_of_are_identical(mockup, mockup_again):
    assert mockup.print_at_build == mockup_again.print_at_build


# --- sign-in is off ------------------------------------------------------------------------------------------------

def test_no_sample_user_can_sign_in(mockup):
    usernames = [r["username"] for r in mockup.master_rows("SELECT username FROM app_user WHERE is_master = 0")]
    # One user per distinct user name: a persona and a ledger actor with the same name are one person (owner 20:20, 20:45).
    assert len(usernames) == len({builder._username_for(p) for p in extracted("people")}) == 17
    # Four wrong tries per person: a fifth would lock the account (throttle), which is a different refusal.
    for username in usernames:
        for guess in ("", username, "password", MASTER_PASSWORD):
            with point_services_at(mockup.folder):
                with pytest.raises(AuthenticationError):
                    auth.login(mockup.master_path, username, guess)
    # The Master still can.
    with point_services_at(mockup.folder):
        assert auth.login(mockup.master_path, MASTER_USER, MASTER_PASSWORD).is_master


def test_only_the_real_master_is_a_master(mockup):
    masters = mockup.master_rows("SELECT username FROM app_user WHERE is_master = 1")
    assert [m["username"] for m in masters] == [MASTER_USER]


# --- the month shift and a second date ----------------------------------------------------------------------------

def test_month_shift_rules():
    assert dates.shift_date(date(2026, 11, 12), MOCKUP_DAY) == date(2026, 11, 12)
    assert dates.shift_date(date(2026, 10, 31), date(2027, 3, 3)) == date(2027, 2, 28)       # the 10/31 close: last day of Feb
    assert dates.shift_date(date(2026, 10, 31), date(2028, 2, 29)) == date(2028, 1, 31)
    assert dates.shift_date(date(2026, 11, 12), date(2027, 3, 3)) == date(2027, 3, 3)        # held at as_of, never after it
    assert dates.shift_date(date(2026, 9, 30), date(2027, 3, 3)) == date(2027, 1, 31)        # a month-end stays a month-end
    assert dates.month_shift(date(2027, 3, 3)) == 4


def test_a_second_build_date_shifts_every_date_and_closes_on_a_real_month_end(other):
    as_of = other.as_of
    entries = other.rows("WSB", "SELECT entry_date, reference FROM journal_entry WHERE is_posted = 1 AND reference <> 'OPENING'")
    assert len(entries) == 9
    for row in entries:
        assert row["entry_date"] <= as_of.isoformat()                                # business dates only; audit times are real
    jan = {r["reference"]: r["entry_date"] for r in entries}
    assert jan["JE-000407"] == "2027-02-28"                                                   # 10/31 -> the last day of February
    assert jan["JE-000398"] == "2027-02-16"
    closed = other.rows("WSB", "SELECT end_date FROM fiscal_period WHERE is_closed = 1")
    assert [r["end_date"] for r in closed] == ["2027-01-31"]                                  # September 30 -> January 31
    assert other.rows("WSB", "SELECT entry_date FROM journal_entry WHERE reference = 'OPENING'")[0]["entry_date"] == "2027-01-31"
    # invariants on the second date too
    for code in ("WSB", "WSBAZ", "WEQ"):
        assert sum(trial_balance(other, code).values()) == 0
    assert trial_balance(other, "WSB") == trial_balance(other, "WSB") and \
        {k: v for k, v in trial_balance(other, "WSB").items() if v} == extracted_balance(manual_entries())


def test_the_leap_day_build_closes_on_a_real_month_end_and_posts_nothing_after_as_of(leap):
    closed = leap.rows("WSB", "SELECT end_date FROM fiscal_period WHERE is_closed = 1")
    assert [r["end_date"] for r in closed] == ["2027-12-31"]
    dates_used = leap.rows("WSB", "SELECT entry_date FROM journal_entry")
    assert len(dates_used) == 10 and all(r["entry_date"] <= "2028-02-29" for r in dates_used)       # 9 entries and the opening one
    assert sum(trial_balance(leap, "WSB").values()) == 0


def test_the_leap_day_build_dates_close_on_real_month_ends():
    assert dates.shift_date(date(2026, 9, 30), LEAP_DAY) == date(2027, 12, 31)
    assert dates.shift_date(date(2026, 10, 31), LEAP_DAY) == date(2028, 1, 31)
    assert dates.shift_date(date(2026, 11, 30), LEAP_DAY) == date(2028, 2, 29)
    assert dates.shift_date(date(2026, 11, 12), LEAP_DAY) == date(2028, 2, 12)


# --- the survey ---------------------------------------------------------------------------------------------------

def test_every_extracted_record_type_has_a_survey_row():
    types = {c["record_type"] for c in extracted("_coverage") if c["extracted"]}
    assert types == set(survey.SURVEY)
    for kind, (status, built, waits) in survey.SURVEY.items():
        assert status in (survey.YES, survey.PARTLY, survey.NO)
        assert (status == survey.NO) == (not built), kind
        assert (status != survey.YES) == bool(waits) or kind == "ledger_people", kind


def test_each_sample_user_password_comes_from_secrets(monkeypatch):
    """Until the 2.9 sign-in-off flag exists, a sample user's password is random from `secrets`, never from `random`."""
    monkeypatch.setattr(builder.secrets, "token_urlsafe", lambda n: "from-secrets-" + str(n))
    assert builder._unknown_password() == "from-secrets-32"
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(builder))
    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                and "random" in ast.unparse(n).split()]


def _history_actors(built):
    """Every user who made WSB history: created, posted or approved an entry, made a contact or closed a period. (The
    Master's own rows are the company setup: roles, the chart, the periods and the settings.)"""
    who = set()
    for r in built.rows("WSB", "SELECT created_by, posted_by, approved_by FROM journal_entry"):
        who |= {r["created_by"], r["posted_by"], r["approved_by"]}
    who |= {r["user_id"] for r in built.rows("WSB", "SELECT DISTINCT user_id FROM audit_log WHERE table_name IN "
                                                    "('journal_entry', 'contact') OR (table_name = 'fiscal_period' AND "
                                                    "action = 'Update')")}
    return who - {None}


def test_dana_reyes_is_one_person_and_the_mockups_master_is_not_the_master(mockup):
    """The mockups' Master persona (co-data 'one'), the ledger's Dana Reyes and its "Dana Reyes (Master)" label are one
    person, a sample Admin. The Master is whoever installs the sample, and posted none of the history (owner 20:20)."""
    danas = mockup.master_rows("SELECT user_id, is_master FROM app_user WHERE first_name = 'Dana' AND last_name = 'Reyes'")
    assert len(danas) == 1
    master = mockup.master_rows("SELECT user_id FROM app_user WHERE username = ?", (MASTER_USER,))[0]["user_id"]
    assert danas[0]["is_master"] == 0 and danas[0]["user_id"] != master
    assert master not in _history_actors(mockup)


MERGED_PEOPLE = {"Dana Reyes": "Admin", "Sam Ortiz": "AR Clerk", "Elena Brooks": "Sales", "Lena Park": "AP Clerk",
                 "Marcus Bell": "Sales", "Priya Shah": "Project Manager", "Tomas Okafor": "Project Manager"}


def test_each_merged_person_is_one_user_with_their_sign_in_role_and_their_ledger_postings(mockup):
    """A co-data sign-in persona and a ledger actor with the same name are one user (owner 20:20): one app_user row, the
    persona's role in each company it is granted, and every built posting the ledger gives that actor."""
    people = extracted("people")
    entries = {e["no"]: e for e in extracted("journal_entries")}
    by_entry = {r["entry_id"]: r for r in mockup.rows("WSB", "SELECT entry_id, created_by, posted_by FROM journal_entry")}
    contact_inserts = Counter(r["user_id"] for r in mockup.rows(
        "WSB", "SELECT user_id FROM audit_log WHERE table_name = 'contact' AND action = 'Insert'"))
    for name, role in MERGED_PEOPLE.items():
        persona = next(p for p in people if p["name"] == name and p["source"] == "ui/co-data.js")
        actor = next(p for p in people if p["name"] == name and p["source"] != "ui/co-data.js")
        rows = mockup.master_rows("SELECT user_id FROM app_user WHERE first_name = ? AND last_name = ?", tuple(name.split(" ")))
        assert len(rows) == 1, name
        user = rows[0]["user_id"]
        assert mockup.result.users["p:" + persona["key"]] == mockup.result.users["h:" + actor["key"]] == user, name
        granted = {r["company_id"]: r["role_code"] for r in mockup.master_rows(
            "SELECT company_id, role_code FROM user_company_access WHERE user_id = ?", (user,))}
        companies_named = persona["grants"] or {c: None for c in ("WSB", "WSBAZ", "WEQ")}   # the Master persona: all three
        assert granted == {mockup.result.companies[c]["company_id"]: role for c in companies_named}, name
        theirs = [no for no in mockup.result.built_entries if entries[no]["posted"] == actor["key"]]
        assert all(by_entry[mockup.result.built_entries[no]]["posted_by"] == user for no in theirs), name
        if actor["key"] == "dana":
            assert len(theirs) == 9 and by_entry[mockup.result.opening_entry_id]["posted_by"] == user
            assert mockup.result.users["h:mark"] == user                    # the ledger's "Dana Reyes (Master)" label
    customer_maker, vendor_maker = mockup.result.users["h:sam"], mockup.result.users["h:lena"]
    assert contact_inserts[customer_maker] == mockup.result.counts["WSB"]["customers"]
    assert contact_inserts[vendor_maker] == mockup.result.counts["WSB"]["vendors"]


# --- Persona roles: every co-data persona has its demo-bar roles (owner 12/04 20:45 and 21:22) -----------------------

def sample_roles(built, username):
    """A user's roles in each company, as authz reads them (MR2): the role rows when there are any, else the Grant
    row's role_code. Company code -> sorted role codes; only companies with a Grant row."""
    out = {}
    for company_code, company in built.result.companies.items():
        grant = built.master_rows("SELECT a.role_code FROM user_company_access a JOIN app_user u ON u.user_id = a.user_id "
                                  "WHERE u.username = ? AND a.company_id = ? AND a.access_mode = 'Grant'",
                                  (username, company["company_id"]))
        if not grant:
            continue
        rows = built.master_rows("SELECT r.role_code FROM user_company_role r JOIN app_user u ON u.user_id = r.user_id "
                                 "WHERE u.username = ? AND r.company_id = ?", (username, company["company_id"]))
        out[company_code] = sorted(r["role_code"] for r in rows) or [grant[0]["role_code"]]
    return out


ALL = ("WSB", "WSBAZ", "WEQ")
# Demo bar -> starter roles: Master -> Admin; "Operations" -> General Manager; "· View only" -> Viewer; "· Standard" and
# "· Manager" -> the plain role; "+" and "," join roles. Written out here, not computed with the builder's map.
PERSONA_ROLES = {
    "dreyes": {c: ["Admin"] for c in ALL},                                    # "Dana Reyes, Master"
    "bokoye": {"WSB": ["Admin"], "WSBAZ": ["Admin"], "WEQ": ["Accountant"]},  # WEQ "Accountant · Standard"
    "csingh": {c: ["Admin"] for c in ALL},
    "dortiz": {c: ["Admin", "Controller"] for c in ALL},                      # "Admin + Controller"
    "ebrooks": {c: ["Sales"] for c in ALL},                                   # "Sales manager"
    "gmarsh": {c: ["General Manager", "Sales", "Viewer"] for c in ALL},       # Operations · Manager + Sales rep · Manager + Accountant · View only
    "lpark": {c: ["AP Clerk"] for c in ALL},
    "mbell": {c: ["Sales"] for c in ALL},
    "nhaddad": {},                                                            # no company access
    "nwebb": {c: ["Controller"] for c in ALL},
    "pshah": {c: ["Project Manager"] for c in ALL},
    "sortiz": {c: ["AR Clerk"] for c in ALL},
    "tokafor": {c: ["Project Manager"] for c in ALL},
    "vnunez": {c: ["Accountant", "Sales", "Viewer"] for c in ALL},            # Accountant, Sales rep, Operations · View only
}


def test_every_persona_has_its_demo_bar_roles(mockup):
    personas = {p["username"] for p in extracted("people") if p["source"] == "ui/co-data.js"}
    assert set(PERSONA_ROLES) == personas
    built = {username: sample_roles(mockup, username) for username in PERSONA_ROLES}
    assert built == PERSONA_ROLES


@pytest.mark.parametrize("text, roles", [
    ("Accountant · View only", ["Viewer"]), ("Accountant · Standard", ["Accountant"]),
    ("Operations · Manager", ["General Manager"]), ("Master", ["Admin"]),
    ("Sales rep · Manager + Sales manager", ["Sales"]),
])
def test_a_demo_bar_role_gives_its_starter_roles(text, roles):
    assert builder.roles_for_demo_bar(text) == roles


@pytest.mark.parametrize("text, named", [("Estimator", "'Estimator'"), ("Accountant + Estimator · Manager", "'Estimator'"),
                                         ("Accountant · Full", "'Full'")])
def test_a_demo_bar_role_with_no_starter_role_stops_the_build(text, named):
    with pytest.raises(builder.BuildError, match=named):
        builder.roles_for_demo_bar(text)


# --- the opening balances (owner 12/04 00:22) ------------------------------------------------------------------------

def opening_lines(built):
    return built.rows("WSB", "SELECT a.code, l.debit_cents, l.credit_cents FROM journal_line l JOIN journal_entry e "
                             "ON e.entry_id = l.entry_id JOIN account a ON a.account_id = l.account_id "
                             "WHERE e.reference = 'OPENING' ORDER BY l.line_id")


def test_one_opening_entry_in_wsb_only_as_dana_reyes_dated_the_day_before_the_first_entry_month(mockup):
    entries = mockup.rows("WSB", "SELECT entry_id, entry_number, entry_date, description, source, is_posted, created_by, "
                                 "posted_by FROM journal_entry WHERE reference = 'OPENING'")
    assert len(entries) == 1
    entry = entries[0]
    dana = mockup.result.users["h:dana"]
    assert (entry["entry_date"], entry["description"], entry["is_posted"]) == ("2026-09-30", "Opening balances", 1)
    assert entry["created_by"] == dana and entry["posted_by"] == dana != mockup.master_rows(
        "SELECT user_id FROM app_user WHERE username = ?", (MASTER_USER,))[0]["user_id"]
    assert entry["entry_number"] == 1                                       # posted before any other entry
    wanted = [(o["account"], max(o["cents"], 0), max(-o["cents"], 0)) for o in extracted("opening_balances") if o["cents"]]
    assert [(r["code"], r["debit_cents"], r["credit_cents"]) for r in opening_lines(mockup)] == wanted
    assert sum(r[1] for r in wanted) == sum(r[2] for r in wanted)
    assert mockup.result.counts["WSB"]["opening_entries"] == 1
    for other_company in ("WSBAZ", "WEQ"):
        assert mockup.rows(other_company, "SELECT COUNT(*) AS n FROM journal_entry")[0]["n"] == 0
    assert mockup.rows("WSB", "SELECT is_closed FROM fiscal_period WHERE start_date = '2026-09-01'")[0]["is_closed"] == 1


def test_the_opening_entry_date_shifts_with_as_of(other, leap):
    assert other.rows("WSB", "SELECT entry_date FROM journal_entry WHERE reference = 'OPENING'")[0]["entry_date"] == "2027-01-31"
    assert leap.rows("WSB", "SELECT entry_date FROM journal_entry WHERE reference = 'OPENING'")[0]["entry_date"] == "2027-12-31"


def test_audit_and_creation_times_are_the_real_clock_never_backdated(mockup):
    from datetime import datetime, timezone
    stamps = [r["posted_at"] for r in mockup.rows("WSB", "SELECT posted_at FROM journal_entry")]
    now = datetime.now(timezone.utc)
    for stamp in stamps:
        assert abs((datetime.fromisoformat(stamp) - now).total_seconds()) < 6 * 3600, stamp


def test_the_opening_entrys_ar_and_ap_lines_name_the_two_placeholder_contacts(mockup):
    rows = mockup.rows("WSB", "SELECT a.code, c.name FROM journal_line l JOIN journal_entry e ON e.entry_id = l.entry_id "
                              "JOIN account a ON a.account_id = l.account_id LEFT JOIN contact c ON c.contact_id = l.contact_id "
                              "WHERE e.reference = 'OPENING' AND c.contact_id IS NOT NULL ORDER BY a.code")
    assert [(r["code"], r["name"]) for r in rows] == [("1110", builder.PLACEHOLDER_NAMES["AR"]),
                                                       ("2010", builder.PLACEHOLDER_NAMES["AP"])]
    assert sorted(mockup.result.placeholder_contacts) == sorted(builder.PLACEHOLDER_NAMES.values())
