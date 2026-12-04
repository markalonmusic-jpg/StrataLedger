"""Static rules for modules/sample_company/: records are made only through services (Lane B, sample company spec 4)."""
import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "modules" / "sample_company"
# INSERT OR IGNORE / OR REPLACE and REPLACE INTO too (re-verifier's MINE1, owner decisions 12/04 02:46); UPDATE OR ... SET;
# a table name built from a variable comes out as "?" (see _text_of), so UPDATE takes any word without spaces.
SQL = re.compile(r"\b(SELECT\s.+\sFROM|INSERT\s+(OR\s+\w+\s+)?INTO|REPLACE\s+INTO|UPDATE\s+(OR\s+\w+\s+)?\S+\s+SET"
                 r"|DELETE\s+FROM|CREATE\s+TABLE|PRAGMA)\b", re.IGNORECASE | re.DOTALL)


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


def _text_of(node):
    """The text a string expression builds, with ? for every part that is not a literal: "SELECT " + x + " FROM t",
    f"SELECT {x} FROM t", "SELECT %s FROM t" % x, "SELECT {} FROM t".format(x) and "".join([...]) all come out whole.
    None when the node is not a string expression."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "?" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        left, right = _text_of(node.left), _text_of(node.right)
        if left is None and right is None:
            return None
        return (left if left is not None else "?") + ((right if right is not None else "?") if isinstance(node.op, ast.Add) else "")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("format", "join"):
        base = _text_of(node.func.value)
        if base is None:
            return None
        if node.func.attr == "join":
            parts = [_text_of(e) or "?" for a in node.args for e in getattr(a, "elts", [a])]
            return base.join(parts)
        return base
    return None


def test_no_sql_text_in_the_sample_company_package():
    """SQL anywhere: in one literal, split across +, in an f-string, a % format, .format() or .join() (verifier's V3)."""
    offenders = []
    for path, text in sources():
        tree = ast.parse(text)
        docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                      if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                      and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        for node in ast.walk(tree):
            if id(node) in docstrings:
                continue
            built = _text_of(node)
            if built is not None and SQL.search(built):
                offenders.append(f"{path.name}:{node.lineno} builds SQL text")
    assert not offenders, offenders


def test_the_sql_check_sees_sql_split_across_plus_and_formatted_in():
    for source in ('q = "SELECT a " + "FROM t"', 'q = "SELECT " + col + " FROM t"', 'q = f"SELECT {col} FROM t"',
                   'q = "SELECT %s FROM t" % col', 'q = "SELECT {} FROM t".format(col)',
                   'q = " ".join(["SELECT", col, "FROM", "t"])', 'q = "INSERT " + "INTO t VALUES (1)"',
                   # MINE1's text, and the other forms that write without the words INSERT INTO side by side
                   'conn.execute("INSERT OR IGNORE INTO contact (name, is_customer) VALUES (?, 1)", ("Ghost customer",))',
                   'q = "INSERT OR REPLACE INTO contact (name) VALUES (?)"', 'q = "insert or replace into t values (1)"',
                   'q = "REPLACE INTO contact (name) VALUES (?)"', 'q = "Replace " + "Into t VALUES (1)"',
                   'q = "UPDATE OR IGNORE contact SET name = ?"', 'q = "UPDATE " + table + " SET name = ?"',
                   'q = f"DELETE FROM {table}"'):
        built = [_text_of(n) for n in ast.walk(ast.parse(source)) if _text_of(n) is not None]
        assert any(SQL.search(b) for b in built), source


BANNED_MODULES = ("modules.database", "modules.services.tx")
BANNED_NAMES = ("write_transaction", "read_connection")


def _imports_banned(node):
    names = []
    if isinstance(node, ast.Import):
        names = [a.name for a in node.names]
    elif isinstance(node, ast.ImportFrom):
        base = node.module or ""
        names = [base] + [f"{base}.{a.name}" for a in node.names] + [a.name for a in node.names if base in ("modules", "modules.services")]
    return [n for n in names if n in BANNED_MODULES or n.startswith(tuple(m + "." for m in BANNED_MODULES))
            or (n in ("tx", "database") and isinstance(node, ast.ImportFrom))]


# A services module that imports the connection module, the driver or tx carries it as an attribute (companies.database,
# auth.database, ledger.sqlite3, accounts.tx): reaching through one is the same as importing it (MINE1, 12/04 02:46).
BANNED_ATTRIBUTES = ("database", "sqlite3", "tx")
CONNECTION_GETTER = re.compile(r"^get_\w*connection$")     # get_connection, get_readonly_connection, get_assistant_connection...


def _banned_name(name):
    return name in BANNED_NAMES or bool(CONNECTION_GETTER.match(name))


def _opener_offences(filename, tree):
    """Every way `tree` opens or reaches a connection. load.py's one import of modules.database is allowed here (its uses
    are pinned by the next test to ensure_master_database and BACKUP_DIR); everything else counts in every file."""
    found = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", "?")
        if filename != "load.py" and _imports_banned(node):
            found.append(f"{filename}:{line} imports {_imports_banned(node)}")
        if isinstance(node, ast.Name) and (_banned_name(node.id) or node.id == "__import__"):
            found.append(f"{filename}:{line} uses {node.id}")
        if isinstance(node, ast.Attribute) and (_banned_name(node.attr) or node.attr in ("connect", "import_module")
                                                or node.attr in BANNED_ATTRIBUTES):
            found.append(f"{filename}:{line} uses .{node.attr}")
        if isinstance(node, ast.alias) and _banned_name(node.name.split(".")[-1]):
            found.append(f"{filename} imports {node.name}")
        if isinstance(node, ast.Constant) and node.value in ("sqlite3", *BANNED_MODULES):
            found.append(f"{filename}:{line} names a banned module as text")
    return found


def test_no_connection_opener_in_the_sample_company_package():
    """No sqlite3.connect, write_transaction, read_connection or get_*connection, no .database, .sqlite3 or .tx reached
    through another module, no import of modules.database or the services' tx module (verifier's V3, re-verifier's
    MINE1), except in load.py: one import of modules.database for the one Master-setup call and the backup-folder
    repoint. The builder, the dates and the survey never open a connection."""
    offenders = [o for path, text in sources() for o in _opener_offences(path.name, ast.parse(text))]
    assert not offenders, offenders


def test_the_opener_check_sees_every_way_to_reach_a_connection():
    for source in (
            # MINE1 exactly as the re-verifier wrote it
            'conn = companies.database.get_connection(ctx.company_db_path)\n'
            'conn.execute("INSERT OR IGNORE INTO contact (name, is_customer) VALUES (?, 1)", ("Ghost customer",))\n'
            'conn.commit()\n',
            'conn = auth.database.get_readonly_connection(path)',
            'from modules.database import get_assistant_connection',
            'conn = get_connection(path)',
            'conn = ledger.sqlite3.connect(path)',
            'with accounts.tx.write_transaction(ctx) as conn: pass',
            'db = companies.database',
            'opener = getattr(companies, "x").get_some_other_connection(path)',
            'import modules.database as database'):
        assert _opener_offences("builder.py", ast.parse(source)), source
    # load.py's allowed uses stay allowed: the import, the Master-setup call and the backup-folder repoint
    allowed = ('import modules.database as database\n'
               'database.ensure_master_database(master_path)\n'
               'database.BACKUP_DIR = config.BACKUP_DIR\n')
    assert _opener_offences("load.py", ast.parse(allowed)) == []
    assert _opener_offences("load.py", ast.parse("conn = database.get_connection(path)"))


def test_load_py_uses_modules_database_only_for_the_master_setup_call_and_the_backup_folder():
    tree = ast.parse((PACKAGE / "load.py").read_text(encoding="utf-8"))
    imports = [n for n in ast.walk(tree) if _imports_banned(n)]
    assert len(imports) == 1, "load.py imports modules.database once"
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "database"]
    assert {u.attr for u in uses} == {"ensure_master_database", "BACKUP_DIR"}, [u.attr for u in uses]
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and isinstance(n.func.value, ast.Name) and n.func.value.id == "database"]
    assert len(calls) == 1 and calls[0].func.attr == "ensure_master_database"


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


def _is_set_expr(node):
    return isinstance(node, (ast.Set, ast.SetComp)) or (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                                                         and node.func.id in ("set", "frozenset"))


def test_no_loop_in_the_package_runs_in_set_order():
    """Set order of text changes from one run to the next, so a loop that writes records must not run over a set
    (verifier's V6: the company grants). Loop over a list or sorted(...) instead; a set is for membership only."""
    offenders = []
    for path, text in sources():
        tree = ast.parse(text)
        set_names = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and _is_set_expr(n.value)
                     for t in n.targets if isinstance(t, ast.Name)}
        for node in ast.walk(tree):
            iters = [node.iter] if isinstance(node, (ast.For, ast.comprehension)) else []
            for it in iters:
                if _is_set_expr(it) or (isinstance(it, ast.Name) and it.id in set_names):
                    offenders.append(f"{path.name}:{getattr(node, 'lineno', getattr(it, 'lineno', '?'))} loops over a set")
    assert not offenders, offenders
