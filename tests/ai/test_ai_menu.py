"""Build prompt 19, Part A: the chat menu registry and its stand-in services. Every item runs through the real
`authorize` with origin Agent, as the signed-in person; the services behind it are the stand-ins in menu_ports.py,
except period_status and find_customer, which wrap the real period and contact services."""
import json
from dataclasses import replace

import pytest

from modules.ai import menu as MENU
from modules.ai import menu_ports as MP
from modules.ai.ports import AiPorts, InMemoryPrices, InMemorySettings, InMemoryUsage
from modules.services import periods, permissions
from tests.ai.test_ai_gate import NOW, ON
from tests.ai.test_ai_key import FakeKeyStore
from tests.authz_world import world  # noqa: F401  (fixture)

BOOKS = ("ai.use", "playbook.view", "ap.view", "ar.view", "po.view", "ledger.view", "period.view", "project.view", "report.financial",
         "report.job_cost")
ARGS = {   # one good call per item
    "explain_screen": {"screen": "Bills"},
    "pick_report": {"report": "Profit and loss", "from": "2026-01-01", "to": "2026-03-31", "compare": "prior_year"},
    "run_report": {"report": "Profit and loss", "from": "2026-01-01", "to": "2026-11-30"},
    "find_vendor": {"text": "a"},
    "find_customer": {"text": "Harbor"},
    "find_job": {"text": "St"},
    "job_cost_summary": {"job": "J-1001"},
    "list_open_bills": {"vendor": "Acme Lumber"},
    "list_open_invoices": {"overdue_only": True},
    "list_purchase_orders": {"open_only": True},
    "get_document": {"number": "VCH-1048"},
    "list_uncleared_payments": {},
    "list_unmatched_bank_lines": {"account": "Operating"},
    "period_status": {},
    "read_playbook_page": {"title": "fuel"},
}
assert set(ARGS) == set(MENU.MENU)


class Books:
    """The made-up company: a person with the books' read codes, two jobs, the stand-ins and the AI settings."""

    def __init__(self, world, permissions_held=BOOKS, scope="All", **demo):
        self.world = world
        self.user = world.user("ana")
        world.role("PARENT", "BOOKS", list(permissions_held), scope=scope)
        world.grant(self.user, "PARENT", "BOOKS")
        self.jobs = (world.project("PARENT"), world.project("PARENT"))
        self.context = replace(world.ctx(self.user, "PARENT", origin="Agent"), now=NOW, today="2026-12-01")
        company = world.company_id("PARENT")
        self.ai = AiPorts(settings=InMemorySettings({company: replace(ON, read_company_records=True)}),
                          usage=InMemoryUsage(), prices=InMemoryPrices(), key=FakeKeyStore("k-1"))
        self.menu = MP.demo_ports(self.jobs, **demo)

    def run(self, name, args=None, context=None):
        return MENU.run_item(context or self.context, self.ai, self.menu, name, ARGS.get(name, {}) if args is None
                             else args)

    def switch(self, on):
        company = self.context.company_id
        self.ai.settings.by_company[company] = replace(self.ai.settings.get(company), read_company_records=on)


@pytest.fixture
def books(world):
    return Books(world)


def rows(result):
    assert result["ok"], result
    return result["result"]["rows"]


# --- The registry --------------------------------------------------------------------------------------------------

def test_the_menu_is_the_contracts_fifteen_items():
    assert {n for n, i in MENU.MENU.items() if i.section == "5.2"} == {"explain_screen", "pick_report"}
    assert len([i for i in MENU.MENU.values() if i.section == "5.3"]) == 13


@pytest.mark.parametrize("name", sorted(MENU.MENU))
def test_every_item_declares_what_the_contract_asks(name):
    item = MENU.MENU[name]
    assert item.outputs and item.tables and item.port and isinstance(item.leaves_computer, bool)
    assert all(i.kind in (MENU.TEXT, MENU.DATE, MENU.YES_NO, MENU.ENUM, MENU.NUMBER_TEXT) for i in item.inputs)
    codes = {item.permission} | ({"ar.view", "po.view"} if name == "get_document" else set()) \
        | (set(MENU.REPORT_PERMISSIONS.values()) if name == "run_report" else set())
    assert codes <= permissions.AGENT_ALLOWED                 # no code is added to the assistant's list
    assert not any(MENU.is_removed(o) for o in item.outputs + item.line_outputs)
    assert set(item.money) <= set(item.outputs) | set(item.line_outputs)
    assert item.needs_records == (item.section == "5.3")


def test_the_menus_scoped_codes_are_the_registrys():
    used = {i.permission for i in MENU.MENU.values()} | set(MENU.REPORT_PERMISSIONS.values())
    assert used & permissions.PROJECT_SCOPED == MENU.PROJECT_SCOPED_CODES


# --- Per item: allowed fields only, envelope -----------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(MENU.MENU))
def test_each_item_returns_only_its_allowed_fields(books, name):
    result = books.run(name)
    item = MENU.MENU[name]
    found = rows(result)
    assert found, name
    for row in found:
        assert set(row) <= set(item.outputs), (name, row)
        assert not any(k.startswith("_") or k.endswith("_id") for k in row)
        for line in row.get("lines", []):
            assert set(line) <= set(item.line_outputs)


def test_money_is_a_decimal_string_and_dates_are_iso(books):
    (bill,) = rows(books.run("list_open_bills", {"vendor": "Acme Lumber", "due_before": "2026-12-31"}))
    assert (bill["amount"], bill["open_amount"], bill["due_date"]) == ("4605.00", "4605.00", "2026-12-20")
    (line,) = [r for r in rows(books.run("list_unmatched_bank_lines")) if "SHELL" in r["description"]]
    assert line["amount"] == "-38.12"
    assert MENU.money_text(-123450) == "-1234.50" and MENU.money_text(5) == "0.05"


def test_records_are_named_by_display_numbers_never_ids(books):
    (doc,) = rows(books.run("get_document"))
    assert doc["number"] == "VCH-1048" and "bill_id" not in str(doc)
    (bill,) = rows(books.run("list_open_bills", {"vendor": "Acme Lumber"}))
    assert bill["voucher_number"] == "VCH-1048" and "48" not in [str(v) for v in bill.values()]


# --- Permission refused, AGENT_ALLOWED, job scope -------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(n for n, i in MENU.MENU.items() if i.permission != "ai.use"))
def test_a_role_without_the_code_is_refused_with_its_sentence(world, name):
    books = Books(world, permissions_held=("ai.use",))
    result = books.run(name)
    assert not result["ok"] and result["error"]["kind"] == "permission"
    assert result["error"]["message"].startswith(("Your role does not allow you", "You can "))
    assert any(e["event_type"] == "Denied" for e in world.events("PARENT"))


def test_the_assistants_list_applies_whatever_the_role_holds(books, monkeypatch):
    monkeypatch.setattr(permissions, "AGENT_ALLOWED", permissions.AGENT_ALLOWED - {"ap.view"})
    result = books.run("find_vendor")
    assert result["error"]["message"] == "The AI assistant cannot view payables; a person must do this."


def test_a_human_context_is_a_programming_error(books):
    with pytest.raises(ValueError):
        books.run("find_vendor", context=replace(books.context, origin="Human"))


def test_job_scope_keeps_only_the_persons_jobs(world):
    books = Books(world, scope="Assigned")
    world.assign("PARENT", books.user, books.jobs[0])
    assert [r["job_number"] for r in rows(books.run("find_job"))] == ["J-1001"]
    assert [r["job"] for r in rows(books.run("run_report", {"report": "Job cost by job"}))] == ["J-1001"]
    assert rows(books.run("job_cost_summary", {"job": "J-1001"}))[0]["cost_code"] == "06-100 Framing"
    refused = books.run("job_cost_summary", {"job": "J-1002"})
    assert refused["error"]["message"].startswith("You can run job cost reports only for projects assigned to you")


def test_job_scope_with_no_job_of_theirs_is_refused(world):
    books = Books(world, scope="Assigned")
    result = books.run("find_job")
    assert not result["ok"] and result["error"]["message"].startswith("You can view projects only for")


def test_an_unknown_job_is_not_found(books):
    assert books.run("job_cost_summary", {"job": "J-9999"})["error"]["message"] == MENU.NO_SUCH_JOB


# --- Job scope on the bills, invoices and PO lists (build prompt 20, owner) -----------------------------------------

def assigned(world):
    """A person limited to assigned jobs, assigned J-1001 only."""
    books = Books(world, scope="Assigned")
    world.assign("PARENT", books.user, books.jobs[0])
    return books


def by(rows, key):
    return {row[key]: row for row in rows}


def test_an_assigned_person_sees_only_their_jobs_bills_and_a_split_bill_only_in_part(world):
    bills = by(rows(assigned(world).run("list_open_bills", {})), "voucher_number")
    assert set(bills) == {"VCH-1048", "VCH-1050"}             # not J-1002's VCH-1049, not the overhead VCH-1051
    split = bills["VCH-1050"]
    assert (split["job"], split["amount"], split["open_amount"]) == ("J-1001", "400.00", "400.00")


def test_an_assigned_person_sees_only_their_jobs_invoices_and_pos(world):
    books = assigned(world)
    assert set(by(rows(books.run("list_open_invoices", {})), "invoice_number")) == {"INV-0401"}
    pos = by(rows(books.run("list_purchase_orders", {})), "po_number")
    assert set(pos) == {"PO-0007", "PO-0009"}                 # the stock PO-0008 has no job
    assert (pos["PO-0009"]["ordered"], pos["PO-0009"]["received"], pos["PO-0009"]["job"]) == (
        "1200.00", "1000.00", "J-1001")


def test_an_all_jobs_person_sees_every_row_and_whole_totals(books):
    bills = by(rows(books.run("list_open_bills", {})), "voucher_number")
    assert set(bills) == {"VCH-1048", "VCH-1049", "VCH-1050", "VCH-1051"}
    assert (bills["VCH-1050"]["job"], bills["VCH-1050"]["amount"]) == ("J-1001, J-1002", "1500.00")
    assert len(rows(books.run("list_open_invoices", {}))) == 3 and len(rows(books.run("list_purchase_orders", {}))) == 3
    (doc,) = rows(books.run("get_document", {"number": "VCH-1050"}))
    assert doc["total"] == "1500.00" and len(doc["lines"]) == 2


@pytest.mark.parametrize("number, sentence", [
    ("VCH-1049", "You can view projects only for projects assigned to you"),       # another job
    ("VCH-1051", "You can view projects only for a project assigned to you"),       # no job
])
def test_get_document_on_another_job_is_refused_with_the_job_scope_sentence(world, number, sentence):
    result = assigned(world).run("get_document", {"number": number})
    assert not result["ok"] and result["error"]["message"].startswith(sentence)


def test_get_document_shows_a_split_bill_only_in_part(world):
    books = assigned(world)
    (doc,) = rows(books.run("get_document", {"number": "VCH-1050"}))
    assert (doc["job"], doc["total"], doc["open_amount"]) == ("J-1001", "400.00", "400.00")
    assert [line["description"] for line in doc["lines"]] == ["Temp power, Maple St"]
    assert rows(books.run("get_document", {"number": "VCH-1048"}))[0]["number"] == "VCH-1048"


def without_part_figures(books, port, number_key, *names):
    row = next(r for r in getattr(books.menu, port).rows if r[number_key] == "VCH-1050")
    row["_jobs"] = [{k: v for k, v in part.items() if k not in names} for part in row["_jobs"]]


def test_get_document_on_a_split_bill_whose_parts_have_no_total_never_shows_the_whole(world):
    """Build prompt 27, P2-3: fail closed. The parts carry no `total`: the person sees no total (never 1500.00), the
    note says so, and the other figures are their parts' only."""
    books = assigned(world)
    without_part_figures(books, "documents", "number", "total")
    result = books.run("get_document", {"number": "VCH-1050"})["result"]
    (doc,) = result["rows"]
    assert "total" not in doc and "1500.00" not in json.dumps(result)
    assert doc["open_amount"] == "400.00" and result["amounts_note"] == MENU.AMOUNTS_NOTE
    assert MENU.AMOUNTS_NOTE == "Some amounts can't be shown for your jobs"


def test_a_part_missing_a_figure_leaves_it_out_of_the_row_and_the_totals(world):
    books = assigned(world)
    without_part_figures(books, "open_bills", "voucher_number", "open_amount")
    result = books.run("list_open_bills", {})["result"]
    split = by(result["rows"], "voucher_number")["VCH-1050"]
    assert "open_amount" not in split and split["amount"] == "400.00"
    assert result["totals"] == {"amount": "5005.00", "open_amount": "4605.00"}          # 1500.00 never counted
    assert result["amounts_note"] == MENU.AMOUNTS_NOTE


def test_only_one_part_missing_a_figure_still_hides_it(world):
    books = assigned(world)
    world.assign("PARENT", books.user, books.jobs[1])                   # both parts are theirs, one lacks the figure
    row = next(r for r in books.menu.documents.rows if r["number"] == "VCH-1050")
    row["_jobs"][1] = {k: v for k, v in row["_jobs"][1].items() if k != "total"}
    (doc,) = rows(books.run("get_document", {"number": "VCH-1050"}))
    assert "total" not in doc and doc["open_amount"] == "1500.00"


def test_the_fallback_table_shows_the_amounts_note_above_the_totals(world):
    from modules.ai import chat as C
    books = assigned(world)
    without_part_figures(books, "open_bills", "voucher_number", "open_amount")
    lines = C.results_table([("list_open_bills", books.run("list_open_bills", {}))]).splitlines()
    at = lines.index("list_open_bills:")
    assert lines[at + 2:at + 4] == [MENU.AMOUNTS_NOTE,                    # labelled since build prompt 28
                                    "Totals: amount 5005.00, open_amount 4605.00 (Total of the amounts shown)"]


def test_split_parts_with_every_figure_carry_no_amounts_note(world):
    result = assigned(world).run("get_document", {"number": "VCH-1050"})["result"]
    assert result["rows"][0]["total"] == "400.00" and "amounts_note" not in result


def test_an_assigned_person_with_no_jobs_sees_no_bills(world):
    assert rows(Books(world, scope="Assigned").run("list_open_bills", {})) == []


def test_a_person_with_no_job_view_is_not_limited_here(world):
    books = Books(world, permissions_held=tuple(p for p in BOOKS if p != "project.view"), scope="Assigned")
    assert len(rows(books.run("list_open_bills", {}))) == 4


# --- The app's own totals and counts (build prompt 22, Part A) --------------------------------------------------------

def test_a_list_carries_the_apps_count_and_totals(books):
    result = books.run("list_open_bills", {})["result"]
    assert result["count"] == {"shown": 4, "not_shown": 0, "all": 4}
    assert result["totals"] == {"amount": "7295.00", "open_amount": "7295.00"}      # the owner's 7,295.00


def test_totals_cover_only_the_rows_the_person_may_see(world):
    result = assigned(world).run("list_open_bills", {})["result"]
    assert result["count"]["all"] == 2
    assert result["totals"] == {"amount": "5005.00", "open_amount": "5005.00"}      # 4605.00 + their 400.00 part


def test_totals_include_rows_past_the_fifty_shown(world):
    result = Books(world, extra_bills=61).run("list_open_bills", {"vendor": "Acme Lumber"})["result"]
    assert result["count"] == {"shown": 50, "not_shown": 12, "all": 62}
    assert result["totals"]["amount"] == "10723.30"                                  # 4605.00 + 61 bills


def test_job_cost_and_the_other_lists_carry_totals_and_reports_bring_their_own(books):
    costs = books.run("job_cost_summary", {"job": "J-1001"})["result"]
    assert costs["totals"] == {"budget": "60000.00", "committed": "52000.00", "actual": "41000.00",
                               "variance": "19000.00"}
    assert books.run("list_open_invoices", {})["result"]["totals"]["open_amount"] == "48625.00"
    report = books.run("run_report")["result"]
    assert "totals" not in report and report["rows"][-1] == {"line": "Gross profit", "amount": "21500.00"}
    assert report["count"]["all"] == 3
    assert "totals" not in books.run("get_document")["result"]


# --- Saying when a list is limited (build prompt 22, Part C) -------------------------------------------------------------

def test_a_limited_list_says_so_and_never_how_much_was_hidden(world):
    result = assigned(world).run("list_open_bills", {})["result"]
    assert result["scope"] == "Your jobs only: J-1001" and result["hidden_by_scope"] is True
    text = json.dumps(result)
    assert "VCH-1049" not in text and "VCH-1051" not in text and "1100.00" not in text and "1500.00" not in text
    assert result["count"] == {"shown": 2, "not_shown": 0, "all": 2}
    assert set(result) == {"item", "rows", "more", "count", "totals", "scope", "hidden_by_scope"}


@pytest.mark.parametrize("name, args", [("list_open_invoices", {}), ("list_purchase_orders", {}), ("find_job", None),
                                        ("run_report", {"report": "Job cost by job"}),
                                        ("get_document", {"number": "VCH-1050"})])
def test_every_limited_item_carries_the_note(world, name, args):
    result = assigned(world).run(name, args)["result"]
    assert result["scope"] == "Your jobs only: J-1001" and result["hidden_by_scope"] is True


def test_no_note_when_nothing_was_taken_away(world):
    books = assigned(world)
    assert "scope" not in books.run("list_open_invoices", {"customer": "Harbor Homes"})["result"]
    assert "scope" not in books.run("job_cost_summary", {"job": "J-1001"})["result"]


@pytest.mark.parametrize("name", ["list_open_bills", "list_open_invoices", "list_purchase_orders", "find_job",
                                  "get_document"])
def test_an_all_jobs_person_gets_no_note(books, name):
    result = books.run(name, {"number": "VCH-1050"} if name == "get_document" else None)["result"]
    assert "scope" not in result and "hidden_by_scope" not in result


# --- The records switch --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(MENU.MENU))
def test_with_the_switch_off_only_the_52_items_work(books, name):
    books.switch(False)
    result = books.run(name)
    if MENU.MENU[name].section == "5.2":
        assert result["ok"]
    else:
        assert result == MENU.refused(MENU.RECORDS_OFF)


# --- The removal list ------------------------------------------------------------------------------------------------

def test_tax_ids_and_bank_numbers_never_come_back(books):
    found = rows(books.run("find_vendor", {"text": "Acme"}))
    assert found and "12-3456789" not in str(found) and "000123456789" not in str(found)
    lines = rows(books.run("list_unmatched_bank_lines"))
    assert "4111" not in str(lines) and any(MENU.REMOVED in r["description"] for r in lines)
    (doc,) = rows(books.run("get_document"))
    assert all("account_number" not in line for line in doc["lines"])


@pytest.mark.parametrize("text", ["SSN 123-45-6789", "EIN 12-3456789", "acct 000123456789", "card 4111111111111111",
                                  "routing 021000021"])
def test_text_that_looks_like_a_tax_id_or_account_number_is_removed(text):
    assert MENU.scrub(text).endswith(MENU.REMOVED)


def test_an_admin_can_add_to_the_removal_list_but_not_take_from_it(books):
    books.menu.removal_added = ("terms",)
    (vendor,) = rows(books.run("find_vendor", {"text": "Acme"}))
    assert "terms" not in vendor and "name" in vendor
    assert {"tax_id", "bank_account", "card_number", "password", "wage_rate", "burden"} <= MENU.ALWAYS_REMOVED
    assert all(MENU.is_removed(n) for n in ("password_digest", "vendor_bank_details", "employee_wage", "card_last4",
                                            "contact_id", "_project_id"))


# --- Money the role can't see ------------------------------------------------------------------------------------

def test_a_role_that_cant_see_money_is_refused_whole_before_the_read(world):
    books = Books(world)
    books.menu.money = MP.InMemoryMoneyAccess({books.user})
    asked = []
    books.menu.vendors.read = lambda context, args: asked.append(args) or []
    assert books.run("find_vendor") == MENU.refused(MENU.MONEY_HIDDEN)
    assert asked == []
    assert books.run("period_status")["ok"] and books.run("explain_screen")["ok"]     # no money: still works


# --- Row limit ------------------------------------------------------------------------------------------------------

def test_fifty_rows_and_how_many_more(world):
    books = Books(world, extra_bills=61)
    result = books.run("list_open_bills", {"vendor": "Acme Lumber"})["result"]
    assert len(result["rows"]) == 50 and result["more"] == 12 and result["note"] == "and 12 more"


# --- Unknown items and arguments --------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, args", [
    ("pay_bill", {}), ("approve", {}), (None, {}), ("FIND_VENDOR", {"text": "a"}),
    ("find_vendor", {"text": "a", "company": "OTHER"}), ("find_vendor", {"text": "a", "user": 1}),
    ("find_vendor", {}), ("find_vendor", {"text": 7}), ("find_vendor", {"text": "x" * 101}),
    ("list_open_bills", {"due_before": "12/31/2026"}), ("list_open_invoices", {"overdue_only": "yes"}),
    ("pick_report", {"report": "Profit and loss", "basis": "magic"}), ("get_document", {"number": "1048; DROP"}),
    ("find_vendor", ["a"])])
def test_unknown_items_and_bad_arguments_are_refused_before_anything_runs(books, name, args):
    result = MENU.run_item(books.context, books.ai, books.menu, name, args)
    assert not result["ok"] and result["error"]["message"] in (MENU.UNKNOWN_ITEM, MENU.BAD_ARGUMENTS)
    assert books.world.events("PARENT") == []


def test_pick_report_sends_no_figures(books):
    (row,) = rows(books.run("pick_report"))
    assert row == {"report": "Profit and loss", "kind": "financial", "from": "2026-01-01", "to": "2026-03-31",
                   "compare": "prior_year"}
    assert books.run("pick_report")["result"]["run_here"] is True


def test_run_report_returns_its_rows_and_settings(books):
    result = books.run("run_report")["result"]
    assert result["report"] == "Profit and loss" and result["settings"] == {"from": "2026-01-01", "to": "2026-11-30"}
    assert [r["amount"] for r in result["rows"]] == ["120000.00", "-98500.00", "21500.00"]


def test_only_published_playbook_pages_for_the_assistant(books):
    assert rows(books.run("read_playbook_page", {"title": "Draft"})) == []


# --- The real services, wrapped read-only ----------------------------------------------------------------------------

def test_period_status_wraps_the_period_service(books):
    books.world.settings("PARENT")
    with books.world._company("PARENT") as c:
        periods.seed_years(c, 1, 2026, count=1)
    books.menu.periods = MP.PeriodsService()
    found = rows(books.run("period_status"))
    assert found and {r["status"] for r in found} == {"open"}
    assert set(found[0]) == {"period", "year", "start_date", "end_date", "status", "checks_passed", "checks_total"}
    assert all("checks_total" not in r for r in found[1:])


def test_find_customer_wraps_the_contact_service_and_drops_the_address(books):
    with books.world._company("PARENT") as c:
        c.execute("INSERT INTO contact (name, is_customer, customer_code, address) "
                  "VALUES ('Harbor Homes', 1, 'HAHO0001', '1 Made-up Way')")
    books.menu.customers = MP.CustomersService({"HAHO0001": (4_000_000, 1_000)})
    (customer,) = rows(books.run("find_customer"))
    assert customer == {"code": "HAHO0001", "name": "Harbor Homes", "open_balance": "40000.00",
                        "overdue_amount": "10.00"}
