"""The early sample-company builder (Lane B). Records are made only through modules/services/ as the sample user the
mockup history names. No sqlite3, no SQL (tests/test_sample_company_static.py). Same `as_of`, same records.
"""
import csv
import dataclasses
import io
import secrets
from datetime import date, datetime, timedelta
from types import MappingProxyType

from modules.sample_company import data_files, dates, survey
from modules.services import accounts, auth, companies, contacts, ledger, periods, users
from modules.services.context import ServiceContext

# The history actors' titles (ui/users.js) to the starter roles the services seed.
# The mockups' Master (Dana Reyes, Controller) is an ordinary sample Admin here: the Master is whoever is typed at load time
# (owner 12/03 22:10).
ROLE_FOR_TITLE = {"Controller": "Admin", "Accounts payable": "AP Clerk", "Accounts receivable": "AR Clerk",
                  "Project manager": "Project Manager", "Sales manager": "Sales", "Sales rep": "Sales",
                  "Superintendent": "Foreman"}
MANUAL_SOURCES = ("Manual", "Adjustment", "Depreciation", "Loan")   # the mockup sources a manual entry can carry
OPENING_REFERENCE = "OPENING"
PLACEHOLDER_NAMES = {"AR": "Opening balance (unassigned customer)", "AP": "Opening balance (unassigned vendor)"}
CREATOR_OF_MASTER_DATA = {"customers": "sam", "vendors": "lena"}
# The ledger's "Dana Reyes (Master)" label (ledger_people 'mark') is the merged Dana Reyes, an Admin; the Master is whoever
# installs the sample and posted none of the history (owner 20:20).
LEDGER_MASTER_LABEL = ("mark", "dana")


class BuildError(Exception):
    """The builder cannot continue (a service refused, or the data and the services disagree)."""


@dataclasses.dataclass
class BuildResult:
    as_of: date
    companies: dict = dataclasses.field(default_factory=dict)       # mockup code -> {"company_id", "company_code"}
    users: dict = dataclasses.field(default_factory=dict)           # key -> user_id
    counts: dict = dataclasses.field(default_factory=dict)          # company code -> {record type: count}
    code_mismatches: list = dataclasses.field(default_factory=list)  # mockup code vs the code the service assigned
    id_map: dict = dataclasses.field(default_factory=dict)          # mockup id -> built id, for those that differ
    skipped_entries: list = dataclasses.field(default_factory=list)  # mockup JE numbers not built, with the reason
    built_entries: dict = dataclasses.field(default_factory=dict)   # mockup JE number -> entry_id
    placeholder_contacts: list = dataclasses.field(default_factory=list)  # the two labelled contacts the opening entry names
    opening_entry_id: int = None                                    # the WSB "Opening balances" entry

    def count(self, company, kind, n=1):
        self.counts.setdefault(company, {})
        self.counts[company][kind] = self.counts[company].get(kind, 0) + n


def _unknown_password():
    """A password nobody is told: random from `secrets`, used once for the user's hash and then dropped. It is never
    shown, written or logged. Sign-in stays off in practice; the Master sets a real one on the normal screen to train
    someone in that role.

    TODO(2.9): when the schema has the sign-in-off flag, create the user with the flag and no password, and delete this.
    """
    return secrets.token_urlsafe(32)


def _split_name(name):
    first, _, last = name.partition(" ")
    return first, last or first


def _username_for(person):
    if person.get("username"):
        return person["username"]
    first, last = _split_name(person["name"])
    return (first[0] + last.replace(" ", "")).lower()


# A demo-bar role (ui/co-data.js grant texts and the Master) to the starter role it gives (owner 12/04 20:45 and 21:22).
# The demo-bar Master is a sample Admin: the installed Master is the only Master. "Operations" is General Manager until
# patch 14 or the role review decides on an Operations role.
DEMO_BAR_ROLES = MappingProxyType({
    "Master": "Admin", "Admin": "Admin", "Controller": "Controller", "Accountant": "Accountant",
    "Operations": "General Manager", "Sales rep": "Sales", "Sales manager": "Sales", "Accounts payable": "AP Clerk",
    "Accounts receivable": "AR Clerk", "Project manager": "Project Manager"})
# The demo-bar levels: "View only" gives Viewer whatever the role; "Standard" and "Manager" give the plain role.
VIEW_ONLY_LEVEL = "View only"
PLAIN_LEVELS = ("Standard", "Manager")


def roles_for_demo_bar(text):
    """The starter roles, in order and once each, for one demo-bar role text: 'Admin + Controller', 'Operations ·
    Manager + Sales rep · Manager + Accountant · View only', 'Accountant, Sales rep, Operations · View only'. A role or
    level with no starter role stops the build with an error naming it (never a fallback)."""
    roles = []
    for part in text.replace(",", "+").split("+"):
        name, _, level = (s.strip() for s in part.partition("·"))
        if name not in DEMO_BAR_ROLES:
            raise BuildError(f"The demo-bar role {name!r} (in {text!r}) has no starter role")
        if level == VIEW_ONLY_LEVEL:
            role = "Viewer"
        elif level in PLAIN_LEVELS or not level:
            role = DEMO_BAR_ROLES[name]
        else:
            raise BuildError(f"The demo-bar level {level!r} (in {text!r}) has no starter role")
        if role not in roles:
            roles.append(role)
    return roles


# --- the builder -----------------------------------------------------------------------------------------------------

class Builder:
    def __init__(self, as_of, master_session, *, name_suffix="", codes=None, progress=None):
        if not isinstance(as_of, date) or isinstance(as_of, datetime):
            raise BuildError("as_of must be a date")
        self.as_of = as_of
        self.master = master_session
        self.suffix = name_suffix
        self.codes = codes or {}
        self.progress = progress or (lambda step, total, text: None)
        self.result = BuildResult(as_of=as_of)
        self.people = self._people()
        self.contexts = {}
        self.accounts_by_code = {}
        self.supplements = data_files.load("builder_supplements")

    # -- the people -----------------------------------------------------------------------------------------------
    def _people(self):
        """One entry per user. A ui/co-data.js persona and a ledger actor (ui/users.js, ui/sl-lists.js) with the same
        user name are one person (owner 20:20): the persona's entry keeps its grants and gains the actor's title, and the
        actor's 'h:' key becomes an alias of it, so every posting keeps its user. Any other shared user name is refused."""
        people, by_username, self.aliases = {}, {}, {}
        for person in data_files.load("people"):
            username = _username_for(person)
            persona = person["source"] == "ui/co-data.js"
            key = ("p:" if persona else "h:") + person["key"]   # h:dana is Dana Reyes, the ledger's 'dana'
            first = by_username.get(username)
            if first is None:
                by_username[username] = key
                people[key] = dict(person, username=username, merged=False)
            elif first.startswith("p:") and not persona:
                people[first].update(title=person["title"], merged=True)
                self.aliases[key] = first
            else:
                raise BuildError(f"{first} and {key} would share the user name {username!r}")
        master_label, actor = LEDGER_MASTER_LABEL
        if "h:" + actor in by_username.values() or "h:" + actor in self.aliases:
            self.aliases["h:" + master_label] = self.aliases.get("h:" + actor, "h:" + actor)
        return people

    def _key(self, key):
        return self.aliases.get(key, key)

    def _at(self, day, hour=9):
        return dates.iso_utc(datetime.combine(dates.shift_date(day, self.as_of), datetime.min.time()).replace(hour=hour))

    def _session_for(self, key):
        user_id = self.result.users[key]
        person = self.people[key]
        return auth.Session(user_id=user_id, username=person["username"], first_name=_split_name(person["name"])[0],
                            is_master=False, legacy_role=None, must_change_password=False,
                            master_db_path=self.master.master_db_path)

    def _context(self, key, company_code, when):
        """The person's context in the company. `today` is the business day the mockup history gives (shifted); `now`
        stays the real clock, so audit and creation times are never backdated (owner 12/04 00:22)."""
        key = self._key(key)
        sessions_key = (key, company_code)
        if sessions_key not in self.contexts:
            company_id = self.result.companies[company_code]["company_id"]
            self.contexts[sessions_key] = companies.open_company(self._session_for(key), company_id)
        base = self.contexts[sessions_key]
        return dataclasses.replace(base, today=dates.iso_utc(when)[:10])

    # -- steps ------------------------------------------------------------------------------------------------------
    def create_users(self):
        for key, person in self.people.items():
            first, last = _split_name(person["name"])
            user_id = users.create_user(self.master, person["username"], _unknown_password(), first, last,
                                        f"{person['username']}@westline.example")
            self.result.users[key] = user_id
        for alias, key in self.aliases.items():             # a merged ledger actor answers to the same user
            self.result.users[alias] = self.result.users[key]

    def chart_csv(self):
        supp = self.supplements
        rows = list(data_files.load("accounts")) + supp["added_accounts"]
        out = io.StringIO()
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["account_number", "name", "parent_number", "account_type", "subtype", "normal_balance",
                         "control_type", "is_postable", "system_role"])
        parents = supp["parents"]
        by_role = {no: role for no, role in supp["system_roles"].items()}
        for a in rows:
            normal = "D" if a["type"] in ("Asset", "Expense") else "C"
            if a["no"] in supp["credit_normal_assets"]:
                normal = "C"
            writer.writerow([a["no"], a["name"], parents.get(a["no"], ""), a["type"], "", normal, a.get("ctl") or "",
                             0 if a.get("header") else 1, by_role.get(a["no"], "")])
        return out.getvalue()

    def create_companies(self):
        mock = data_files.load("companies")
        first_year = dates.shift_date(date(2026, 9, 30), self.as_of).year
        parent_id = None
        cara = self.result.users["p:cara"]
        for company in mock:
            code = self.codes.get(company["code"], company["code"])
            kwargs = dict(legal_name=company["name"] + self.suffix, first_fiscal_year=first_year, code=code,
                          admin_user_id=cara)
            if company["parent"] is None:
                kwargs["chart_csv"] = self.chart_csv()
            else:
                kwargs["parent_company_id"] = parent_id
            made = companies.create_company(self.master, **kwargs)
            self.result.companies[company["code"]] = {"company_id": made["company_id"],
                                                      "company_code": made["company_code"]}
            if company["parent"] is None:
                parent_id = made["company_id"]
            self.result.counts[made["company_code"]] = {"users": 1}      # Cara Singh, the Admin named at creation

    def grant_access(self):
        mock_codes = [c["code"] for c in data_files.load("companies")]      # file order, never set order
        for key, person in self.people.items():
            if key == "p:cara":
                continue                                    # Admin of all three through create_company
            grants = {}
            if key.startswith("p:"):                        # every co-data persona: its demo-bar roles (owner 21:22)
                if person["master_in_mockup"]:              # the demo bar shows "<name>, Master" in every company
                    grants = {c: roles_for_demo_bar("Master") for c in mock_codes}
                else:
                    grants = {c: roles_for_demo_bar(r) for c, r in person["grants"].items() if c in mock_codes}
            else:
                role = ROLE_FOR_TITLE.get(person["title"])
                if role:
                    grants = {"WSB": [role]}
            for mock_code, roles in grants.items():
                company_id = self.result.companies[mock_code]["company_id"]
                user_id = self.result.users[key]
                # grant_access makes the Grant row with the first role (set_role needs that row to exist already);
                # add_role gives the rest
                users.grant_access(self.master, user_id, company_id, roles[0])
                for role in roles[1:]:
                    users.add_role(self.master, user_id, company_id, role)
                self.result.count(self.result.companies[mock_code]["company_code"], "users")

    def open_wsb(self, key, when):
        return self._context(key, "WSB", when)

    def create_master_data(self):
        wsb_code = self.result.companies["WSB"]["company_code"]
        at = datetime.combine(dates.shift_date(date(2026, 9, 1), self.as_of), datetime.min.time()).replace(hour=9)
        ctx = self.open_wsb("h:" + CREATOR_OF_MASTER_DATA["customers"], at)
        for c in sorted(data_files.load("customers"), key=lambda c: int(c["code"][2:])):
            contact_id = contacts.create_contact(ctx, c["name"], is_customer=True, email=c.get("email"),
                                                 phone=c.get("phone"), address=c.get("bill"))
            self._check_code(contacts_code(ctx, contact_id, "customer"), c["code"])
            self.result.count(wsb_code, "customers")
        ctx = self.open_wsb("h:" + CREATOR_OF_MASTER_DATA["vendors"], at)
        for v in sorted(data_files.load("vendors"), key=lambda v: int(v["code"][3:])):
            name = v["Vendor"].split(" | ")[0]
            contact_id = contacts.create_contact(ctx, name, is_vendor=True)
            self._check_code(contacts_code(ctx, contact_id, "vendor", name), v["code"])
            self.result.count(wsb_code, "vendors")

    def _check_code(self, got, wanted):
        if got != wanted:
            self.result.code_mismatches.append({"mockup": wanted, "assigned": got})
            self.result.id_map[wanted] = got

    def post_opening_balances(self):
        """One "Opening balances" entry per company that has opening balances (today only WSB), posted by Dana Reyes
        through the ledger service, balanced against Opening balance equity. Dated the day before the earliest built
        entry's month, shifted like every other date, and posted before any period closes (owner 12/04 00:22)."""
        mock = [(o["account"], o["cents"]) for o in data_files.load("opening_balances") if o["cents"]]
        if not mock:
            return
        first = min(dates.parse_date(e["date"]) for e in data_files.load("journal_entries")
                    if e["source"] in MANUAL_SOURCES)
        day = dates.shift_date(first.replace(day=1) - timedelta(days=1), self.as_of)
        ctx = self.open_wsb("h:dana", datetime.combine(day, datetime.min.time()).replace(hour=9))
        self._load_accounts(ctx)
        plug_code = next(code for code, role in self.supplements["system_roles"].items()
                         if role == "opening_balance_equity")
        # The ledger requires a manual line to Accounts receivable or payable to name a customer or vendor. The data gives no
        # opening balance per customer or vendor (and the open invoices and bills do not add up to the GL: tie gaps), so
        # each of those two lines names one labelled placeholder contact. No amount is split or changed (OWNER? item).
        placeholder = {}
        for control, flag in (("AR", "is_customer"), ("AP", "is_vendor")):
            name = PLACEHOLDER_NAMES[control]
            placeholder[control] = contacts.create_contact(ctx, name, **{flag: True})
            self.result.placeholder_contacts.append(name)
        control_of = {a["code"]: a["control_type"] for a in accounts.list_accounts(ctx)}
        lines = [{"account_id": self.accounts_by_code[no], "debit_cents": max(c, 0), "credit_cents": max(-c, 0),
                  "memo": None, "external_ref": None, "contact_id": placeholder.get(control_of.get(no))}
                 for no, c in mock]
        difference = sum(ln["debit_cents"] - ln["credit_cents"] for ln in lines)
        if difference:                                       # the mockup's list balances by itself; the plug is for a list that does not
            lines.append({"account_id": self.accounts_by_code[plug_code], "debit_cents": max(-difference, 0),
                          "credit_cents": max(difference, 0), "memo": None, "external_ref": None})
        entry_id = ledger.create_entry(ctx, entry_date=day.isoformat(), lines=lines, description="Opening balances",
                                       reference=OPENING_REFERENCE, source="Manual")
        ledger.post_journal_entry(ctx, entry_id, confirm=True, acknowledge_date_warnings=True)
        self.result.opening_entry_id = entry_id
        self.result.count(self.result.companies["WSB"]["company_code"], "opening_entries")

    def _load_accounts(self, ctx):
        if not self.accounts_by_code:
            self.accounts_by_code = {a["code"]: a["account_id"] for a in accounts.list_accounts(ctx)}

    def close_periods(self):
        ctx = self.open_wsb("h:dana", datetime.combine(dates.shift_date(date(2026, 10, 1), self.as_of),
                                                       datetime.min.time()).replace(hour=9))
        wanted = [dates.shift_date(dates.parse_date(p["end"]), self.as_of) for p in data_files.load("periods")
                  if p["status"] == "Closed"]
        for end in wanted:
            period = next(p for p in periods.list_periods(ctx) if p["start_date"] <= end.isoformat() <= p["end_date"])
            if not period["is_closed"]:
                periods.close_period(ctx, period["period_id"], acknowledge_warnings=True)
                self.result.count(self.result.companies["WSB"]["company_code"], "periods_closed")

    def post_entries(self):
        wsb_code = self.result.companies["WSB"]["company_code"]
        entries = sorted(data_files.load("journal_entries"),
                         key=lambda e: (dates.parse_time(e["posted_at"]), e["no"]))
        keep, skipped = [], []
        for e in entries:
            if e["source"] in MANUAL_SOURCES:
                keep.append(e)
            else:
                skipped.append({"no": e["no"], "source": e["source"],
                                "waits_for": "the " + e["source"].lower() + " service (the entry is made by a document)"})
        self.result.skipped_entries = skipped
        for e in keep:
            when = dates.shift_time(dates.parse_time(e["posted_at"]), self.as_of)
            ctx = self.open_wsb("h:" + e["posted"], when)
            self._load_accounts(ctx)
            lines = [{"account_id": self.accounts_by_code[ln[0]], "debit_cents": ln[1], "credit_cents": ln[2],
                      "memo": ln[4] or None, "external_ref": ln[3] or None} for ln in e["lines"]]
            entry_date = dates.shift_date(dates.parse_date(e["date"]), self.as_of).isoformat()
            entry_id = ledger.create_entry(ctx, entry_date=entry_date, lines=lines, description=e["memo"],
                                           reference=e["no"], source="Adjustment" if e["source"] == "Adjustment" else "Manual")
            ledger.post_journal_entry(ctx, entry_id, confirm=True, acknowledge_date_warnings=True)
            self.result.built_entries[e["no"]] = entry_id
            self.result.count(wsb_code, "journal_entries")

    def summarize(self):
        """Accounts in each company's chart, counted through the accounts service as the Master."""
        for company in self.result.companies.values():
            ctx = companies.open_company(self.master, company["company_id"])
            self.result.counts[company["company_code"]]["accounts"] = len(accounts.list_accounts(ctx))

    def build(self):
        steps = [("users", self.create_users), ("companies", self.create_companies), ("access", self.grant_access),
                 ("customers and vendors", self.create_master_data), ("opening balances", self.post_opening_balances),
                 ("period closes", self.close_periods),
                 ("journal entries", self.post_entries),
                 ("counts", self.summarize)]
        for number, (label, step) in enumerate(steps, start=1):
            self.progress(number, len(steps), label)
            step()
        self.progress(len(steps), len(steps), "done")
        return self.result


def contacts_code(ctx, contact_id, kind, name=None):
    """The code the service assigned (read through the service's own list, not SQL)."""
    if kind == "customer":
        return next(c["customer_code"] for c in contacts.list_customers(ctx) if c["contact_id"] == contact_id)
    found = [m for m in contacts.find_duplicates(ctx, name) if m["contact_id"] == contact_id]
    return found[0]["vendor_code"]


def build(as_of, master_session, **options):
    """Build the three Westline companies. Returns a BuildResult."""
    return Builder(as_of, master_session, **options).build()


def survey_table():
    return survey.SURVEY
