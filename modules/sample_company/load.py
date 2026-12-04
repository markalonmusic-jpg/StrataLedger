"""Developer command: build the three Westline sample companies into a data folder you name.

    python -m modules.sample_company.load --data-dir C:\\Temp\\sample-data --as-of 2026-11-12

* It refuses the app's normal data folder (the default one, the folder STRATALEDGER_DATA_DIR names, and any folder
  inside or around them), so the owner's own master is never touched.
* If the folder has no Master it asks for a Master username and password (getpass) and stores only what the normal
  Master setup stores. If it has one, it asks for that Master's sign-in. Passwords are never written to a file or log
  and are not printed; the Master's recovery code is not shown (a sample folder is disposable).
* The sample people are real users who cannot sign in until the Master sets a password for one.
"""
import argparse
import getpass
import os
import sys
from datetime import date

import config
import modules.database as database      # the one Master-setup call (ensure_master_database) and the backup-folder repoint
from modules.sample_company import builder
from modules.services import auth, key_store, keys
from modules.services.errors import ServiceError

NORMAL_DIR_AT_START = config.DATA_DIR


class RefusedFolder(Exception):
    """The folder is the app's normal data folder (or touches it)."""


def _canon(path):
    """The folder as one comparable string: absolute, real, lower-cased on Windows, no trailing separator (a root such
    as the root of a drive keeps its one)."""
    full = os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))
    root = os.path.splitdrive(full)[0] + os.sep
    return full if full == root else full.rstrip(os.sep + os.altsep if os.altsep else os.sep)


def _is_drive_root(path):
    """The root of a drive (C: with a backslash, C: alone, a slash): a drive's top folder holds every normal data folder on it."""
    text = os.fspath(path).strip()
    drive, rest = os.path.splitdrive(text)
    if rest in ("", os.sep, "/") and (drive or text):
        return True
    full = os.path.abspath(text)
    return os.path.dirname(full) == full


def default_data_dirs(environ):
    """The folders the app uses when STRATALEDGER_DATA_DIR is not set (config.resolve_data_dir, without creating)."""
    dev = (environ.get("LOCALAPPDATA") or environ.get("USERPROFILE") or environ.get("HOME") or os.path.expanduser("~"))
    installed = (environ.get("PROGRAMDATA") or environ.get("USERPROFILE") or environ.get("HOME") or config.RESOURCE_DIR)
    return [os.path.join(dev, "StrataLedger-dev"), os.path.join(installed, "StrataLedger")]


def normal_data_dirs(environ=None, current=None):
    environ = os.environ if environ is None else environ
    found = default_data_dirs(environ)
    override = (environ.get(config.DATA_DIR_ENV) or "").strip()
    if override:
        found.append(override)
    found.append(NORMAL_DIR_AT_START if current is None else current)
    return found


def check_data_dir(folder, *, environ=None, current=None):
    """The folder as an absolute path, or RefusedFolder if it is, holds or sits inside a normal data folder."""
    if _is_drive_root(folder):
        raise RefusedFolder(f"{folder} is a drive's top folder, which holds the app's normal data folder. Name a "
                            "different, empty folder for the sample data.")
    target = _canon(folder)
    for normal in normal_data_dirs(environ, current):
        other = _canon(normal)
        if target == other or target.startswith(other.rstrip(os.sep) + os.sep) or other.startswith(target.rstrip(os.sep) + os.sep):
            raise RefusedFolder(f"{folder} is (or is next to) the app's normal data folder. Name a different, "
                                "empty folder for the sample data.")
    return os.path.abspath(folder)


def point_config_at(folder):
    """Make the services use `folder` (they read config at call time)."""
    paths = config.build_paths(folder, config.RESOURCE_DIR)
    config.DATA_DIR = config.BASE_PROJECT_DIR = folder
    for name, value in paths.items():
        if name.endswith("_DIR") and name not in ("MIGRATIONS_DIR", "FONT_DIR", "TEMPLATES_DIR", "HELP_DIR") \
                or name in ("MASTER_DB_PATH", "LOG_FILE"):
            setattr(config, name, value)
    if hasattr(database, "BACKUP_DIR"):
        database.BACKUP_DIR = config.BACKUP_DIR
    for sub in (config.COMPANIES_DIR, config.UPLOAD_DIR, config.BACKUP_DIR, config.LOG_DIR):
        os.makedirs(sub, exist_ok=True)


def run(data_dir, as_of, *, ask_new_master, ask_login, machine_wrap=None, key_provider=None, progress=None,
        environ=None, current=None):
    """Check the folder, make sure it has a Master, sign in, build. Returns the BuildResult.

    `ask_new_master()` and `ask_login()` each return (username, password). `key_provider` (default: the installation
    key opened with `machine_wrap`) is how posting gets the chain key.
    """
    folder = check_data_dir(data_dir, environ=environ, current=current)
    os.makedirs(folder, exist_ok=True)
    point_config_at(folder)
    master_path = config.MASTER_DB_PATH
    state = auth.master_setup_state(master_path)
    if state == "unreadable":
        raise ServiceError("That folder holds a master database this version cannot open. Use an empty folder.")
    if state in ("missing", "no_users"):
        username, password = ask_new_master()
        database.ensure_master_database(master_path)
        auth.create_first_master(master_path, username, password, "Sample", "Master", f"{username}@sample.invalid",
                                 machine_wrap=machine_wrap)
        del password
    username, password = ask_login()
    session = auth.login(master_path, username, password)
    del password
    keys.set_provider(key_provider or key_store.LocalKeyProvider(master_path, machine_wrap))
    return builder.build(as_of, session, progress=progress)


def _say(text="", stream=None):
    (stream or sys.stdout).write(text + chr(10))


def _prompt_new_master():
    _say("This folder has no Master yet. Choose a username and password for it (12 characters or more).")
    username = input("Master username: ").strip()
    password = getpass.getpass("Master password: ")
    if password != getpass.getpass("Type it again: "):
        raise SystemExit("The two passwords differ; nothing was created.")
    return username, password


def _prompt_login():
    return input("Sign in as the folder's Master. Username: ").strip(), getpass.getpass("Password: ")


def _progress(step, total, text):
    _say(f"[{step}/{total}] {text}")


def main(argv=None, *, environ=None, current=None):
    ap = argparse.ArgumentParser(description="Build the Westline sample companies into a data folder (developer tool).")
    ap.add_argument("--data-dir", required=True, help="a folder for the sample data; never the app's own data folder")
    ap.add_argument("--as-of", default=None, help="YYYY-MM-DD; default today. 2026-11-12 gives the mockup dates exactly")
    args = ap.parse_args(argv)
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    try:
        from modules import platform_support
        result = run(args.data_dir, as_of, ask_new_master=_prompt_new_master, ask_login=_prompt_login,
                     machine_wrap=platform_support.DPAPI, progress=_progress, environ=environ, current=current)
    except RefusedFolder as refusal:
        _say(f"Refused: {refusal}", sys.stderr)
        return 2
    except ServiceError as error:
        _say(f"Stopped: {error}", sys.stderr)
        return 1
    folder = os.path.abspath(args.data_dir)
    _say("\nBuilt:")
    for code, counts in result.counts.items():
        _say(f"  {code}: " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in counts.items()))
    _say("\nTo open it in the app (PowerShell, from the repo root):")
    _say(f"  $env:STRATALEDGER_DATA_DIR = '{folder}'; pythonw app_strata.pyw")
    _say("Sign in as the Master you used above. The sample people cannot sign in until you set a password for one.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
