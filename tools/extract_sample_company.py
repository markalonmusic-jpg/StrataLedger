"""Extract the mockup sample data into modules/sample_company/data/ (read-only on the mockups).

Run from the repo root:
    python tools/extract_sample_company.py [--mockups FOLDER (default: ~/StrataLedger_mockups)] [--check]

It reads ui/co-data.js, ui/rb-data.js, ui/users.js, ui/sl-lists.js, the pages/*.js data blobs and the tables inline in
the mockup pages, and writes one JSON file per record type. Ids, names, amounts and dates are the mockups' own
(dates stay as the mockup's MM/DD/YYYY text; the month shift happens at build time). Nothing is edited to force a
tie. `--check` re-runs the extraction in memory and fails if the files on disk differ (a stale-data guard).

Also writes data/_coverage.json (every record type found, count, source files) and data/_tie_check.json (the
trial-balance tie check, with every gap). Standard library only.
"""
import argparse
import html.parser
import json
import os
import re
import sys

DEFAULT_MOCKUPS = os.path.join(os.path.expanduser("~"), "StrataLedger_mockups")
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "modules", "sample_company", "data")
MOCKUP_TODAY = "11/12/2026"


# --- reading files -----------------------------------------------------------------------------------------

def read_text(path):
    raw = open(path, "rb").read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")      # co-data.js holds a few single-byte middle dots


# --- a small JavaScript-literal parser (objects, arrays, strings, numbers, comments, trailing commas) --------------

class JsLiteral:
    def __init__(self, text, pos=0):
        self.s, self.i = text, pos

    def _skip(self):
        s = self.s
        while self.i < len(s):
            if s[self.i] in " \t\r\n":
                self.i += 1
            elif s.startswith("/*", self.i):
                self.i = s.index("*/", self.i) + 2
            elif s.startswith("//", self.i):
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            else:
                break

    def value(self):
        self._skip()
        c = self.s[self.i]
        if c == "{":
            return self._object()
        if c == "[":
            return self._array()
        if c in "'\"":
            return self._string()
        m = re.compile(r"-?\d+(\.\d+)?([eE][+-]?\d+)?").match(self.s, self.i)
        if m:
            self.i = m.end()
            return float(m.group()) if ("." in m.group() or "e" in m.group().lower()) else int(m.group())
        for word, val in (("true", True), ("false", False), ("null", None), ("undefined", None)):
            if self.s.startswith(word, self.i):
                self.i += len(word)
                return val
        raise ValueError(f"unexpected {self.s[self.i:self.i + 30]!r} at {self.i}")

    def _string(self):
        q = self.s[self.i]
        self.i += 1
        out = []
        while True:
            c = self.s[self.i]
            if c == "\\":
                n = self.s[self.i + 1]
                if n == "u":
                    out.append(chr(int(self.s[self.i + 2:self.i + 6], 16)))
                    self.i += 6
                    continue
                out.append({"n": "\n", "t": "\t", "r": "\r"}.get(n, n))
                self.i += 2
            elif c == q:
                self.i += 1
                return "".join(out)
            else:
                out.append(c)
                self.i += 1

    def _array(self):
        self.i += 1
        out = []
        while True:
            self._skip()
            if self.s[self.i] == "]":
                self.i += 1
                return out
            out.append(self.value())
            self._skip()
            if self.s[self.i] == ",":
                self.i += 1

    def _object(self):
        self.i += 1
        out = {}
        while True:
            self._skip()
            if self.s[self.i] == "}":
                self.i += 1
                return out
            c = self.s[self.i]
            if c in "'\"":
                key = self._string()
            else:
                m = re.compile(r"[A-Za-z_$][\w$]*").match(self.s, self.i)
                key = m.group()
                self.i = m.end()
            self._skip()
            assert self.s[self.i] == ":", f"expected ':' after {key}"
            self.i += 1
            out[key] = self.value()
            self._skip()
            if self.s[self.i] == ",":
                self.i += 1


def literal_after(text, marker, occurrence=0):
    """The JS literal that follows `marker` (for example 'var D=' or 'window.SL_CUSTDATA=')."""
    pos = -1
    for _ in range(occurrence + 1):
        pos = text.index(marker, pos + 1)
    return JsLiteral(text, pos + len(marker)).value()


# --- reading tables out of the mockup pages --------------------------------------------------------------------

class _Tables(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self._t, self._row, self._cell, self._skip = [], None, None, None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self._t = {"id": a.get("id"), "head": [], "rows": []}
        elif self._t is None:
            return
        elif tag == "tr":
            self._row = {"attrs": {k: v for k, v in a.items() if k.startswith("data-") or k == "class"}, "cells": [],
                         "th": False}
        elif tag in ("td", "th") and self._row is not None:
            self._cell = {"parts": [], "cls": a.get("class", ""), "th": tag == "th"}
            if tag == "th":
                self._row["th"] = True
        elif tag in ("div", "button") and self._cell is not None and ("rmenu" in a.get("class", "") or tag == "button"):
            self._skip += 1                      # action menus and buttons are not data
        elif tag == "input" and self._cell is not None:
            pass

    def handle_endtag(self, tag):
        if self._t is None:
            return
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row["cells"].append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row["th"]:
                self._t["head"] = [" ".join(c["parts"]).strip() for c in self._row["cells"]]
            else:
                self._t["rows"].append(self._row)
            self._row = None
        elif tag == "table":
            self.tables.append(self._t)
            self._t = None
        elif tag in ("div", "button") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._cell is not None and not self._skip and data.strip():
            self._cell["parts"].append(" ".join(data.split()))


def html_tables(path):
    p = _Tables()
    p.feed(read_text(path))
    return p.tables


def table_records(table, drop=("Action", "")):
    """Rows of one table as {header: text} dicts; the action column and checkbox-only cells are dropped."""
    head = [re.sub(r"^\s*", "", h) for h in table["head"]]
    out = []
    for row in table["rows"]:
        if "tot" in row["attrs"].get("class", "").split():
            continue
        rec = {}
        for name, cell in zip(head, row["cells"]):
            if name in drop or "actc" in cell["cls"].split():
                continue
            rec[name] = " | ".join(cell["parts"]) if cell["parts"] else ""
        if any(rec.values()):
            for k, v in row["attrs"].items():
                if k in ("data-status", "data-amt", "data-href"):
                    rec["_" + k[5:]] = v
            out.append(rec)
    return out


# --- the extraction ---------------------------------------------------------------------------------------------

# Owner answer 12/03 22:10: a company code has no hyphen, so Westline Arizona LLC is WSBAZ. The mockups still say
# WSB-AZ until patch 14 renames it there; this one rename is applied on the way in and is removed when they agree.
CODE_FIXES = {"WSB-AZ": "WSBAZ"}


def fix_code(code):
    return CODE_FIXES.get(code, code)


def extract(mock):
    ui, pages = os.path.join(mock, "ui"), os.path.join(mock, "pages")
    data, sources = {}, {}

    # companies and the sample people (ui/co-data.js)
    co = read_text(os.path.join(ui, "co-data.js"))
    top = literal_after(co, "var TOP=")
    companies = [dict(code=t["c"], name=t["n"], parent=None) for t in top if t["c"] == "WSB"]
    for m in re.finditer(r"list\.push\((\{code:'(WSB-AZ|WEQ)'.*?\})\);", co):
        o = JsLiteral(m.group(1)).value()
        companies.append(dict(code=fix_code(o["code"]), name=o["name"], parent=o["parent"]))
    data["companies"] = companies
    sources["companies"] = ["ui/co-data.js"]
    personas = literal_after(co, "var P=")
    people, by_name = {}, {}
    for key, p in personas.items():
        if p["name"] in by_name:                             # the 'one' persona is Ana Ruiz again: one person
            by_name[p["name"]]["aliases"].append(key)
            continue
        people[key] = dict(key=key, name=p["name"], username=p["user"], source="ui/co-data.js", aliases=[],
                           master_in_mockup=bool(p.get("master")),
                           grants={fix_code(c): r for c, r in p.get("grants", {}).items()}, role=p.get("role"), title=None)
        by_name[p["name"]] = people[key]
    # people who made the history (ui/users.js U, ui/sl-lists.js PEOPLE, the ledger's own people list)
    users_js = read_text(os.path.join(ui, "users.js"))
    for key, (name, title) in literal_after(users_js, "var U=").items():
        if key == "mark":
            continue                                         # the mockups' Master; the real Master stays the Master
        people.setdefault("hist:" + key, dict(key=key, name=name, username=None, source="ui/users.js", master_in_mockup=False,
                                              aliases=[], grants={}, role=None, title=title))
    lists = read_text(os.path.join(ui, "sl-lists.js"))
    for key, (name, title) in literal_after(lists, "var PEOPLE=").items():
        people.setdefault("hist:" + key, dict(key=key, name=name, username=None, source="ui/sl-lists.js", master_in_mockup=False,
                                              aliases=[], grants={}, role=None, title=title))
    data["people"] = sorted(people.values(), key=lambda p: (p["source"] != "ui/co-data.js", p["key"]))
    sources["people"] = ["ui/co-data.js", "ui/users.js", "ui/sl-lists.js", "pages/trial-balance.js (people)"]

    # the ledger (pages/trial-balance.js, one copy of the blob; the other ledger pages repeat it)
    tb = read_text(os.path.join(pages, "trial-balance.js"))
    D = literal_after(tb, "var D=")
    data["accounts"] = D["accounts"]
    data["opening_balances"] = [dict(account=k, cents=v) for k, v in D["opening"].items()]
    data["journal_entries"] = D["entries"]
    data["periods"] = D["periods"]
    data["ledger_people"] = [dict(key=k, name=v) for k, v in D["people"].items()]
    sources["accounts"] = sources["opening_balances"] = sources["journal_entries"] = sources["periods"] = [
        "pages/trial-balance.js", "pages/journal-entries.js", "pages/gl-detail.js", "pages/je-new.1.js", "pages/g2-ledger.js (fixtures)"]
    sources["ledger_people"] = ["pages/trial-balance.js"]

    # customers and their invoices (pages/customer-data.js)
    cust = literal_after(read_text(os.path.join(pages, "customer-data.js")), "window.SL_CUSTDATA=")
    customers, invoices = [], []
    for code, c in cust.items():
        rec = {k: v for k, v in c.items() if k != "invs"}
        rec["code"] = code
        customers.append(rec)
        for inv in c["invs"] if isinstance(c.get("invs"), list) else []:
            invoices.append(dict(customer=code, invoice=inv[0], job=inv[1], date=inv[2], due=inv[3], total_cents=inv[4],
                                 open_cents=inv[5], status=inv[6], paid_cents=inv[7]))
    data["customers"], data["customer_invoices"] = customers, invoices
    sources["customers"] = sources["customer_invoices"] = ["pages/customer-data.js", "customers.html"]

    # vendors, payment terms, jobs: the mockup lists
    vend = table_records(html_tables(os.path.join(mock, "vendors.html"))[0])
    for v in vend:
        v["code"] = v.pop("Code").replace("\u00a0", " ").strip()
    data["vendors"] = vend
    sources["vendors"] = ["vendors.html"]
    data["payment_terms"] = table_records(html_tables(os.path.join(mock, "payment-terms.html"))[0])
    sources["payment_terms"] = ["payment-terms.html"]
    data["jobs"] = table_records(html_tables(os.path.join(mock, "jobs.html"))[0])
    sources["jobs"] = ["jobs.html", "pages/jobs.1.js"]

    # items, units, cost codes, dimensions
    inv_js = read_text(os.path.join(pages, "inventory.js"))
    mats = literal_after(inv_js, "var M=")
    data["items"] = [dict(code=m[0], description=m[1], vendor=m[2], vendor_sku=m[3], unit=m[4], cost_code=m[5],
                          unit_cost_cents=m[6], item_alias=m[7] if len(m) > 7 else "") for m in mats]
    sources["items"] = ["pages/inventory.js", "ui/sl-lists.js (MAT)"]
    data["units"] = [dict(unit=u) for u in literal_after(lists, "var UNITS=")]
    sources["units"] = ["ui/sl-lists.js"]
    cc_js = read_text(os.path.join(pages, "cost-codes.1.js"))
    data["cost_codes"] = literal_after(cc_js, 'var K="cc",DATA=')
    sources["cost_codes"] = ["pages/cost-codes.1.js", "ui/sl-lists.js (CC)"]
    dim_js = read_text(os.path.join(pages, "dimensions.1.js"))
    data["dimensions"] = literal_after(dim_js, 'var K="dim",DATA=')
    sources["dimensions"] = ["pages/dimensions.1.js"]
    return data, sources


def count_nodes(tree):
    return sum(1 + count_nodes(n.get("kids", [])) for n in tree)


def count_of(name, rows):
    return count_nodes(rows) if name in ("cost_codes", "dimensions") else len(rows)


def page_lists(mock):
    """Record types found only as list pages: one row per page, with its largest table's row count. Not extracted."""
    found = []
    for name in sorted(os.listdir(mock)):
        if not name.endswith(".html"):
            continue
        try:
            tables = html_tables(os.path.join(mock, name))
        except Exception:                                    # a page that does not parse is not a list page
            continue
        best = None
        for t in tables:
            recs = table_records(t)
            if len(recs) >= 3 and len(t["head"]) >= 3 and (best is None or len(recs) > best[0]):
                best = (len(recs), [h for h in t["head"] if h][:8])
        if best:
            found.append(dict(page=name, rows=best[0], columns=best[1]))
    return found


def stated_counts(mock):
    """Counts the mockup pages state in text, to compare with the rows they actually carry."""
    out = {}
    m = re.search(r"Showing (\d+) of (\d+) customers", read_text(os.path.join(mock, "customers.html")))
    out["customers"] = (int(m.group(1)), int(m.group(2))) if m else None
    m = re.search(r"All (\d+) open jobs", read_text(os.path.join(mock, "jobs.html")))
    out["jobs"] = int(m.group(1)) if m else None
    return out


# --- the tie check -----------------------------------------------------------------------------------------------

def tie_check(data):
    """Trial balance from the extracted ledger, at the 10/31 close and at the 11/12 demo today."""
    opening = {o["account"]: o["cents"] for o in data["opening_balances"]}
    names = {a["no"]: a["name"] for a in data["accounts"]}
    gaps, figures = [], {}

    def balances(through):
        b = {no: opening.get(no, 0) for no in names}
        for e in data["journal_entries"]:
            if _key(e["date"]) <= _key(through):
                for ln in e["lines"]:
                    b[ln[0]] = b.get(ln[0], 0) + ln[1] - ln[2]
        return b

    for label, through in (("10/31/2026", "10/31/2026"), ("11/12/2026", "11/12/2026")):
        b = balances(through)
        figures[label] = dict(sum_of_balances=sum(b.values()), accounts=b)
        if sum(b.values()) != 0:
            gaps.append(f"Trial balance at {label} does not sum to zero: {sum(b.values())} cents")
    for e in data["journal_entries"]:
        d = sum(ln[1] for ln in e["lines"])
        c = sum(ln[2] for ln in e["lines"])
        if d != c:
            gaps.append(f"{e['no']} is out of balance: debits {d} credits {c}")
        for ln in e["lines"]:
            if ln[0] not in names:
                gaps.append(f"{e['no']} posts to account {ln[0]}, which is not in the chart")
    unused = [no for no in opening if no not in names]
    if unused:
        gaps.append(f"Opening balances name accounts not in the chart: {unused}")
    checks = {}
    inv_1310 = figures["11/12/2026"]["accounts"]["1310"]
    checks["GL 1310 Inventory at 11/12/2026"] = dict(expected=21485000, got=inv_1310, ok=inv_1310 == 21485000)
    b1031 = figures["10/31/2026"]["accounts"]
    checks["GL 1310 Inventory at 10/31/2026"] = dict(expected=21485000, got=b1031["1310"], ok=b1031["1310"] == 21485000)
    checks["GL 1200 underbilling at 10/31/2026 (WIP, JE-000407)"] = dict(expected=6577500, got=b1031["1200"],
                                                                         ok=b1031["1200"] == 6577500)
    checks["GL 2400 overbilling at 10/31/2026 (WIP, JE-000407)"] = dict(expected=-8431000, got=b1031["2400"],
                                                                        ok=b1031["2400"] == -8431000)
    for name, c in checks.items():
        if not c["ok"]:
            gaps.append(f"{name}: the mockup text says {c['expected']} cents, the extracted ledger gives {c['got']}")
    # the WIP entry on its own: the lines it posts to 1200 and 2400
    wip = [e for e in data["journal_entries"] if e["no"] == "JE-000407"][0]
    under = sum(ln[1] - ln[2] for ln in wip["lines"] if ln[0] == "1200")
    over = sum(ln[1] - ln[2] for ln in wip["lines"] if ln[0] == "2400")
    checks["JE-000407 change to 1200"] = dict(got=under)
    checks["JE-000407 change to 2400"] = dict(got=over)
    # customer invoices against GL 1110
    open_inv = sum(i["open_cents"] for i in data["customer_invoices"])
    checks["Open customer invoices (customer-data.js) against GL 1110 at 11/12/2026"] = dict(
        got=open_inv, gl=figures["11/12/2026"]["accounts"]["1110"], ok=open_inv == figures["11/12/2026"]["accounts"]["1110"])
    if not checks["Open customer invoices (customer-data.js) against GL 1110 at 11/12/2026"]["ok"]:
        gaps.append(f"Open customer invoices in customer-data.js total {open_inv} cents; GL 1110 at 11/12/2026 is "
                    f"{figures['11/12/2026']['accounts']['1110']} cents")
    for c in data["customers"]:
        mine = [i for i in data["customer_invoices"] if i["customer"] == c["code"]]
        for field, key in (("open", "open_cents"), ("billed", "total_cents")):
            have = sum(i[key] for i in mine)
            if c.get(field) is not None and c[field] != have:
                gaps.append(f"Customer {c['code']} {field} is {c[field]} cents; its invoice list adds to {have} cents")
    job_codes = {ln[3] for e in data["journal_entries"] for ln in e["lines"] if ln[3]}
    job_list = {j["Job"].split(" | ")[0] for j in data["jobs"] if "Job" in j}
    missing = sorted(job_codes - job_list)
    if missing:
        gaps.append(f"Ledger lines use job codes not on the jobs list: {missing}")
    return dict(figures={k: v["sum_of_balances"] for k, v in figures.items()}, balances=figures, checks=checks, gaps=gaps)


def _key(mmddyyyy):
    m, d, y = mmddyyyy.split("/")
    return (int(y), int(m), int(d))


# --- output ------------------------------------------------------------------------------------------------------

def render(mock):
    data, sources = extract(mock)
    files = {f"{name}.json": rows for name, rows in data.items()}
    coverage = [dict(record_type=n, count=count_of(n, rows), sources=sources[n], extracted=True) for n, rows in data.items()]
    extracted_pages = {"vendors.html", "payment-terms.html", "jobs.html", "customers.html"}
    for pl in page_lists(mock):
        if pl["page"] not in extracted_pages:
            coverage.append(dict(record_type="list page " + pl["page"], count=pl["rows"], sources=[pl["page"]],
                                 extracted=False, columns=pl["columns"]))
    files["_coverage.json"] = coverage
    tie = tie_check(data)
    stated = stated_counts(mock)
    if stated["customers"] and stated["customers"][1] != len(data["customers"]):
        tie["gaps"].append(f"customers.html says {stated['customers'][1]} customers; the mockup carries {len(data['customers'])}")
    if stated["jobs"] and stated["jobs"] != len(data["jobs"]):
        tie["gaps"].append(f"jobs.html says {stated['jobs']} open jobs; its list carries {len(data['jobs'])} rows")
    files["_tie_check.json"] = tie
    return files


def dump(rows):
    return json.dumps(rows, indent=1, ensure_ascii=False, sort_keys=False) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mockups", default=DEFAULT_MOCKUPS)
    ap.add_argument("--out", default=OUT_DIR)
    ap.add_argument("--check", action="store_true", help="fail if the files on disk differ from a fresh extraction")
    args = ap.parse_args(argv)
    files = render(args.mockups)
    out = os.path.abspath(args.out)
    if args.check:
        stale = [n for n, rows in files.items() if not os.path.isfile(os.path.join(out, n))
                 or open(os.path.join(out, n), encoding="utf-8").read() != dump(rows)]
        print("stale: " + ", ".join(stale) if stale else "data files are current")
        return 1 if stale else 0
    os.makedirs(out, exist_ok=True)
    for name, rows in files.items():
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(dump(rows))
    print(f"wrote {len(files)} files to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
