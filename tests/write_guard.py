"""A session-wide guard: no test may write outside its base temp folder (owner 12/05 16:25, test backup leak).

A test run on main wrote a backup named addon-demo into the real StrataLedger-dev\\Backups folder (and the same
appears nightly). This guard watches every write a test makes, through Python's audit hook, and fails the test that
makes one:

* anywhere under the real app data folders (Backups, Companies, Logs, Uploaded_Files, and the master database next
  to them), whatever else is allowed; and
* anywhere outside the allowed places: the pytest base temp folder, the system temp folder (the clipboard lock and
  Python's own temp files), and Python's and pytest's cache folders.

Watched: opens for writing, mkdir, remove, rmdir, rename, copy and move, and sqlite3.connect (SQLite writes in C, so
the connect is what Python can see). Reads are never refused. Files under the real folders are never touched by the
guard; it only names them.

`STRATALEDGER_GUARD_PROTECT` (os.pathsep-separated paths) adds protected folders; the guard's own tests use it.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
APP_DATA_FOLDERS = ("Backups", "Companies", "Logs", "Uploaded_Files")
CACHE_NAMES = ("__pycache__", ".pytest_cache", ".hypothesis", ".mypy_cache", ".ruff_cache")
WATCHED = {"open", "os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.truncate", "shutil.copyfile",
           "shutil.move", "shutil.rmtree", "sqlite3.connect"}


def normal(path):
    """The comparison form of a path: absolute, real, lower case on Windows."""
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))


def inside(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def real_data_roots():
    """Every place the app keeps real data on this machine, as normal() paths."""
    import config
    roots = {config.DATA_DIR}
    for variable, folder in (("LOCALAPPDATA", "StrataLedger-dev"), ("PROGRAMDATA", "StrataLedger"),
                             ("USERPROFILE", "StrataLedger")):
        if os.environ.get(variable):
            roots.add(os.path.join(os.environ[variable], folder))
    roots |= {p for p in os.environ.get("STRATALEDGER_GUARD_PROTECT", "").split(os.pathsep) if p}
    return {normal(r) for r in roots}


class WriteGuard:
    def __init__(self, allowed_roots, protected_roots):
        self.allowed = [normal(r) for r in allowed_roots]
        self.protected = [normal(r) for r in protected_roots]
        self.found = []
        self.armed = False

    def where(self, path):
        """None when the write is fine, else the reason."""
        path = normal(path)
        if path in (normal(os.devnull), "nul"):
            return None
        for root in self.protected:
            if inside(path, root):
                return "the real app data folder " + root
        if any(inside(path, root) for root in self.allowed):
            return None
        if CACHE_NAMES and any(part in CACHE_NAMES for part in Path(path).parts):
            return None
        return "outside the test's base temp folder"

    def paths_written(self, event, args):
        if event == "open":
            path, mode, flags = args[:3]
            if not isinstance(path, (str, bytes, os.PathLike)):
                return []                                        # a file descriptor, not a path
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or \
                      (isinstance(flags, int) and flags & WRITE_FLAGS)
            return [path] if writing else []
        if event in ("os.mkdir", "os.remove", "os.rmdir", "os.truncate", "shutil.rmtree"):
            return [args[0]]
        if event in ("os.rename", "shutil.move"):
            return [args[0], args[1]]
        if event == "shutil.copyfile":
            return [args[1]]
        if event == "sqlite3.connect":
            database = args[0]
            if isinstance(database, (str, bytes, os.PathLike)) and os.fspath(database) not in (":memory:", "", b""):
                text = os.fsdecode(database)
                return [] if text.startswith("file:") or text == ":memory:" else [text]
        return []

    def hook(self, event, args):
        if not self.armed or event not in WATCHED:
            return
        try:
            for path in self.paths_written(event, args):
                if isinstance(path, bytes):
                    path = os.fsdecode(path)
                why = self.where(path)
                if why:
                    self.found.append(f"{event} {os.fspath(path)} ({why})")
        except Exception:                                        # a guard must never break the code it watches
            pass


GUARD = None


def install(allowed_roots):
    global GUARD
    if GUARD is None:
        GUARD = WriteGuard(allowed_roots, real_data_roots())
        sys.addaudithook(GUARD.hook)
    else:
        GUARD.allowed = [normal(r) for r in allowed_roots]
    return GUARD


@pytest.fixture(autouse=True)
def _no_writes_outside_basetemp(request, tmp_path_factory):
    base = Path(tmp_path_factory.getbasetemp())
    allowed = [base, tempfile.gettempdir()]
    if base.name.startswith("popen-gw"):                          # a pytest-xdist worker: the run's folder is above
        allowed.append(base.parent)
    guard = install(allowed)
    guard.found.clear()
    guard.armed = True
    try:
        yield guard
    finally:
        guard.armed = False
    if guard.found:
        found = sorted(set(guard.found))
        pytest.fail("this test wrote outside its base temp folder (use tmp_path, the backup_dir fixture or "
                    "monkeypatch the folder): " + "; ".join(found[:8]) + (f" (+{len(found) - 8} more)" if len(found) > 8 else ""),
                    pytrace=False)
