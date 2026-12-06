"""Convert the page map's section B into registry rows: modules/api/planned_actions.py (3.1-B, placements 2026-12-05).

    python scripts/convert_page_map.py                    (dry run: counts; reads docs/phase3/page_action_map_sectionB.md)
    python scripts/convert_page_map.py --apply            (writes the file)
    python scripts/convert_page_map.py --apply --out <file>   (writes elsewhere: the F6 test)
    An explicit <path> argument or STRATALEDGER_PAGE_MAP overrides the repo copy.

Every converted row is unbuilt: the dispatcher refuses it with `not_built` until its sub-phase builds it in
modules/api/actions.py. Planning readings (owner may correct), all in the tables below:
* A page's sub-phase is its wave's (WAVE_SUB_PHASE) unless PAGE_SUB_PHASE places it elsewhere, following the plan's
  section 4 tables (example: approvals.html is wave 3 but the approvals inbox is in 3.2).
* An action's sub-phase is its AREA's (AREA_SUB_PHASE), with per-action overrides (ACTION_SUB_PHASE). It is not the
  earliest page that shows a button for it (placement review 2026-12-05; owner 12/05 12:50).
* A button on an earlier page for a later area's action is a link, never a call (owner answer 1). The map marks that
  row "(link, hidden until <sub-phase>)"; the converter keeps the page out of the action's pages and lists the link
  in LINKS. A row that is later than its page and not marked, or a mark on a row that is not later, stops the run.
* Pages the map lists under "Non-product pages that carry rows" are skipped (example: a duplicate page).
* `writes` on an unbuilt row is guessed from the verb (READ_WORDS) unless WRITES_OVERRIDE says; the builder sets it.
* A permission is one code or a special value; a trailing "(sensitive)" is dropped (the permission table knows).
"""
import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "modules" / "api" / "planned_actions.py"
# The repo copy of section B is the source of truth (owner v319 item 4); STRATALEDGER_PAGE_MAP overrides it.
DEFAULT_PAGE_MAP = ROOT / "docs" / "phase3" / "page_action_map_sectionB.md"
# Named in the generated header: the repo copy, not the planning file.
SOURCE_NAME = "docs/phase3/page_action_map_sectionB.md"

WAVE_SUB_PHASE = {0: "3.1", 1: "3.3", 2: "3.4", 3: "3.5", 4: "3.6", 5: "3.7", 6: "3.8", 7: "3.10a", 8: "3.12a",
                  9: "3.13"}
PAGE_SUB_PHASE = {
    # 3.2 shared services and company admin
    **dict.fromkeys(("approvers.html", "audit-log.html", "backups.html", "company.html", "connections.html",
                     "console-backups.html", "csv-import.html", "import-wizard.html", "settings-index.html",
                     "settings.html", "users.html", "erp-settings.html", "approvals.html"), "3.2"),
    # 3.3 master records: cost codes, bank and card account setup, items and units, the minimal job record and its
    # list (owner 12/05 12:50 answer 2: jobs.html moves here from 3.10a)
    **dict.fromkeys(("cost-codes.html", "bank-accounts.html", "job-new.html", "jobs.html"), "3.3"),
    # 3.4 general ledger: company group, payroll as a reviewed import, P&L and balance sheet
    **dict.fromkeys(("company-group.html", "payroll.html", "pl-ytd.html", "balance-sheet.html"), "3.4"),
    # 3.6 receivables: make a deposit
    "deposit.html": "3.6",
    # 3.7 fixed assets and loans
    **dict.fromkeys(("assets.html", "asset-detail.html", "asset-dispose.html", "loans.html", "loan.html"), "3.7"),
    # 3.8 the close checklist
    "close.html": "3.8",
    # 3.10b construction billing
    **dict.fromkeys(("payapps.html", "payapp-detail.html", "payapp-new.html", "sub-payapp-detail.html",
                     "sub-payapp-new.html", "change-orders.html", "change-order.html", "change-order-new.html",
                     "change-order-approval.html", "change-order-send.html", "pco-approve.html"), "3.10b"),
    # 3.11 field, operations and purchasing (POs and deliveries moved here, owner 12/03 20:15; the stock side of an
    # inventory item is stock, so inventory-item.html comes here from 3.3, review 1.1)
    **dict.fromkeys(("purchase-orders.html", "deliveries.html", "pull-tickets.html", "schedule-templates.html",
                     "pm-materials-settings.html", "field-crew-board.html", "field-crew-tomorrow.html",
                     "field-crews.html", "field-daily-log.html", "field-event.html", "field-material-forecast.html",
                     "field-material-requests.html", "field-schedule-import.html", "inventory-item.html"), "3.11"),
    # 3.10a: service types and custom fields
    "service-types.html": "3.10a",
    # 3.12b estimating and contracts; the three wf-est step pages belong to their parent flow (review 1.1)
    **dict.fromkeys(("estimate-approve.html", "estimate-builder.html", "estimate-new.html", "estimate-price.html",
                     "estimate-send.html", "estimates.html", "contract-cancel.html", "contract-templates.html",
                     "contracts.html", "sign-contract.html", "service-job.html", "service-quote-sign.html",
                     "service-settings.html"), "3.12b"),
}
SUB_PHASES = ("3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9",
              "3.10a", "3.10b", "3.11", "3.12a", "3.12b", "3.13")

# An action's sub-phase: the sub-phase of the area that owns it (the plan's section 4 scope), then the overrides below.
AREA_SUB_PHASE = {
    # 3.1
    **dict.fromkeys(('company', 'session'), '3.1'),
    # 3.2
    **dict.fromkeys(('approval', 'approver', 'audit', 'backup', 'connection', 'import', 'settings', 'user'), '3.2'),
    # 3.3
    **dict.fromkeys(('account', 'cost_code', 'customer', 'dimension', 'payment_term', 'tax_rate', 'unit', 'vendor'), '3.3'),
    # 3.4
    **dict.fromkeys(('intercompany', 'je', 'opening_balance', 'payroll', 'period', 'reclass'), '3.4'),
    # 3.5
    **dict.fromkeys(('bill', 'capture', 'pay_run', 'vendor_refund'), '3.5'),
    # 3.6
    **dict.fromkeys(('credit_memo', 'customer_refund', 'deposit', 'invoice', 'receipt', 'statement', 'write_off'), '3.6'),
    # 3.7
    **dict.fromkeys(('asset', 'bank_account', 'bank_feed', 'bank_rec', 'loan', 'transfer'), '3.7'),
    # 3.8
    **dict.fromkeys(('dashboard', 'operating_plan', 'report'), '3.8'),
    # 3.10a
    **dict.fromkeys(('job', 'pm_home', 'service_type'), '3.10a'),
    # 3.10b
    **dict.fromkeys(('change_order', 'pay_app', 'sub_pay_app'), '3.10b'),
    # 3.11
    **dict.fromkeys(('delivery', 'field', 'item', 'po', 'pull_ticket', 'schedule_template'), '3.11'),
    # 3.12a
    **dict.fromkeys(('case', 'lead'), '3.12a'),
    # 3.12b
    **dict.fromkeys(('contract', 'estimate'), '3.12b'),
    # 3.13
    **dict.fromkeys(('playbook',), '3.13'),
}
# Actions that sit in a different sub-phase than their area (a screen of the area's own comes earlier or later).
ACTION_SUB_PHASE = {
    'bank_account.export': '3.3',
    'bank_account.list': '3.3',
    'bank_account.save': '3.3',
    'bill.match_check': '3.11',
    'bill.override_match': '3.11',
    'capture.add_serials': '3.11',
    'company.backup_all': '3.2',
    'company.create_sample': '3.9',
    'company.group_overview': '3.4',
    'customer.print_statements': '3.6',
    'item.import': '3.3',
    'item.list': '3.3',
    'item.material_code_save': '3.3',
    'item.save': '3.3',
    'job.cancel_contract': '3.12b',
    'job.create': '3.3',
    'job.export': '3.3',
    'job.list': '3.3',
    'job.log_case': '3.12a',
    'job.update': '3.3',
    'pay_run.release_retainage': '3.10b',
    'period.check_mode_set': '3.8',
    'period.close_checks': '3.8',
    'period.task_done': '3.8',
    'period.task_save': '3.8',
    'pm_home.create_po': '3.11',
    'pm_home.pull_items': '3.11',
    'pm_home.send_back': '3.12b',
    'pm_home.settings_save': '3.11',
    'pm_home.start_pricing': '3.12b',
    'report.balance_sheet': '3.4',
    'report.export': '3.4',
    'report.gl_detail': '3.4',
    'report.job_reports': '3.10a',
    'report.pl': '3.4',
    'report.print': '3.4',
    'report.run': '3.4',
    'report.trial_balance': '3.4',
    'session.preferences_save': '3.2',
    'settings.system_account_set': '3.3',
    'settings.system_accounts_get': '3.3',
    'vendor.request_refund': '3.5',
}

# A special permission is one of these words; every other permission is one code from services/permissions.py.
SPECIAL_PERMISSIONS = ("-", "signed_in", "own", "master", "per_document")

# `writes` is guessed from the verb; these rows are known to differ (review section 6). A write marked read-only skips
# the request-id repeat rule and the writer lock, so every read-only guess that writes is listed first.
WRITES_OVERRIDE = {
    # written, though the verb looks like a read
    **dict.fromkeys(("item.count", "job.status_update", "pm_home.status_update", "lead.save_view",
                     "period.check_mode_set", "import.preview", "bank_account.details_set", "backup.export_all"),
                    True),
    # read, though the verb does not look like one
    **dict.fromkeys(("settings.index", "import.types", "import.template", "import.errors_file", "field.errors_file",
                     "item.labels", "deposit.slip", "company.group_overview", "dashboard.home", "pm_home.home",
                     "lead.home", "field.board", "job.calendar", "report.pl", "report.cash_flow", "report.run",
                     "report.job_reports", "report.records_run", "statement.build", "pay_app.bills_in_payapp"),
                    False),
}
READ_WORDS = {"list", "get", "view", "preview", "search", "options", "capabilities", "status", "report", "export",
              "print", "history", "summary", "aging", "detail", "details", "lookup", "read", "load", "check",
              "totals", "balance", "balances", "download", "find", "suggest", "compare", "show", "filter", "count",
              "creation", "pdf", "render", "statement", "forecast", "explain", "kpis", "kpi"}

WAVE = re.compile(r"^### Wave (\d+)\b")
PAGE = re.compile(r"^#### ([\w.-]+\.html):")
ROW = re.compile(r"^\| `([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)`(?: \(link, hidden until (3\.\d+[ab]?)\))? \|")
NON_PRODUCT_HEADING = "### Non-product pages that carry rows"
NON_PRODUCT_ROW = re.compile(r"^\| ([\w.-]+\.html) \|")
CODE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")


def action_sub_phase(name):
    area = name.partition(".")[0]
    if name in ACTION_SUB_PHASE:
        return ACTION_SUB_PHASE[name]
    if area not in AREA_SUB_PHASE:
        raise ValueError(f"{name}: the area {area!r} has no sub-phase in AREA_SUB_PHASE")
    return AREA_SUB_PHASE[area]


def clean_permission(name, text):
    """One code or a special value. The map marks sensitive codes "(sensitive)"; that is not part of the code."""
    permission = re.sub(r"\s*\(sensitive\)$", "", text.strip())
    if permission not in SPECIAL_PERMISSIONS and not CODE.match(permission):
        raise ValueError(f"{name}: the permission {text!r} is not a single code or a special value")
    return permission


def parse(text):
    """({action: [permission, service, status, {pages}]}, {page: sub_phase}, {(page, action): until}) from section B."""
    in_b = False
    wave = page = None
    skipped, in_skipped = set(), False
    rows_seen = []                        # (page, action, permission, service, status, until)
    pages = {}
    for line in text.splitlines():
        if line.startswith("## "):
            in_b = line.startswith("## B.")
            wave = page = None
            in_skipped = False
            continue
        if not in_b:
            continue
        if line.startswith("### "):
            in_skipped = line.startswith(NON_PRODUCT_HEADING)
            wave = int(m.group(1)) if (m := WAVE.match(line)) else None
            page = None
            continue
        if in_skipped:
            if (m := NON_PRODUCT_ROW.match(line)):
                skipped.add(m.group(1))
            continue
        if (m := PAGE.match(line)) and wave is not None:
            page = m.group(1)
            pages[page] = PAGE_SUB_PHASE.get(page, WAVE_SUB_PHASE[wave])
            continue
        if (m := ROW.match(line)) and page is not None:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 5:
                raise ValueError(f"unexpected row: {line}")
            rows_seen.append((page, m.group(1), cells[1], cells[2], cells[3], m.group(2)))
    actions, links = {}, {}
    for page, name, permission, service, status, until in rows_seen:
        if page in skipped:
            continue
        permission = clean_permission(name, permission)
        row = actions.setdefault(name, [permission, service, status, set()])
        if row[0] != permission:
            raise ValueError(f"{name}: two permissions in the map ({row[0]!r} and {permission!r} on {page})")
        sub_phase = action_sub_phase(name)
        later = SUB_PHASES.index(sub_phase) > SUB_PHASES.index(pages[page])
        if until is not None:
            if not later or until != sub_phase:
                raise ValueError(f"{name} on {page}: marked a link until {until}, but the action is {sub_phase} and "
                                 f"the page {pages[page]}")
            links[(page, name)] = until
        elif later:
            raise ValueError(f"{name} on {page}: the action is {sub_phase}, after the page's {pages[page]}; mark the "
                             f"row \"(link, hidden until {sub_phase})\" or place the action")
        else:
            row[3].add(page)
    return actions, {p: s for p, s in pages.items() if p not in skipped}, links


def writes(name):
    if name in WRITES_OVERRIDE:
        return WRITES_OVERRIDE[name]
    verb = name.split(".", 1)[1]
    return not (set(verb.split("_")) & READ_WORDS)


def rows(actions, pages):
    return [(name, actions[name][0], actions[name][1], actions[name][2], action_sub_phase(name),
             tuple(sorted(actions[name][3])), writes(name)) for name in sorted(actions)]


def render(out, pages, source_name, links=()):
    lines = ['"""GENERATED by scripts/convert_page_map.py from the page map\'s section B '
             f'({source_name}). Do not edit by hand.',
             "",
             "Each row: (action, permission: one code or a special value, service on main, map status, sub-phase,",
             "pages that call it, writes guessed from the verb or set in the converter). Every row is unbuilt;",
             "modules/api/actions.py replaces a row when it is built. PAGES: every product page in section B with its",
             "sub-phase. LINKS: (page, action, sub-phase): a button on an earlier page that opens the owning page and",
             'is hidden until that sub-phase is live; it never calls the action."""',
             "",
             "PLANNED = ("]
    lines += [f"    {row!r}," for row in out]
    lines += [")", "", "PAGES = {"]
    lines += [f"    {page!r}: {sub!r}," for page, sub in sorted(pages.items())]
    lines += ["}", "", "LINKS = ("]
    lines += [f"    {link!r}," for link in sorted(links)]
    lines += [")", ""]
    return "\n".join(lines)


def write_rows(path, out, pages, source_name, links=()):
    """Write the generated module with LF line ends on every system (the repo stores .py files as LF)."""
    Path(path).write_text(render(out, pages, source_name, links), encoding="utf-8", newline=chr(10))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("page_map", nargs="?", default=os.environ.get("STRATALEDGER_PAGE_MAP") or str(DEFAULT_PAGE_MAP),
                        help="default: docs/phase3/page_action_map_sectionB.md, or STRATALEDGER_PAGE_MAP")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--out", default=str(OUT), help="where --apply writes (default: modules/api/planned_actions.py)")
    args = parser.parse_args(argv)
    source = Path(args.page_map)
    actions, pages, links = parse(source.read_text(encoding="utf-8"))
    out = rows(actions, pages)
    occurrences = sum(len(r[5]) for r in out)
    print(f"{len(out)} actions ({occurrences} page rows, {len(links)} links) on {len(pages)} pages")
    for sub in SUB_PHASES:
        print(f"  {sub}: {sum(1 for r in out if r[4] == sub)} actions")
    if args.apply:
        write_rows(args.out, out, pages, SOURCE_NAME, [(p, a, u) for (p, a), u in links.items()])
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
