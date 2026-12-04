"""Static rules for modules/sample_company/: records are made only through services (Lane B, sample company spec 4)."""
import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "modules" / "sample_company"
SQL = re.compile(r"\b(SELECT\s.+\sFROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM|CREATE\s+TABLE|PRAGMA)\b",
                 re.IGNORECASE | re.DOTALL)


def sources():
    return [(p, p.read_text(encoding="utf-8")) for p in sorted(PACKAGE.glob("*.py"))]


def test_the_package_exists_and_has_a_builder():
    names = {p.name for p, _ in sources()}
    assert {"builder.py", "load.py", "dates.py", "survey.py"} <= names


def test_no_sqlite3_in_the_sample_company_package():
    offenders = []
    for path, text in sources():
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(a.name.split(".")[0] in ("sqlite3", "psycopg2", "psycopg") for a in node.names):
                offenders.append(f"{path.name}:{node.lineno} imports a database driver")
            if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in ("sqlite3", "psycopg2", "psycopg"):
                offenders.append(f"{path.name}:{node.lineno} imports a database driver")
            if isinstance(node, ast.Name) and node.id == "sqlite3":
                offenders.append(f"{path.name}:{node.lineno} uses sqlite3")
    assert not offenders, offenders


def test_no_sql_text_in_the_sample_company_package():
    offenders = []
    for path, text in sources():
        tree = ast.parse(text)
        docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                      if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                      and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings \
                    and SQL.search(node.value):
                offenders.append(f"{path.name}:{node.lineno} holds SQL text")
    assert not offenders, offenders


def test_the_package_does_not_import_the_screens_or_the_connection_module():
    for path, text in sources():
        for node in ast.walk(ast.parse(text)):
            module = node.module if isinstance(node, ast.ImportFrom) else None
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            for name in ([module] if module else []) + names:
                assert not (name or "").startswith(("modules.views", "tkinter", "customtkinter")), (path.name, name)


def test_a_sample_user_is_made_without_a_chosen_password():
    """The password handed to users.create_user comes from _unknown_password() (random, never shown), so no sample
    user has a password anyone knows. The Master sets one on the normal screen to train someone in that role."""
    text = (PACKAGE / "builder.py").read_text(encoding="utf-8")
    tree = ast.parse(text)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "create_user"]
    assert calls, "the builder no longer makes users through users.create_user"
    for call in calls:
        password = call.args[2]
        assert isinstance(password, ast.Call) and getattr(password.func, "id", None) == "_unknown_password", \
            "create_user must be given _unknown_password()"
    helper = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_unknown_password")
    assert not [n for n in ast.walk(helper) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and n is not helper.body[0].value and len(n.value) > 12], "_unknown_password holds a literal"
    assert "secrets" in ast.unparse(helper)
    for keyword in ("password", "passphrase"):
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) \
                    and any(isinstance(t, ast.Name) and keyword in t.id.lower() for t in node.targets):
                raise AssertionError(f"a password literal is assigned at line {node.lineno}")
