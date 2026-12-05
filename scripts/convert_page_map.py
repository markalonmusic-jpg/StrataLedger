"""Convert the page map's section B into registry rows: modules/api/planned_actions.py (3.1-B).

    python scripts/convert_page_map.py                    (dry run: counts; reads docs/phase3/page_action_map_sectionB.md)
    python scripts/convert_page_map.py --apply            (writes the file)
    python scripts/convert_page_map.py --apply --out <file>   (writes elsewhere: the F6 test)
    An explicit <path> argument or STRATALEDGER_PAGE_MAP overrides the repo copy.

Every converted row is unbuilt: the dispatcher refuses it with `not_built` until its sub-phase builds it in
modules/api/actions.py. Planning readings (owner may correct), all in the tables below:
* A page's sub-phase is its wave's (WAVE_SUB_PHASE) unless PAGE_SUB_PHASE places it elsewhere, following the plan's
  section 4 tables (example: approvals.html is wave 3 but the approvals inbox is in 3.2).
* An action's sub-phase is the earliest sub-phase of the pages that call it.
* `writes` on an unbuilt row is guessed from the verb (READ_WORDS); the builder sets it for real.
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
# Named in the generated header; kept as the original planning file name so the output stays byte-identical.
SOURCE_NAME = "phase3_page_action_map_2026-12-03.md"

WAVE_SUB_PHASE = {0: "3.1", 1: "3.3", 2: "3.4", 3: "3.5", 4: "3.6", 5: "3.7", 6: "3.8", 7: "3.10a", 8: "3.12a",
                  9: "3.13"}
PAGE_SUB_PHASE = {
    # 3.2 shared services and company admin
    **dict.fromkeys(("approvers.html", "audit-log.html", "backups.html", "company.html", "connections.html",
                     "console-backups.html", "csv-import.html", "import-wizard.html", "settings-index.html",
                     "settings.html", "users.html", "erp-settings.html", "approvals.html"), "3.2"),
    # 3.3 master records: cost codes, bank and card account setup, items and units, the minimal job record
    **dict.fromkeys(("cost-codes.html", "bank-accounts.html", "job-new.html"), "3.3"),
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
    # 3.11 field, operations and purchasing (POs and deliveries moved here, owner 12/03 20:15)
    **dict.fromkeys(("purchase-orders.html", "deliveries.html", "pull-tickets.html", "schedule-templates.html",
                     "pm-materials-settings.html", "field-crew-board.html", "field-crew-tomorrow.html",
                     "field-crews.html", "field-daily-log.html", "field-event.html", "field-material-forecast.html",
                     "field-material-requests.html", "field-schedule-import.html"), "3.11"),
    # 3.10a: service types and custom fields
    "service-types.html": "3.10a",
    # 3.12b estimating and contracts
    **dict.fromkeys(("estimate-approve.html", "estimate-builder.html", "estimate-new.html", "estimate-price.html",
                     "estimate-send.html", "estimates.html", "contract-cancel.html", "contract-templates.html",
                     "contracts.html", "sign-contract.html"), "3.12b"),
}
SUB_PHASES = ("3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9",
              "3.10a", "3.10b", "3.11", "3.12a", "3.12b", "3.13")
READ_WORDS = {"list", "get", "view", "preview", "search", "options", "capabilities", "status", "report", "export",
              "print", "history", "summary", "aging", "detail", "details", "lookup", "read", "load", "check",
              "totals", "balance", "balances", "download", "find", "suggest", "compare", "show", "filter", "count",
              "creation", "pdf", "render", "statement", "forecast", "explain", "kpis", "kpi"}

WAVE = re.compile(r"^### Wave (\d+)\b")
PAGE = re.compile(r"^#### ([\w.-]+\.html):")
ROW = re.compile(r"^\| `([a-z][a-z0-9_]*\.[a-z][a-z0-9_]*)` \|")


def parse(text):
    """{action: [permission, service, status, {pages}]} and {page: sub_phase} from section B."""
    in_b = False
    wave = page = None
    actions, pages = {}, {}
    for line in text.splitlines():
        if line.startswith("## "):
            in_b = line.startswith("## B.")
            continue
        if not in_b:
            continue
        if (m := WAVE.match(line)):
            wave = int(m.group(1))
            continue
        if line.startswith("### "):
            wave = None                   # "Pages with no actions of their own"
            continue
        if (m := PAGE.match(line)) and wave is not None:
            page = m.group(1)
            pages[page] = PAGE_SUB_PHASE.get(page, WAVE_SUB_PHASE[wave])
            continue
        if (m := ROW.match(line)) and page is not None:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 5:
                raise ValueError(f"unexpected row: {line}")
            name, permission, service, status = m.group(1), cells[1], cells[2], cells[3]
            row = actions.setdefault(name, [permission, service, status, set()])
            row[3].add(page)
    return actions, pages


def writes(name):
    verb = name.split(".", 1)[1]
    return not (set(verb.split("_")) & READ_WORDS)


def rows(actions, pages):
    out = []
    for name in sorted(actions):
        permission, service, status, on_pages = actions[name]
        sub_phase = min((pages[p] for p in on_pages), key=SUB_PHASES.index)
        out.append((name, permission, service, status, sub_phase, tuple(sorted(on_pages)), writes(name)))
    return out


def render(out, pages, source_name):
    lines = ['"""GENERATED by scripts/convert_page_map.py from the page map\'s section B '
             f'({source_name}). Do not edit by hand.',
             "",
             "Each row: (action, permission as the map gives it, service on main, map status, sub-phase, pages,",
             "writes guessed from the verb). Every row is unbuilt; modules/api/actions.py replaces a row when it is",
             'built. PAGES: every product page in section B with its sub-phase."""',
             "",
             "PLANNED = ("]
    lines += [f"    {row!r}," for row in out]
    lines += [")", "", "PAGES = {"]
    lines += [f"    {page!r}: {sub!r}," for page, sub in sorted(pages.items())]
    lines += ["}", ""]
    return "\n".join(lines)


def write_rows(path, out, pages, source_name):
    """Write the generated module with LF line ends on every system (the repo stores .py files as LF)."""
    Path(path).write_text(render(out, pages, source_name), encoding="utf-8", newline=chr(10))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("page_map", nargs="?", default=os.environ.get("STRATALEDGER_PAGE_MAP") or str(DEFAULT_PAGE_MAP),
                        help="default: docs/phase3/page_action_map_sectionB.md, or STRATALEDGER_PAGE_MAP")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--out", default=str(OUT), help="where --apply writes (default: modules/api/planned_actions.py)")
    args = parser.parse_args(argv)
    source = Path(args.page_map)
    actions, pages = parse(source.read_text(encoding="utf-8"))
    out = rows(actions, pages)
    occurrences = sum(len(r[5]) for r in out)
    print(f"{len(out)} actions ({occurrences} page rows) on {len(pages)} pages")
    for sub in SUB_PHASES:
        print(f"  {sub}: {sum(1 for r in out if r[4] == sub)} actions")
    if args.apply:
        write_rows(args.out, out, pages, SOURCE_NAME)
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
