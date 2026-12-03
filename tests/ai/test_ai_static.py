"""Static rules for the AI package: no provider or network library, no database, nothing that posts, approves or pays.

The package may import only the standard-library modules below and its own modules. Anything else (a provider SDK,
a network or socket library, keyring, sqlite3, modules.database or any service) fails this test, so a later change
that needs one has to change this list on purpose and be reviewed.

Named exceptions: `https.py` is the ONLY module that may import network code (urllib, ssl; build prompt 4, one
shared helper); the three adapters, `gemini.py`, `claude.py` and `openai.py` (build prompt 10), reach the network only through it and may import base64
for the inline file; and `gate.py` is the only one that may import the real `authorize` (modules.services.authz) and
its error type. `pdf_text.py` is the only one that may import pdfplumber (and io for its file object), to pull a
statement's text out on this computer (build prompt 8, Part B; owner 12/01). `local_run.py` is the only one that may
start a process (subprocess, os, shutil, tempfile; build prompt 11): it runs the Claude Code installed on this
computer with every tool off, and `local_agent.py` reaches it only through that module; so does `codex_agent.py`
(build prompt 13: Codex, locked down as far as it goes). `menu_ports.py` is the only other module that may import a
service, and only the two read services the chat menu wraps (build prompt 19, Part A): `periods` (list_periods,
close_checks) and `contacts` (list_customers); WRAPPED_READS names the functions, and nothing else of them is used.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
PACKAGE = ROOT / "modules" / "ai"
ALLOWED_STDLIB = {"abc", "dataclasses", "datetime", "decimal", "json", "re", "typing", "unicodedata"}
FORBIDDEN = {
    # provider SDKs and network
    "google", "genai", "openai", "anthropic", "vertexai", "requests", "httpx", "urllib", "urllib3", "http",
    "socket", "ssl", "aiohttp", "websockets", "grpc",
    # secrets, databases, the OS
    "keyring", "sqlite3", "subprocess", "ctypes", "os", "shutil",
    # posting, approval and payment code
    "modules.database", "modules.services", "modules.services.ledger", "modules.services.approvals",
    "modules.services.payments", "modules.ledger_rules",
}
NETWORK_MODULE = "https.py"
EXTRA_IMPORTS = {"https.py": {"ssl", "urllib.error", "urllib.request"}, "gemini.py": {"base64"},
                 "claude.py": {"base64"}, "openai.py": {"base64"}, "pdf_text.py": {"io", "pdfplumber"},
                 "local_run.py": {"os", "shutil", "subprocess", "tempfile", "contextlib", "pathlib"},
                 "menu_ports.py": {"modules.services.contacts", "modules.services.periods"}}
MENU_PORTS = "menu_ports.py"
WRAPPED_READS = {"modules.services.contacts": ("list_customers",),
                 "modules.services.periods": ("close_checks", "list_periods")}
PROCESS_MODULE = "local_run.py"
PROCESS_WORDS = ("subprocess", "Popen", "os.system", "os.environ", "tempfile")
ADAPTERS = {"gemini.py": "generativelanguage.googleapis.com", "claude.py": "api.anthropic.com",
            "openai.py": "api.openai.com"}
GATE_MODULE = "gate.py"
GATE_IMPORTS = {"modules.services.authz", "modules.services.errors"}
FORBIDDEN_NAMES = {"post_entry", "post", "approve", "reject", "pay", "void", "reverse", "create_document_entry",
                   "submit_for_approval", "allocate"}


def _sources():
    files = sorted(PACKAGE.glob("*.py"))
    assert files, "the AI package is missing"
    return files


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, ()
        elif isinstance(node, ast.ImportFrom):
            yield node.module or "", tuple(a.name for a in node.names)


def test_the_ai_package_imports_only_allowed_modules():
    bad = []
    for path in _sources():
        for module, _ in _imports(path):
            top = module.split(".")[0]
            if module.startswith("modules.ai") or top in ALLOWED_STDLIB:
                continue
            if module in EXTRA_IMPORTS.get(path.name, set()):
                continue
            if path.name == GATE_MODULE and module in GATE_IMPORTS:
                continue
            bad.append((path.name, module))
    assert bad == []


def test_no_provider_network_database_or_posting_module_is_imported():
    for path in _sources():
        for module, names in _imports(path):
            allowed = EXTRA_IMPORTS.get(path.name, set()) | (GATE_IMPORTS if path.name == GATE_MODULE else set())
            if module in allowed:
                continue
            assert not any(module == f or module.startswith(f + ".") for f in FORBIDDEN), (path.name, module)
            assert not set(names) & FORBIDDEN_NAMES, (path.name, names)


def test_no_posting_approval_or_payment_function_is_called():
    for path in _sources():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                assert name not in FORBIDDEN_NAMES, (path.name, node.lineno, name)


def test_no_dynamic_import_or_eval():
    for path in _sources():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                builtin = getattr(node.func, "id", None)          # a bare call: eval(...), open(...)
                method = getattr(node.func, "attr", None)         # importlib.import_module(...)
                assert builtin not in {"__import__", "eval", "exec", "compile", "open"}, (path.name, node.lineno)
                assert method not in {"import_module", "__import__"}, (path.name, node.lineno)


def test_the_static_scan_would_catch_a_forbidden_import(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text("import requests\nfrom modules.services.ledger import post_entry\n", encoding="utf-8")
    found = list(_imports(probe))
    assert ("requests", ()) in found and ("modules.services.ledger", ("post_entry",)) in found


def test_only_the_serializer_writes_out_a_read():
    """dataclasses.asdict would copy a read wholesale (tax ID included); serialize.to_fields_json is the one way out."""
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {getattr(n, "attr", None) or getattr(n, "id", None) for n in ast.walk(tree)
                 if isinstance(n, (ast.Attribute, ast.Name))}
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        assert "asdict" not in names | imported and "astuple" not in names | imported, path.name


def test_exactly_the_named_modules_use_the_network_and_only_the_gate_reaches_authorize():
    network_words = ("urllib", "ssl", "socket", "http.client", "urlopen")
    names = {p.name for p in _sources()}
    assert {NETWORK_MODULE, *ADAPTERS} <= names
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        if path.name != NETWORK_MODULE:
            assert not any(w in text for w in network_words), path.name
        for adapter, host in ADAPTERS.items():
            if path.name != adapter:
                assert host not in text, (path.name, host)
        if path.name not in (GATE_MODULE, MENU_PORTS):
            assert "modules.services" not in {m for m, _ in _imports(path)} and                 not any(m.startswith("modules.services") for m, _ in _imports(path)), path.name


def test_the_menu_ports_import_only_the_wrapped_read_functions():
    """Build prompt 19: menu_ports.py wraps periods.list_periods, periods.close_checks and contacts.list_customers,
    read-only; it imports those names and nothing else from a service, and never authz (only the gate reaches it)."""
    found = {}
    for module, names in _imports(PACKAGE / MENU_PORTS):
        if module.startswith("modules.services"):
            found[module] = tuple(sorted(names))
    assert found == WRAPPED_READS


def test_exactly_one_module_starts_a_process():
    """Build prompt 11: only local_run.py starts a process or reads the environment; the network modules never do."""
    names = {p.name for p in _sources()}
    assert PROCESS_MODULE in names
    for path in _sources():
        if path.name != PROCESS_MODULE:
            assert not any(w in path.read_text(encoding="utf-8") for w in PROCESS_WORDS), path.name
    process_text = (PACKAGE / PROCESS_MODULE).read_text(encoding="utf-8")
    assert not any(w in process_text for w in ("urllib", "ssl", "socket", "shell=True")), PROCESS_MODULE


def test_no_module_imports_the_platform_module():
    """The credential calls are injected (ai_key.AiKeyStore); modules/ai never imports platform_support (H1)."""
    for path in _sources():
        assert not any("platform_support" in m for m, _ in _imports(path)), path.name
