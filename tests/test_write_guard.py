"""The write guard (tests/write_guard.py): a test may write only under its base temp folder (owner 12/05 16:25)."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.write_guard import WriteGuard, normal

ROOT = Path(__file__).resolve().parent.parent


def guard(tmp_path):
    return WriteGuard([tmp_path / "base"], [tmp_path / "real"])


@pytest.mark.parametrize("event, args", [
    ("open", ("{real}/Backups/x.db", "wb", 0)),
    ("open", ("{real}/Logs/strataledger.log", "a", 0)),
    ("open", ("{real}/Companies/c.db", "r+", 0)),
    ("open", ("{real}/system_master.db", None, os.O_RDWR | os.O_CREAT)),
    ("os.mkdir", ("{real}/Uploaded_Files/new", 511, -1)),
    ("os.remove", ("{real}/Backups/old.db", -1)),
    ("os.rename", ("{real}/Backups/a", "{other}/a", -1, -1)),
    ("shutil.copyfile", ("{other}/src.db", "{real}/Backups/copy.db")),
    ("sqlite3.connect", ("{real}/Backups/b.db",)),
    ("open", ("{other}/stray.txt", "w", 0)),
    ("sqlite3.connect", ("{other}/stray.db",)),
])
def test_a_write_outside_the_base_temp_folder_is_found(tmp_path, event, args):
    g = guard(tmp_path)
    args = tuple(a.format(real=tmp_path / "real", other=tmp_path / "elsewhere") if isinstance(a, str) else a for a in args)
    written = g.paths_written(event, args)
    assert written and all(g.where(p) for p in written)


@pytest.mark.parametrize("event, args", [
    ("open", ("{base}/x.db", "wb", 0)),
    ("open", ("{real}/Backups/x.db", "rb", 0)),                  # a read is never refused
    ("open", ("{other}/readme.txt", "r", 0)),
    ("open", (3, "wb", 0)),                                      # a file descriptor, not a path
    ("sqlite3.connect", (":memory:",)),
    ("sqlite3.connect", ("{base}/sub/x.db",)),
    ("os.mkdir", ("{base}/dir", 511, -1)),
    ("shutil.copyfile", ("{real}/Backups/src.db", "{base}/copy.db")),   # copying out of the real folder is a read
    ("open", ("{base}/__pycache__/x.pyc", "wb", 0)),
])
def test_a_write_under_the_base_temp_folder_or_a_read_is_fine(tmp_path, event, args):
    g = guard(tmp_path)
    args = tuple(a.format(real=tmp_path / "real", base=tmp_path / "base", other=tmp_path / "elsewhere")
                 if isinstance(a, str) else a for a in args)
    assert [p for p in g.paths_written(event, args) if g.where(p)] == []


def test_the_real_folder_wins_over_an_allowed_parent(tmp_path):
    g = WriteGuard([tmp_path], [tmp_path / "StrataLedger-dev"])
    assert g.where(tmp_path / "StrataLedger-dev" / "Backups" / "x.db")
    assert g.where(tmp_path / "other" / "x.db") is None
    assert normal(tmp_path / "A").lower() == normal(tmp_path / "a").lower()


def test_an_unarmed_guard_records_nothing(tmp_path):
    g = guard(tmp_path)
    g.hook("open", (str(tmp_path / "real" / "Backups" / "x"), "w", 0))
    assert g.found == []
    g.armed = True
    g.hook("open", (str(tmp_path / "real" / "Backups" / "x"), "w", 0))
    assert len(g.found) == 1 and "real app data folder" in g.found[0]


PROBE = textwrap.dedent('''
    import os, sqlite3, sys
    from pathlib import Path
    from tests.write_guard import _no_writes_outside_basetemp  # noqa: F401

    def test_clean(tmp_path):
        (tmp_path / "ok.txt").write_text("fine")
        sqlite3.connect(str(tmp_path / "ok.db")).close()

    def test_writes_into_the_real_folder(tmp_path):
        folder = Path(os.environ["STRATALEDGER_GUARD_PROTECT"]) / "Backups"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "company_x_addon-demo.db").write_bytes(b"x")

    def test_connects_into_the_real_folder(tmp_path):
        sqlite3.connect(str(Path(os.environ["STRATALEDGER_GUARD_PROTECT"]) / "leak.db")).close()
''')


def test_a_test_that_writes_into_the_real_folder_errors_and_a_clean_test_passes(tmp_path):
    """The guard in a real pytest run: the clean test passes; the two that write under the 'real' folder error at teardown."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "test_probe.py").write_text(PROBE, encoding="utf-8")
    real = tmp_path / "real_app_data"
    env = dict(os.environ, STRATALEDGER_GUARD_PROTECT=str(real), PYTHONPATH=str(ROOT), PYTEST_ADDOPTS="")
    env.pop("PYTEST_XDIST_WORKER", None)
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
                          f"--basetemp={tmp_path / 'probe_base'}", "--rootdir", str(project), str(project)],
                         cwd=project, env=env, capture_output=True, text=True, timeout=120)
    out = run.stdout + run.stderr
    assert "3 passed, 2 errors" in out and run.returncode != 0, out      # the test bodies pass; the guard errors them
    assert "wrote outside its base temp folder" in out and "the real app data folder" in out
    assert (real / "Backups" / "company_x_addon-demo.db").exists()           # the probe really wrote there
