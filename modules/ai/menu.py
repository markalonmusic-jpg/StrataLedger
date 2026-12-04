"""The chat menu: the fixed list of look-ups the model may pick from (build prompt 19, Part A; contract section 5).

    run_item(context, ai_ports, menu_ports, name, args) -> {"ok": true, "result": {...}} or {"ok": false, "error": ...}

The model can only NAME an item on this list and give its inputs; the app decides everything else. Every item
declares its inputs (typed), its outputs (the only fields that can come back), the tables it reads, the permission
it is checked with (the service map's "Agent OK?" column), whether it needs "Let the assistant read company
records", and whether its result leaves the computer (sent to the provider). For each call, in this order:

1. The item must be on the list and its arguments must be exactly its inputs, typed; anything else is refused with
   a fixed sentence (the model cannot name a company, a user or a field).
2. 5.3 items need the records switch (contract 5.3; owner 15.1); 5.2 items work with it off.
3. `authorize` with origin Agent, as the signed-in person, in the open company (through gate.refusal_for, so
   AGENT_ALLOWED applies). A job named in the arguments is checked with its project (job scope); rows that carry a
   job are kept only when the person may see that job. For a person limited to assigned jobs, the open bills, open
   invoices and PO lists and get_document show only their jobs' rows, no row without a job, and only their part of a
   row split across jobs (build prompt 20, _own_jobs).
4. An item with money fields is refused whole for a role that can't see money, with the report contract's sentence;
   nothing is partly shown.
5. The result keeps only the item's output fields, then the removal list (O15) is applied: tax IDs, bank and card
   numbers, passwords, keys, sign-in details, audit log content and per-person wages or burden never come back, by
   field name and by what the text looks like. Internal ids never leave (keys starting "_", or ending "_id").
   Money is a decimal string, dates "YYYY-MM-DD", at most 50 rows with "and N more". Every result carries the app's
   own counts, and a list's carries its totals over exactly the rows the person may see (build prompt 22).
A refused item returns the sentence the person would see, for the model to repeat.
"""
import re
from dataclasses import dataclass

from modules.ai import gate

ROW_LIMIT = 50                         # planning figure (contract 5.1)
TEXT, DATE, YES_NO, ENUM, NUMBER_TEXT = "text", "date", "yes_no", "enum", "display_number"

UNKNOWN_ITEM = "The assistant asked for something that is not on the menu, so nothing was looked up."
BAD_ARGUMENTS = "The assistant asked with details this look-up does not take, so nothing was looked up."
RECORDS_OFF = ("Turn on 'Let the assistant read company records' on the AI settings page to let the assistant look "
               "this up.")
MONEY_HIDDEN = "This report uses money fields your role can't see."
NO_SUCH_JOB = "No job with that number was found."
NO_SUCH_REPORT = "No report with that name was found."
NO_SUCH_DOCUMENT = "No bill, invoice or purchase order with that number was found."
REMOVED = "[removed]"
SCOPE_PREFIX = "Your jobs only: "      # the scope note (build prompt 22, Part C)
AMOUNTS_NOTE = "Some amounts can't be shown for your jobs"     # build prompt 27, P2-3
TOTAL_SHOWN = "Total of the amounts shown"                     # build prompt 28 item 3: a total missing a hidden part
AMOUNT_HIDDEN = "_amount_hidden"       # a row mark only; keys starting "_" never leave (is_removed)

# The removal list (O15): always removed, whatever an Admin adds; an Admin can add names, never take these off.
ALWAYS_REMOVED = frozenset({
    "tax_id", "tin", "ssn", "ein", "bank_account", "bank_account_number", "account_number", "routing_number",
    "card_number", "iban", "swift", "password", "api_key", "key", "secret", "token", "username",
    "email", "sign_in", "audit", "audit_log", "wage", "wage_rate", "pay_rate", "hourly_rate", "salary", "burden",
    "burden_rate", "employee",
})
# A field whose name holds one of these words is removed too (password_*, *_card_*, *_wage, ...).
REMOVED_WORDS = ("password", "secret", "token", "tax_id", "ssn", "bank", "card", "routing", "iban", "wage",
                 "burden", "salary", "audit", "api_key")
# What a tax ID, a bank or card number looks like in text: SSN, EIN, and any run of 9 to 19 digits.
_LOOKS_SECRET = re.compile(r"\b\d{3}-\d{2}-\d{4}\b|\b\d{2}-\d{7}\b|\b(?:\d[ -]?){8,18}\d\b")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DISPLAY_NUMBER = re.compile(r"[A-Za-z]{1,4}[0-9A-Za-z]*-[0-9A-Za-z-]{1,20}")


@dataclass(frozen=True)
class Input:
    name: str
    kind: str
    required: bool = False
    choices: tuple = ()
    max_length: int = 200


@dataclass(frozen=True)
class MenuItem:
    name: str
    section: str                    # "5.2" works with the records switch off; "5.3" needs it
    inputs: tuple                   # Input, typed
    outputs: tuple                  # the only fields a row may carry
    tables: tuple                   # what the service reads (for the review; the real service names them)
    permission: str                 # the code checked; run_report and get_document pick theirs from the arguments
    port: str                       # the MenuPorts attribute that answers it
    money: tuple = ()               # outputs that are money (cents -> decimal string)
    dates: tuple = ()               # outputs that are dates
    line_outputs: tuple = ()        # a document's or report's `lines`: the only fields a line may carry
    job_input: str = ""             # the argument naming a job: checked with its project (job scope)
    leaves_computer: bool = True    # the result is sent to the provider (every item today; pick_report sends no
    #                                 figures, only the report and its settings)
    nouns: tuple = ()               # what its rows are called, singular and plural: the number-word check's nouns
    #                                 (build prompt 24); every item declares them (a test enforces it)
    counts: tuple = ()              # row fields that are counts of things ("checks_passed"), for the same check

    @property
    def needs_records(self):
        return self.section == "5.3"


def _items(*items):
    return {item.name: item for item in items}


JOB = Input("job", NUMBER_TEXT)
MENU = _items(
    # --- 5.2: needs no company records ---------------------------------------------------------------------------
    MenuItem("explain_screen", "5.2", (Input("screen", TEXT, required=True, max_length=80),), ("screen", "text"),
             ("bundled help",), "ai.use", "help_text", nouns=("page", "pages")),
    MenuItem("pick_report", "5.2",
             (Input("report", TEXT, required=True, max_length=120), Input("from", DATE), Input("to", DATE),
              Input("basis", ENUM, choices=("accrual", "cash")),
              Input("compare", ENUM, choices=("none", "prior_year", "prior_period"))),
             ("report", "kind", "from", "to", "basis", "compare"), ("report list",), "ai.use", "reports",
             dates=("from", "to"), nouns=("report", "reports")),
    # --- 5.3: needs the records switch ----------------------------------------------------------------------------
    MenuItem("run_report", "5.3",
             (Input("report", TEXT, required=True, max_length=120), Input("from", DATE), Input("to", DATE),
              Input("basis", ENUM, choices=("accrual", "cash")),
              Input("compare", ENUM, choices=("none", "prior_year", "prior_period")), JOB),
             ("line", "job", "amount", "compare_amount"), ("journal_line", "account", "project"), "report.financial",
             "reports", money=("amount", "compare_amount"), job_input="job", nouns=("line", "lines")),
    MenuItem("find_vendor", "5.3", (Input("text", TEXT, required=True, max_length=100),),
             ("code", "name", "kind", "active", "terms", "is_1099", "open_balance"), ("contact", "bill"), "ap.view",
             "vendors", money=("open_balance",), nouns=("vendor", "vendors")),
    MenuItem("find_customer", "5.3", (Input("text", TEXT, required=True, max_length=100),),
             ("code", "name", "open_balance", "overdue_amount"), ("contact", "invoice"), "ar.view", "customers",
             money=("open_balance", "overdue_amount"), nouns=("customer", "customers")),
    MenuItem("find_job", "5.3", (Input("text", TEXT, required=True, max_length=100),),
             ("job_number", "name", "customer", "stage", "contract_value", "billed_to_date", "cost_to_date"),
             ("project", "invoice", "journal_line"), "project.view", "jobs",
             money=("contract_value", "billed_to_date", "cost_to_date"), nouns=("job", "jobs")),
    MenuItem("job_cost_summary", "5.3", (Input("job", NUMBER_TEXT, required=True),),
             ("job", "cost_code", "budget", "committed", "actual", "variance", "percent_complete"),
             ("project", "cost_code", "journal_line", "purchase_order"), "report.job_cost", "job_costs",
             money=("budget", "committed", "actual", "variance"), job_input="job", nouns=("cost code", "cost codes")),
    MenuItem("list_open_bills", "5.3",
             (Input("vendor", TEXT, max_length=100), JOB, Input("due_before", DATE)),
             ("voucher_number", "vendor", "bill_number", "job", "bill_date", "due_date", "amount", "open_amount",
              "status", "holds"), ("bill", "contact", "project"), "ap.view", "open_bills",
             money=("amount", "open_amount"), dates=("bill_date", "due_date"), nouns=("bill", "bills")),
    MenuItem("list_open_invoices", "5.3",
             (Input("customer", TEXT, max_length=100), JOB, Input("overdue_only", YES_NO)),
             ("invoice_number", "customer", "job", "invoice_date", "due_date", "amount", "open_amount",
              "days_overdue"), ("invoice", "contact", "project"), "ar.view", "open_invoices",
             money=("amount", "open_amount"), dates=("invoice_date", "due_date"), nouns=("invoice", "invoices")),
    MenuItem("list_purchase_orders", "5.3",
             (Input("vendor", TEXT, max_length=100), JOB, Input("open_only", YES_NO)),
             ("po_number", "vendor", "job", "ordered", "received", "not_billed"), ("purchase_order", "goods_receipt"),
             "po.view", "purchase_orders", money=("ordered", "received", "not_billed"),
             nouns=("purchase order", "purchase orders", "PO", "POs")),
    MenuItem("get_document", "5.3", (Input("number", NUMBER_TEXT, required=True),),
             ("number", "kind", "party", "job", "date", "due_date", "total", "open_amount", "status", "lines"),
             ("bill", "invoice", "purchase_order"), "ap.view", "documents",
             money=("total", "open_amount", "amount"), dates=("date", "due_date"),
             line_outputs=("description", "quantity", "unit", "amount"),
             nouns=("bill", "bills", "invoice", "invoices", "purchase order", "purchase orders", "PO", "POs", "line",
                    "lines")),
    MenuItem("list_uncleared_payments", "5.3", (Input("account", TEXT, max_length=100),),
             ("date", "party", "amount", "date_paid", "account"), ("payment", "bank_account"), "ledger.view",
             "uncleared_payments", money=("amount",), dates=("date", "date_paid"), nouns=("payment", "payments")),
    MenuItem("list_unmatched_bank_lines", "5.3", (Input("account", TEXT, max_length=100),),
             ("date", "description", "amount", "account"), ("bank_statement_line",), "ledger.view",
             "unmatched_bank_lines", money=("amount",), dates=("date",),
             nouns=("bank line", "bank lines", "line", "lines")),
    MenuItem("period_status", "5.3", (), ("period", "year", "start_date", "end_date", "status", "checks_passed",
                                          "checks_total"), ("fiscal_period", "fiscal_year", "period_close_check"),
             "period.view", "periods", dates=("start_date", "end_date"), nouns=("period", "periods", "check", "checks"),
             counts=("checks_passed", "checks_total")),
    MenuItem("read_playbook_page", "5.3", (Input("title", TEXT, required=True, max_length=120),),
             ("title", "area", "text"), ("playbook_page",), "playbook.view", "playbook", nouns=("page", "pages")),
)
assert len(MENU) == 15
# The number-word check's nouns (build prompt 24): what the menu's rows are called, from the items themselves.
COUNTED_NOUNS = tuple(sorted({noun for item in MENU.values() for noun in item.nouns}))


def counts_in(envelopes):
    """The app's counts in these results, as plain decimal strings (build prompt 24): each result's row counts, any
    count field its item declares, and the number of entries in a row's list (a document's lines). Never an amount."""
    found = set()
    for envelope in envelopes:
        if not envelope.get("ok"):
            continue
        result = envelope["result"]
        found.update(str(value) for value in (result.get("count") or {}).values() if isinstance(value, int))
        item = MENU.get(result.get("item"))
        for row in result.get("rows") or []:
            for name in item.counts if item else ():
                if isinstance(row.get(name), int) and not isinstance(row[name], bool):
                    found.add(str(row[name]))
            found.update(str(len(value)) for value in row.values() if isinstance(value, list))
    return found
DOCUMENT_PERMISSIONS = (("VCH-", "ap.view"), ("BILL-", "ap.view"), ("INV-", "ar.view"), ("PO-", "po.view"))
REPORT_PERMISSIONS = {"financial": "report.financial", "job_cost": "report.job_cost"}
# Items whose envelope carries the app's totals of its money fields (build prompt 22, Part A). run_report brings its
# own total lines and get_document its own total; pick_report has no figures.
TOTALLED_ITEMS = frozenset({"find_vendor", "find_customer", "find_job", "job_cost_summary", "list_open_bills",
                            "list_open_invoices", "list_purchase_orders", "list_uncleared_payments",
                            "list_unmatched_bank_lines"})
# Items whose rows a person limited to assigned jobs sees only for their jobs (build prompt 20, owner).
OWN_JOBS_ITEMS = frozenset({"list_open_bills", "list_open_invoices", "list_purchase_orders", "get_document"})
# The menu's codes that project scope applies to (permissions.PROJECT_SCOPED; a test keeps the two in step).
PROJECT_SCOPED_CODES = frozenset({"project.view", "report.job_cost"})


def refused(message, kind="permission"):
    return {"ok": False, "error": {"kind": kind, "message": message}}


def _checked_args(item, args):
    """The arguments as the item takes them, or None when anything is unknown, missing, mistyped or too long."""
    if not isinstance(args, dict):
        return None
    inputs = {i.name: i for i in item.inputs}
    if set(args) - set(inputs):
        return None
    checked = {}
    for spec in item.inputs:
        value = args.get(spec.name)
        if value is None:
            if spec.required:
                return None
            continue
        if spec.kind == YES_NO:
            if not isinstance(value, bool):
                return None
        elif not isinstance(value, str) or not value.strip() or len(value) > spec.max_length:
            return None
        elif spec.kind == DATE and not _DATE.fullmatch(value):
            return None
        elif spec.kind == ENUM and value not in spec.choices:
            return None
        elif spec.kind == NUMBER_TEXT and not _DISPLAY_NUMBER.fullmatch(value.strip()):
            return None
        checked[spec.name] = value.strip() if isinstance(value, str) else value
    return checked


def _permission(item, args, menu_ports):
    """(permission, refusal): the code this call is checked with."""
    if item.name == "get_document":
        number = args["number"].upper()
        for prefix, code in DOCUMENT_PERMISSIONS:
            if number.startswith(prefix):
                return code, ""
        return None, NO_SUCH_DOCUMENT
    if item.name == "run_report":
        report, kind = menu_ports.reports.kind_of(args["report"])
        if report is None:
            return None, NO_SUCH_REPORT
        return REPORT_PERMISSIONS[kind], ""
    return item.permission, ""


def run_item(context, ai_ports, menu_ports, name, args):
    """One menu call, as the signed-in person through the assistant (origin Agent). Returns the envelope."""
    if context.origin != "Agent":
        raise ValueError("A menu item takes the assistant's context, with origin Agent")
    item = MENU.get(name) if isinstance(name, str) else None
    if item is None:
        return refused(UNKNOWN_ITEM, "validation")
    args = _checked_args(item, {} if args is None else args)
    if args is None:
        return refused(BAD_ARGUMENTS, "validation")
    if item.needs_records and not ai_ports.settings.get(context.company_id).read_company_records:
        return refused(RECORDS_OFF)
    permission, refusal = _permission(item, args, menu_ports)
    if refusal:
        return refused(refusal, "not_found")
    project = None
    if item.job_input and args.get(item.job_input):
        project = menu_ports.jobs.project_of(context, args[item.job_input])
        if project is None:
            return refused(NO_SUCH_JOB, "not_found")
    # Job scope (MR3): a project-scoped code with a job is checked with that job; without one, a person whose scope is
    # Assigned sees only the rows of their own jobs. Any other code is checked whole, before anything is read.
    by_row = permission in PROJECT_SCOPED_CODES and project is None and not gate.allowed(context, permission)
    if not by_row:
        refusal = gate.refusal_for(context, permission, project, record_type="ai_menu")
        if refusal:
            return refused(refusal)
    if item.money and not menu_ports.money.can_see_money(context):
        return refused(MONEY_HIDDEN)                       # before the query runs; nothing is partly shown
    if item.name == "pick_report":                         # no figures: the report and its settings (G4)
        report, kind = menu_ports.reports.kind_of(args["report"])
        if report is None:
            return refused(NO_SUCH_REPORT, "not_found")
        settings = {k: v for k, v in args.items() if k != "report"}
        return {"ok": True, "result": {"item": item.name, "rows": [{"report": report, "kind": kind, **settings}],
                                       "more": 0, "run_here": True}}
    rows = getattr(menu_ports, item.port).read(context, args)
    if item.name == "get_document" and not rows:
        return refused(NO_SUCH_DOCUMENT, "not_found")
    if by_row:
        visible = [r for r in rows if r.get("_project_id") is not None
                   and gate.allowed(context, permission, r["_project_id"])]
        if not visible:                                    # nothing of theirs: the sentence they would see
            first = next((r["_project_id"] for r in rows if r.get("_project_id") is not None), None)
            refusal = gate.refusal_for(context, permission, first, record_type="ai_menu")
            if refusal:
                return refused(refusal)
        scope_code = permission if len(visible) < len(rows) else None
        rows = visible
    else:
        scope_code = None
    if item.name in OWN_JOBS_ITEMS and gate.assigned_jobs_only(context):
        rows, refusal, limited = _own_jobs(context, item, rows)
        if refusal:
            return refused(refusal)
        scope_code = gate.JOB_VIEW if limited else scope_code
    removal = ALWAYS_REMOVED | {str(n).casefold() for n in menu_ports.removal_added}
    shaped = [_shape(item, row, removal) for row in rows]
    result = {"item": item.name, "rows": shaped[:ROW_LIMIT], "more": max(0, len(shaped) - ROW_LIMIT)}
    if result["more"]:
        result["note"] = f"and {result['more']} more"
    result["count"] = {"shown": len(result["rows"]), "not_shown": result["more"], "all": len(shaped)}
    if item.name in TOTALLED_ITEMS:
        result["totals"] = totals(item, rows, removal)
    if item.name == "run_report":
        result["report"] = menu_ports.reports.kind_of(args["report"])[0]
        result["settings"] = {k: v for k, v in args.items() if k != "report"}
    hidden = set().union(*(row.get(AMOUNT_HIDDEN, ()) for row in rows))
    if hidden:                                         # a split row's part had no figure (build prompt 27, P2-3)
        result["amounts_note"] = AMOUNTS_NOTE
        labels = {name: TOTAL_SHOWN for name in result.get("totals", {}) if name in hidden}
        if labels:                                     # build prompt 28 item 3: not the whole total
            result["total_labels"] = labels
    if scope_code is not None:                         # job scope took rows away (build prompt 22, Part C)
        result["scope"] = scope_note(context, menu_ports, scope_code)
        result["hidden_by_scope"] = True               # never how many, nor their amounts
    return {"ok": True, "result": result}


def job_scope(context, menu_ports):
    """The person's job scope now (build prompt 23): None when they are not limited to assigned jobs, else their scope
    note. The chat clears its earlier look-up results when this changes between questions."""
    return scope_note(context, menu_ports, gate.JOB_VIEW) if gate.assigned_jobs_only(context) else None


def scope_note(context, menu_ports, code):
    """"Your jobs only: J-1001, ..." for the jobs this person may see with `code`, from the jobs port."""
    numbers = [str(row.get("job_number")) for row in menu_ports.jobs.read(context, {})
               if row.get("_project_id") is not None and gate.allowed(context, code, row["_project_id"])]
    return SCOPE_PREFIX + (", ".join(numbers) if numbers else "none")


def totals(item, rows, removal=ALWAYS_REMOVED):
    """The app's own totals (build prompt 22, Part A): for each money field of a row, the sum over exactly the rows
    the person may see (after job scope, every one of them, including any past the 50 shown), as a decimal string.
    The model is told to use these, never to add up figures itself."""
    found = {}
    for name in item.money:
        if name not in item.outputs or is_removed(name, removal):
            continue
        values = [row[name] for row in rows if isinstance(row.get(name), int) and not isinstance(row[name], bool)]
        if values:
            found[name] = money_text(sum(values))
    return found


def _own_jobs(context, item, rows):
    """Build prompt 20 (owner 12/02 11:15 PM, "Only their jobs"): for a person limited to assigned jobs, the open
    bills, open invoices and PO lists and get_document keep only rows on that person's jobs. A row with no job
    (overhead bill, invoice with no job, stock PO) is hidden. A row split across jobs (`_jobs`: one part per job, each
    with its own amounts) is kept when any part is on one of their jobs, showing only those parts: their jobs, the sum
    of their parts' amounts (not the whole total) and, for a document, only their lines. When one of their parts has
    no figure for a money field, that field is left out of the row and of the app's totals, and the result carries
    AMOUNTS_NOTE (build prompt 27, P2-3: fail closed, never the whole figure); that field's total is labelled
    TOTAL_SHOWN in `total_labels` (build prompt 28). get_document for a document
    on no job of theirs is refused with the job-scope sentence. Returns (rows, refusal, whether anything was taken
    away: a row hidden or a split row cut to their parts)."""
    def mine(project_id):
        return project_id is not None and gate.allowed(context, gate.JOB_VIEW, project_id)

    kept, limited = [], False
    for row in rows:
        parts = row.get("_jobs")
        if parts:
            own = [part for part in parts if mine(part.get("_project_id"))]
            limited = limited or len(own) < len(parts)
            if not own:
                continue
            row = dict(row, job=", ".join(str(part.get("job", "")) for part in own))
            for name in item.money:                    # fail closed (build prompt 27, P2-3): never the whole figure
                if name not in row and not any(name in part for part in own):
                    continue
                values = [part.get(name) for part in own]
                if all(isinstance(value, int) and not isinstance(value, bool) for value in values):
                    row[name] = sum(values)
                else:                                  # a part without the figure: not shown, not in the totals
                    row.pop(name, None)
                    row[AMOUNT_HIDDEN] = row.get(AMOUNT_HIDDEN, frozenset()) | {name}
            if isinstance(row.get("lines"), list):
                row["lines"] = [line for line in row["lines"] if mine(line.get("_project_id"))]
        elif not mine(row.get("_project_id")):
            limited = True
            continue
        kept.append(row)
    if item.name == "get_document" and not kept:
        row = rows[0]
        first = row.get("_project_id") or next((p.get("_project_id") for p in row.get("_jobs") or ()), None)
        return [], gate.refusal_for(context, gate.JOB_VIEW, first, record_type="ai_menu") or NO_SUCH_DOCUMENT, True
    return kept, "", limited


def _shape(item, row, removal, line=False):
    allowed = item.line_outputs if line else item.outputs
    out = {}
    for name in allowed:
        if name not in row or is_removed(name, removal):
            continue
        value = row[name]
        if name == "lines" and not line:
            out[name] = [_shape(item, r, removal, line=True) for r in (value or [])][:ROW_LIMIT]
        elif name in item.money:
            out[name] = money_text(value)
        elif name in item.dates:
            out[name] = date_text(value)
        else:
            out[name] = scrub(value)
    return out


def is_removed(name, removal=ALWAYS_REMOVED):
    """The removal list (O15) by field name, and internal ids: keys starting "_" or ending "_id" never leave."""
    folded = name.casefold()
    return (folded in removal or any(word in folded for word in REMOVED_WORDS) or folded.startswith("_")
            or folded.endswith("_id"))


def money_text(cents):
    """Integer cents as a decimal string, minus sign for negative ("-1234.50"); None stays None."""
    if cents is None:
        return None
    if isinstance(cents, bool) or not isinstance(cents, int):
        raise TypeError("Money is integer cents")
    sign = "-" if cents < 0 else ""
    return f"{sign}{abs(cents) // 100}.{abs(cents) % 100:02d}"


def date_text(value):
    """'YYYY-MM-DD', or None when the value is not a date."""
    return value[:10] if isinstance(value, str) and _DATE.match(value) else None


def scrub(value):
    """Text with anything that looks like a tax ID, bank or card number replaced, whatever field it came in."""
    if isinstance(value, str):
        return _LOOKS_SECRET.sub(REMOVED, value)
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    return scrub(str(value))
