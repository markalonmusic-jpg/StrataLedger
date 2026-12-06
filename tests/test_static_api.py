"""Static rules for the HTML front end and the API layer (plan sections 3 and 6; spike notes section 4). They run in
the commit hook with the rest of the suite. Each rule has a test over the repository and a test that proves it
catches a violation. Allow-lists only shrink: an entry that no longer offends fails its stale check.
"""
import ast
import re
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "venv", "__pycache__", ".git", ".pytest_cache", "Backups", "Companies", "archive", "build",
             "dist", "node_modules", ".codex", ".claude"}
TEST_DIRS = ("tests/", "scripts/", "tools/")
WEB_DIR = ROOT / "app" / "web"


def python_sources():
    for pattern in ("*.py", "*.pyw"):
        for path in ROOT.rglob(pattern):
            rel = path.relative_to(ROOT)
            if SKIP_DIRS.intersection(rel.parts):
                continue
            yield rel.as_posix(), path.read_text(encoding="utf-8")


def _parse(source):
    with warnings.catch_warnings():          # another file's invalid escape is not this rule's business
        warnings.simplefilter("ignore", (DeprecationWarning, SyntaxWarning))
        return ast.parse(source)


def product_python_sources():
    return [(rel, src) for rel, src in python_sources() if not rel.startswith(TEST_DIRS)]


def imported_modules(source):
    """(line, dotted module) for every import; `from a import b` gives a.b as well as a."""
    found = []
    for node in ast.walk(_parse(source)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module))
            found += [(node.lineno, f"{node.module}.{alias.name}") for alias in node.names]
    return found


def web_files():
    if not WEB_DIR.is_dir():
        return []
    return [(p.relative_to(ROOT).as_posix(), p.read_text(encoding="utf-8"))
            for p in sorted(WEB_DIR.rglob("*")) if p.suffix in (".js", ".html", ".css") and p.is_file()]


# --- Rule 1: modules/api imports only services (and the standard library); services never import the UI ---------

API_ALLOWED_PREFIXES = ("modules.api", "modules.services")
UI_MODULES = ("customtkinter", "tkinter", "webview", "clr", "app", "modules.api", "modules.views_", "modules.sidebar",
              "modules.ui_components", "modules.font_loader", "modules.first_run_model", "modules.new_company_model",
              "modules.nav_access_model")


def api_import_violations(source):
    bad = []
    for line, name in imported_modules(source):
        top = name.split(".")[0]
        if top in sys.stdlib_module_names:
            continue
        if any(name == p or name.startswith(p + ".") for p in API_ALLOWED_PREFIXES):
            continue
        if name == "modules":         # `from modules import api` is checked as modules.api
            continue
        bad.append((line, name))
    return bad


def service_ui_import_violations(source):
    return [(line, name) for line, name in imported_modules(source)
            if any(name == m or name.startswith(m + ".") or (m.endswith("_") and name.startswith(m))
                   for m in UI_MODULES)]


def test_the_api_layer_imports_only_services():
    found = {rel: v for rel, src in python_sources() if rel.startswith("modules/api/")
             if (v := api_import_violations(src))}
    assert found == {}


def test_services_never_import_the_ui_or_the_api_layer():
    found = {rel: v for rel, src in python_sources() if rel.startswith("modules/services/")
             if (v := service_ui_import_violations(src))}
    assert found == {}


@pytest.mark.parametrize("snippet", ["import config", "import modules.database as database", "import webview",
                                     "from modules import views_dashboard", "import customtkinter as ctk"])
def test_the_api_import_rule_catches_a_violation(snippet):
    assert api_import_violations(snippet)
    assert not api_import_violations("import json\nfrom modules.services import auth\nfrom modules.api import shapes")


@pytest.mark.parametrize("snippet", ["import webview", "from modules.api import dispatcher",
                                     "from modules import views_dashboard", "import modules.views_first_run",
                                     "from app.host import bridge"])
def test_the_service_ui_rule_catches_a_violation(snippet):
    assert service_ui_import_violations(snippet)


# --- Rule 2: no sqlite3 or SQL outside modules/services and the database layer ----------------------------------

SQL_ALLOWED = ("modules/services/", "modules/database.py") + TEST_DIRS
# Today's offenders (legacy screens and the sample-company loader). Remove each when Phase 3 rewrites it.
SQL_ALLOW_LIST = {
    "app_strata.pyw",
    "modules/views_new_user.py",
}
SQL_TEXT = re.compile(r"^\s*(SELECT\s.*\bFROM\s|INSERT\s+(OR\s+\w+\s+)?INTO\s|UPDATE\s+\w+\s+SET\s|DELETE\s+FROM\s|"
                      r"CREATE\s+(TEMP\s+|UNIQUE\s+)?(TABLE|INDEX|VIEW|TRIGGER)\s|DROP\s+(TABLE|INDEX|VIEW|TRIGGER)\s|"
                      r"ALTER\s+TABLE\s|PRAGMA\s|WITH\s+\w+\s+AS\s*\()", re.IGNORECASE | re.DOTALL)


def sql_violations(source):
    bad = [(line, name) for line, name in imported_modules(source) if name == "sqlite3" or name.startswith("sqlite3.")]
    tree = _parse(source)
    bad += [(n.lineno, "SQL text") for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and SQL_TEXT.match(n.value)]
    return bad


def sql_offenders():
    return {rel: v for rel, src in python_sources() if not rel.startswith(SQL_ALLOWED) if (v := sql_violations(src))}


def test_no_sqlite3_or_sql_outside_the_services_and_the_database_layer():
    assert set(sql_offenders()) <= SQL_ALLOW_LIST, set(sql_offenders()) - SQL_ALLOW_LIST


def test_the_sql_allow_list_has_no_stale_entries():
    assert SQL_ALLOW_LIST <= set(sql_offenders())


@pytest.mark.parametrize("snippet", ["import sqlite3", "from sqlite3 import connect",
                                     'q = "SELECT company_id FROM company_registry"',
                                     'q = """\n  UPDATE app_user SET is_active = 0"""', 'p = "PRAGMA foreign_keys"',
                                     'q = "select user_id from app_user where 1"'])
def test_the_sql_rule_catches_a_violation(snippet):
    assert sql_violations(snippet)
    assert not sql_violations('label = "Select a company to open"\nnote = "Update your password"')


# --- Rule 3: no sample data, localStorage, demo strings or console.log in app/web --------------------------------

WEB_FORBIDDEN = (
    (re.compile(r"\blocalStorage\b"), "localStorage"),
    (re.compile(r"\bsessionStorage\b"), "sessionStorage"),
    (re.compile(r"\bconsole\.log\b"), "console.log"),
    (re.compile(r"\bindexedDB\b"), "indexedDB"),
    (re.compile(r"\bdocument\s*\.\s*cookie\b"), "document.cookie"),
    (re.compile(r"Demo:"), "demo string"),
    (re.compile(r"\bSL_DEMO\b"), "demo clock"),
    (re.compile(r"mockup", re.IGNORECASE), "mockup string"),
    (re.compile(r"""(src\s*=|import\b[^;]*?from|import\s*\()\s*["'][^"']*(sample|seed|mock|demo|owner-|-data\.js|"""
                r"""co-data|rb-data|po-data|dash-store)[^"']*["']""", re.IGNORECASE), "sample-data script"),
)


def web_violations(text):
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        found += [(number, what) for pattern, what in WEB_FORBIDDEN if pattern.search(line)]
    return found


def test_no_prototype_code_in_the_web_folder():
    found = {rel: v for rel, text in web_files() if (v := web_violations(text))}
    assert found == {}


@pytest.mark.parametrize("snippet", [
    'localStorage.setItem("theme", "dark");', "const s = window.sessionStorage;", 'console.log("x");',
    '<div class="bar">Demo: viewing as Dana</div>', 'toast("Mockup: not saved");', "var d = SL_DEMO.today;",
    '<script src="../ui/co-data.js"></script>', '<script src="pages/je-seed.js"></script>',
    'import { rows } from "./owner-ap-samples.js";', '<script src="pages/bank-mock.js"></script>',
    'var db = window.indexedDB.open("x");', 'const r = indexedDB.open("melara");', 'document.cookie = "a=1";',
    "var c = document . cookie;"])
def test_the_web_rule_catches_a_violation(snippet):
    assert web_violations(snippet)
    assert not web_violations('<script src="shared/api.js"></script>\napi.call("company.list", {});')


# --- Rule 4: every registered built action has a contract test ----------------------------------------------------

def contract_test_names():
    names = set()
    for rel, src in python_sources():
        if rel.startswith("tests/"):
            names |= set(re.findall(r"^def (test_contract_\w+)\(", src, re.M))
    return names


def actions_without_contract_tests(action_names, test_names):
    return sorted(name for name in action_names
                  if not any(t.startswith("test_contract_" + name.replace(".", "_")) for t in test_names))


def test_every_built_action_has_a_contract_test():
    from modules.api.registry import default_registry
    built = [a.name for a in default_registry().built()]
    assert built
    assert actions_without_contract_tests(built, contract_test_names()) == []


def test_the_contract_rule_catches_a_violation():
    assert actions_without_contract_tests(["company.list", "company.open"],
                                          {"test_contract_company_list_shapes"}) == ["company.open"]


# --- Rule 5: pages call only registered actions from their own or an earlier sub-phase ---------------------------

API_CALL = re.compile(r"\bapi\.(?:call|start)\s*\(\s*(?:([\"'])([^\"']*)\1)?")
API_INDIRECT = re.compile(r"\bapi\s*\[|\bapi\.(?:call|start)\b(?!\s*\()")


def page_of(rel):
    name = rel.rsplit("/", 1)[-1]
    return name if name.endswith(".html") else name.rsplit(".", 1)[0] + ".html"


def page_call_violations(rel, text, registry):
    from modules.api.registry import sub_phase_order
    if "/shared/" in rel or not rel.endswith((".js", ".html")):
        return []
    page = page_of(rel)
    page_phase = registry.page_sub_phases.get(page)
    bad = []
    for match in API_CALL.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        name = match.group(2)
        if name is None:
            bad.append((line, "the action name is not a literal string"))
        elif page_phase is None:
            bad.append((line, f"{page} is not a registered page"))
        elif (action := registry.get(name)) is None:
            bad.append((line, f"{name} is not registered"))
        elif sub_phase_order(action.sub_phase) > sub_phase_order(page_phase):
            bad.append((line, f"{name} is built in {action.sub_phase}, after this page's {page_phase}"))
    for match in API_INDIRECT.finditer(text):
        bad.append((text.count("\n", 0, match.start()) + 1, "api.call used other than as a direct call"))
    return bad


# Only shared/api.js may reach Python: no page talks to the bridge, pywebview or the HTTP route itself, or takes the
# client off the window other than as api.call / api.start (F3). The CSP (below) blocks most of these at run time; these
# rules keep a later page from relying on that alone (owner 12/05 14:10, 3.1-B re-verify). String literals joined with
# + are read as one string first, so 'pywe' + 'bview' and "/api/" + "call" are caught as what they spell.
CLIENT_FILE = "app/web/shared/api.js"
OTHER_ROUTES = (
    (re.compile(r"\bchrome\s*(?:\?\.|\.)\s*webview\b|\bchrome\s*(?:\?\.\s*)?\[\s*[\"'`]webview"), "chrome.webview"),
    (re.compile(r"\bchrome\s*\?\.|\bchrome\s*\["), "chrome reached by ?. or [ ]"),
    (re.compile(r"\b(?:window|globalThis|self|top|parent|frames)\s*\.\s*chrome\b"), "window.chrome"),
    (re.compile(r"[\"'`]chrome[\"'`]"), "the name chrome as a string"),
    (re.compile(r"\bpywebview\b"), "pywebview"),
    (re.compile(r"[\"'`][^\"'`\n]*webview[^\"'`\n]*[\"'`]", re.IGNORECASE), "a string naming webview"),
    (re.compile(r"/api/"), "the /api/ route"),
    (re.compile(r"\b(?:window|globalThis|self|top|parent|frames)\s*\[\s*[\"'`]api[\"'`]\s*\]"), 'window["api"]'),
    (re.compile(r"\b(?:window|globalThis|self|top|parent|frames)\s*\.\s*api\b(?!\s*\.\s*(?:call|start)\s*\()"),
     "window.api other than api.call"),
    (re.compile(r"\beval\b"), "eval"),
    (re.compile(r"\bnew\s+Function\b|(?<![\w.])Function\s*\("), "new Function"),
    (re.compile(r"(?<![\w.])import\s*\("), "dynamic import()"),
    (re.compile(r"<script\b[^>]*\bsrc\s*=\s*[\"']?\s*(?:https?:)?//", re.IGNORECASE), "a remote <script src>"),
)
CONCATENATION = re.compile(r"([\"'`])([^\"'`\n]*)\1\s*\+\s*([\"'`])([^\"'`\n]*)\3")


def joined_strings(line):
    """The line with "a" + "b" read as "ab", repeated until nothing joins."""
    while True:
        joined = CONCATENATION.sub(lambda m: m.group(1) + m.group(2) + m.group(4) + m.group(1), line)
        if joined == line:
            return line
        line = joined


def route_violations(rel, text):
    if rel == CLIENT_FILE:
        return []
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        found += [(number, what) for line_text in {line, joined_strings(line)}
                  for pattern, what in OTHER_ROUTES if pattern.search(line_text)]
    return sorted(set(found))


def test_only_the_client_reaches_python():
    found = {rel: v for rel, text in web_files() if (v := route_violations(rel, text))}
    assert found == {}


def test_the_client_file_exists_where_the_route_rule_expects_it():
    assert (ROOT / CLIENT_FILE).is_file()


@pytest.mark.parametrize("snippet, what", [
    ("window.chrome.webview.postMessage(['call', '[]', '1']);", "chrome.webview"),
    ('chrome["webview"].postMessage(x);', "chrome.webview"),
    ("pywebview.api.call('company.list', {}, 'x');", "pywebview"),
    ("window.pywebview.api.call('bill.post');", "pywebview"),
    ('fetch("/api/call", {method: "POST"});', "the /api/ route"),
    ('fetch("/api/events");', "the /api/ route"),
    ('window["api"].call("bill.post", {});', 'window["api"]'),
    ("var a = window.api; a.call('bill.post');", "window.api other than api.call"),
    ("globalThis.api.start", "window.api other than api.call"),
    ('window["chrome"].webview.postMessage(x);', "the name chrome as a string"),
    ("window.chrome?.webview.postMessage(x);", "chrome.webview"),
    ("const c = window.chrome; c?.webview;", "window.chrome"),
    ("chrome?.webview.postMessage(x);", "chrome.webview"),
    ("var h = chrome[k];", "chrome reached by ?. or [ ]"),
    ("var w = window[ 'chrome' ];", "the name chrome as a string"),
    ("var n = 'pywe' + 'bview'; window[n].api.call('x');", "pywebview"),
    ("var n = 'web' + 'view'; chrome[n].postMessage(x);", "a string naming webview"),
    ("fetch(`/api/${name}`, {method: 'POST'});", "the /api/ route"),
    ('fetch("/ap" + "i/call", {method: "POST"});', "the /api/ route"),
    ("fetch('/' + 'api' + '/call');", "the /api/ route"),
    ("eval(code);", "eval"),
    ("window.eval('1');", "eval"),
    ("const f = new Function('return 1');", "new Function"),
    ("const f = Function('return 1');", "new Function"),
    ("import('./other.js').then(run);", "dynamic import()"),
    ('<script src="https://cdn.example.com/x.js"></script>', "a remote <script src>"),
    ('<script defer src="//cdn.example.com/x.js"></script>', "a remote <script src>"),
])
def test_the_route_rule_catches_a_violation(snippet, what):
    assert what in [w for _, w in route_violations("app/web/pages/x.js", snippet)]
    assert not route_violations("app/web/pages/x.js", 'api.call("company.list", {});\n'
                                                     'window.api.call("company.list", {});')
    assert not route_violations(CLIENT_FILE, snippet)            # the client itself is the one route


def test_the_route_rule_leaves_ordinary_page_code_alone():
    ordinary = ('<script src="shared/api.js"></script>\n<script src="app.js"></script>\n'
                'api.call("company.list", {}).then(function (r) { show(r.companies); });\n'
                'var label = "Sign" + " in"; const evaluate = 1; function importance() {}\n')
    assert route_violations("app/web/pages/x.js", ordinary) == []
    assert route_violations("app/web/pages/x.js", "x = a + b; y = 'ab' + c;") == []


def test_pages_call_only_registered_actions_of_their_sub_phase():
    from modules.api.registry import default_registry
    registry = default_registry()
    found = {rel: v for rel, text in web_files() if (v := page_call_violations(rel, text, registry))}
    assert found == {}


@pytest.mark.parametrize("rel, snippet", [
    ("app/web/app.js", 'api.call("bill.post", {});'),             # registered, but built in 3.5
    ("app/web/app.js", 'api.call("nothing.here", {});'),          # not registered
    ("app/web/app.js", "api.call(name, {});"),                    # not a literal
    ("app/web/pages/x/nowhere.js", 'api.call("company.list", {});'),  # not a registered page
    ("app/web/app.js", 'var c = api.call; c("bill.post", {});'),  # the call taken out of the client
    ("app/web/app.js", 'api["call"]("bill.post", {});'),          # reached by subscript
])
def test_the_page_call_rule_catches_a_violation(rel, snippet):
    from modules.api.registry import default_registry
    assert page_call_violations(rel, snippet, default_registry())
    assert not page_call_violations("app/web/app.js", 'api.call("company.list", {});', default_registry())


# --- Rule 5b: every page carries the content-security policy (3.1-B re-verify, owner 12/05 14:10) ---------------------

CSP_META = re.compile(r"<meta\b[^>]*http-equiv\s*=\s*[\"']Content-Security-Policy[\"'][^>]*>", re.IGNORECASE | re.DOTALL)
CSP_CONTENT = re.compile(r"\bcontent\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", re.IGNORECASE | re.DOTALL)


def csp_violations(text):
    """What is wrong with the page's CSP meta tag: it must exist, allow scripts and connections from 'self' only, and
    never name 'unsafe-eval' or (for scripts) 'unsafe-inline'."""
    metas = CSP_META.findall(text)
    if len(metas) != 1:
        return [f"{len(metas)} CSP meta tags (one is required)"]
    content = CSP_CONTENT.search(metas[0])
    policy = (content.group(1) or content.group(2) or "") if content else ""
    directives = {}
    for part in policy.split(";"):
        words = part.split()
        if words:
            directives[words[0].lower()] = words[1:]
    found = []
    if directives.get("script-src") != ["'self'"]:
        found.append("script-src must be exactly 'self'")
    if directives.get("connect-src") != ["'self'"]:
        found.append("connect-src must be exactly 'self'")
    if "'unsafe-eval'" in policy.lower():
        found.append("'unsafe-eval' is named")
    for name in ("script-src", "default-src", "script-src-elem", "script-src-attr"):
        if "'unsafe-inline'" in [w.lower() for w in directives.get(name, [])]:
            found.append(f"'unsafe-inline' is allowed for scripts in {name}")
    return found


def test_every_page_carries_the_csp():
    pages = [(rel, text) for rel, text in web_files() if rel.endswith(".html")]
    assert pages, "app/web holds at least the start page"
    assert {rel: v for rel, text in pages if (v := csp_violations(text))} == {}


GOOD_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
            "img-src 'self' data:")


def page_with(policy):
    return f'<head><meta http-equiv="Content-Security-Policy"\n content="{policy}"></head>'


@pytest.mark.parametrize("text", [
    "<head><title>x</title></head>",                                                           # no policy
    page_with(GOOD_CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-eval'")),
    page_with(GOOD_CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-inline'")),
    page_with(GOOD_CSP.replace("script-src 'self';", "")),                                    # no script-src
    page_with(GOOD_CSP.replace("script-src 'self'", "script-src 'self' https://cdn.example.com")),
    page_with(GOOD_CSP.replace("connect-src 'self'", "connect-src 'self' http://127.0.0.1:8000")),
    page_with(GOOD_CSP.replace("; connect-src 'self'", "")),                                  # no connect-src
    page_with("script-src *; connect-src 'self'"),
    page_with(GOOD_CSP) + page_with(GOOD_CSP),                                                  # two tags
    page_with(GOOD_CSP).replace("Content-Security-Policy", "X-Other")])
def test_the_csp_rule_catches_a_violation(text):
    assert csp_violations(text)


def test_the_csp_rule_accepts_the_start_page_policy():
    assert csp_violations(page_with(GOOD_CSP)) == []
    assert csp_violations(page_with("script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'")) == []


# --- Rule 6: the test adapter is never imported by the entry point or packaged -----------------------------------

ADAPTER = "api_http_adapter"
PACKAGING_SPECS = ("packaging/app_web.spec",)


def adapter_import_violations(source):
    return [(line, name) for line, name in imported_modules(source) if ADAPTER in name or name.split(".")[0] == "tests"]


def spec_violations(text):
    bad = []
    if ADAPTER in text:
        bad.append("names the test adapter")
    if not re.search(r"excludes\s*=\s*\[[^\]]*[\"']tests[\"']", text):
        bad.append("does not exclude the tests package")
    if re.search(r"[\"'](\.\./)?tests[/\\\"']", text.split("excludes", 1)[0]):
        bad.append("adds the tests folder as data")
    return bad


def test_no_product_file_imports_the_test_adapter():
    found = {rel: v for rel, src in product_python_sources() if (v := adapter_import_violations(src))}
    assert found == {}


def test_the_package_spec_leaves_the_test_adapter_out():
    for rel in PACKAGING_SPECS:
        assert spec_violations((ROOT / rel).read_text(encoding="utf-8")) == [], rel


def test_the_adapter_rule_catches_a_violation():
    assert adapter_import_violations("from tests.api_http_adapter import TestAdapter")
    assert adapter_import_violations("import api_http_adapter")
    assert spec_violations("a = Analysis(['app_web.pyw'], datas=[('tests', 'tests')], excludes=['tests'])")
    assert spec_violations("a = Analysis(['app_web.pyw'], hiddenimports=['tests.api_http_adapter'], excludes=[])")
    assert not spec_violations("a = Analysis(['app_web.pyw'], datas=[('app/web', 'app/web')], excludes=['tests'])")


# --- Rule 7: no new imports of CustomTkinter screens --------------------------------------------------------------

CTK_MODULES = ("customtkinter", "tkinter", "modules.views_", "modules.sidebar", "modules.ui_components",
               "modules.font_loader")
# The files that import them today: the CustomTkinter app itself. The list only shrinks (3.9 removes it).
CTK_ALLOW_LIST = {
    "app_strata.pyw", "config.py", "modules/sidebar.py", "modules/ui_components.py", "modules/views_dashboard.py",
    "modules/views_first_run.py", "modules/views_new_company.py", "modules/views_new_user.py",
    "modules/views_payroll.py", "modules/views_registry.py", "modules/views_user_profile.py", "modules/font_loader.py",
}


def ctk_import_violations(source):
    return [(line, name) for line, name in imported_modules(source)
            if any(name == m or name.startswith(m if m.endswith("_") else m + ".") for m in CTK_MODULES)]


def ctk_importers():
    return {rel for rel, src in product_python_sources() if ctk_import_violations(src)}


def test_no_new_file_imports_a_customtkinter_screen():
    assert ctk_importers() <= CTK_ALLOW_LIST, ctk_importers() - CTK_ALLOW_LIST


def test_the_customtkinter_allow_list_has_no_stale_entries():
    assert CTK_ALLOW_LIST <= ctk_importers()


@pytest.mark.parametrize("snippet", ["import customtkinter as ctk", "from tkinter import messagebox",
                                     "from modules.views_first_run import render_first_run",
                                     "from modules import ui_components"])
def test_the_customtkinter_rule_catches_a_violation(snippet):
    assert ctk_import_violations(snippet)


# --- Rule 8: the webview settings (spike notes "No network port") ------------------------------------------------

def _keyword(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_call_to(node, name):
    func = node.func
    return isinstance(node, ast.Call) and (getattr(func, "attr", None) == name or getattr(func, "id", None) == name)


def webview_violations(source):
    bad = []
    tree = _parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if any(k.arg == "js_api" for k in node.keywords):
                bad.append((node.lineno, "js_api="))
            server = _keyword(node, "http_server")
            if server is not None and not (isinstance(server, ast.Constant) and server.value is False):
                bad.append((node.lineno, "http_server not False"))
            if _is_call_to(node, "create_window"):
                url = _keyword(node, "url") or (node.args[1] if len(node.args) > 1 else None)
                if url is not None and not (isinstance(url, ast.Constant) and isinstance(url.value, str)
                                            and url.value.startswith("https://")):
                    bad.append((node.lineno, "url= not an absolute https URL"))
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) \
                        and target.slice.value == "ALLOW_FILE_URLS" \
                        and not (isinstance(node.value, ast.Constant) and node.value.value is False):
                    bad.append((node.lineno, "ALLOW_FILE_URLS not False"))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and re.search(r"remote[-_]debugging", node.value, re.IGNORECASE):
            bad.append((node.lineno, "REMOTE_DEBUGGING_PORT"))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "setdefault" and node.args \
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS":
            bad.append((node.lineno, "browser arguments not forced"))
        if isinstance(node, ast.Attribute) and node.attr == "REMOTE_DEBUGGING_PORT":
            bad.append((node.lineno, "REMOTE_DEBUGGING_PORT"))
        if isinstance(node, ast.Call):
            debug = _keyword(node, "debug")
            if debug is not None and not (isinstance(debug, ast.Constant) and debug.value is False):
                bad.append((node.lineno, "debug=True"))
            func = node.func
            owner = getattr(func, "value", None)
            if getattr(func, "attr", None) == "update" and (getattr(owner, "attr", None) == "settings"
                                                             or getattr(owner, "id", None) == "settings"):
                mentioned = {k.arg for k in node.keywords} | {
                    c.value for a in node.args for c in ast.walk(a) if isinstance(c, ast.Constant)}
                if mentioned & set(GUARDED_SETTINGS):
                    bad.append((node.lineno, "settings.update"))
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant) \
                        and target.slice.value == "OPEN_EXTERNAL_LINKS_IN_BROWSER" \
                        and not (isinstance(node.value, ast.Constant) and node.value.value is False):
                    bad.append((node.lineno, "OPEN_EXTERNAL_LINKS_IN_BROWSER not False"))
    return bad


GUARDED_SETTINGS = ("ALLOW_FILE_URLS", "OPEN_EXTERNAL_LINKS_IN_BROWSER")


def non_test_python_sources():
    """Every Python file but the tests: the product, scripts/ and tools/ (a live tool opens a real window too)."""
    return [(rel, src) for rel, src in python_sources() if not rel.startswith("tests/")]


def sets_setting_false(source, name):
    return any(isinstance(n, ast.Assign) and any(isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant)
                                                 and t.slice.value == name for t in n.targets)
               and isinstance(n.value, ast.Constant) and n.value.value is False for n in ast.walk(_parse(source)))


def sets_allow_file_urls_false(source):
    return sets_setting_false(source, "ALLOW_FILE_URLS")


def test_the_webview_settings_open_no_port():
    found = {rel: v for rel, src in non_test_python_sources() if (v := webview_violations(src))}
    assert found == {}


def test_the_host_switches_file_urls_off():
    assert sets_allow_file_urls_false((ROOT / "app" / "host" / "window.py").read_text(encoding="utf-8"))


def test_the_host_switches_external_links_off():
    source = (ROOT / "app" / "host" / "window.py").read_text(encoding="utf-8")
    assert sets_setting_false(source, "OPEN_EXTERNAL_LINKS_IN_BROWSER")


@pytest.mark.parametrize("snippet, what", [
    ("webview.create_window('x', html='', js_api=Api())", "js_api="),
    ("webview.start(go, w, http_server=True)", "http_server not False"),
    ("webview.create_window('x', url='app.html')", "url= not an absolute https URL"),
    ("webview.create_window('x', 'web/app.html')", "url= not an absolute https URL"),
    ("webview.settings['ALLOW_FILE_URLS'] = True", "ALLOW_FILE_URLS not False"),
    ("webview.settings['REMOTE_DEBUGGING_PORT'] = 9222", "REMOTE_DEBUGGING_PORT"),
    ("ARGS = '--disable-gpu --remote-debugging-port=9222'", "REMOTE_DEBUGGING_PORT"),
    ("os.environ.setdefault('WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS', ARGS)", "browser arguments not forced"),
    ("webview.start(go, w, http_server=False, debug=True)", "debug=True"),
    ("webview.start(go, w, http_server=False, debug=DEBUG)", "debug=True"),
    ("webview.settings.update({'ALLOW_FILE_URLS': True})", "settings.update"),
    ("webview.settings.update(OPEN_EXTERNAL_LINKS_IN_BROWSER=True)", "settings.update"),
    ("settings.update({'OPEN_EXTERNAL_LINKS_IN_BROWSER': False})", "settings.update"),
    ("webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True", "OPEN_EXTERNAL_LINKS_IN_BROWSER not False"),
])
def test_the_webview_rule_catches_a_violation(snippet, what):
    assert what in [w for _, w in webview_violations(snippet)]
    assert not webview_violations("w = webview.create_window('x', html='<p>')\n"
                                  "webview.settings['ALLOW_FILE_URLS'] = False\n"
                                  "webview.start(go, w, http_server=False)")


def test_the_file_urls_check_catches_a_missing_setting():
    assert not sets_allow_file_urls_false("webview.settings['OPEN_DEVTOOLS_IN_DEBUG'] = False")
    assert not sets_setting_false("webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True",
                                  "OPEN_EXTERNAL_LINKS_IN_BROWSER")


def test_the_webview_rule_leaves_other_updates_alone():
    assert not webview_violations("ports.settings.update_codex_install(1, 2, 3)\nrow.update({'a': 1})\n"
                                  "webview.start(go, w, http_server=False, debug=False)")


# --- Rule 9: modules/api loads no module by name (F3) ----------------------------------------------------------------

def dynamic_import_violations(source):
    bad = [(line, name) for line, name in imported_modules(source) if name.split(".")[0] == "importlib"]
    for node in ast.walk(_parse(source)):
        if isinstance(node, ast.Name) and node.id == "__import__":
            bad.append((node.lineno, "__import__"))
        elif isinstance(node, ast.Attribute) and node.attr in ("import_module", "__import__"):
            bad.append((node.lineno, node.attr))
    return bad


def test_the_api_layer_loads_no_module_by_name():
    found = {rel: v for rel, src in python_sources() if rel.startswith("modules/api/")
             if (v := dynamic_import_violations(src))}
    assert found == {}


@pytest.mark.parametrize("snippet", ["import importlib\nm = importlib.import_module(name)",
                                     "from importlib import import_module", "m = __import__('os')",
                                     "m = builtins.__import__('os')", "import importlib.util"])
def test_the_dynamic_import_rule_catches_a_violation(snippet):
    assert dynamic_import_violations(snippet)
    assert not dynamic_import_violations("from modules.api import shapes\nimport json")
