"""Authentication: the first Master, login, throttling, password change and Master recovery.

CLAUDE.md rule 13 and docs/roles_permissions_design.md section 9.

* Passwords are hashed by modules/services/passwords.py; a stored value that is
  not in its format never verifies (no plaintext fallback).
* Every login failure gives the same message. An unknown username still runs
  one scrypt verification against a dummy hash, so it takes as long.
* Throttling is keyed by the username typed (unknown names included), stored only as
  an HMAC of the stripped, case-folded name under the master's throttle_secret (R32): from the
  LOCK_AFTER-th consecutive failure the key is locked for
  BASE_LOCK_SECONDS * 2^(failures - LOCK_AFTER), capped at MAX_LOCK_SECONDS.
  While locked, attempts are refused without checking the password and do not
  extend the lock. A success clears the key. Master recovery is throttled the
  same way under RECOVERY_KEY.
* auth_event and the log file record who and what, never a password, hash or code. A failed
  sign-in names the user id when the typed name matches an account, otherwise "unknown
  username"; the typed name itself is never written (R32).
* A session whose password was reset (must_change_password) may only call
  change_password; every other service raises PasswordChangeRequiredError.
* Every password change, reset, backup-code recovery and Master recovery adds 1 to app_user.session_epoch
  (apply_new_password, the one writer). A Session carries the epoch it signed in under; active_user raises
  SessionEndedError when it is older, so every other window is signed out at its next call (PW, Q17 A).
* Recovery attempts (a backup code, the Master code) are throttled per account and, across the installation,
  paused for 15 minutes after 20 failures in 15 minutes (PW8; counted from auth_event, no extra column).

Login and the first Master cannot be permission-checked (there is no user yet,
or the user is proving who they are); they are excluded from the rule-10 static
test by name.
"""
import hashlib
import hmac
import logging
import math
import os
import re
import sqlite3
from collections import namedtuple
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from types import MappingProxyType

import modules.database as database
from modules.services import authz, key_store, passwords
from modules.services.keys import SecretKey
from modules.services.errors import (
    AuthenticationError, KeyStoreLockedError, LoginThrottledError, PasswordChangeRequiredError,
    PermissionDeniedError, RecoveryPausedError, SessionEndedError, ValidationError,
)
from modules.services.tx import read_connection, write_transaction

LOCK_AFTER = 5
BASE_LOCK_SECONDS = 30
MAX_LOCK_SECONDS = 900
# A throttle row idle this long (no failure, no lock) is deleted (R32): a password typed into the username box
# stays as a keyed hash only while it can still matter. A day is far longer than the longest lock, so the
# growing delay is kept for anyone still trying.
THROTTLE_RETENTION_SECONDS = 86_400
RECOVERY_KEY = "#recovery"  # '#' is not allowed in usernames, so this key never collides with one
USERNAME_RE = re.compile(r"^[A-Za-z0-9._@-]{3,64}$")
INVALID_LOGIN = "Invalid username or password"
TEMP_PASSWORD_EXPIRED = "This temporary password has expired. Ask your administrator for a new one."
TEMP_PASSWORD_HOURS = 72                  # PW1
BACKUP_THROTTLE_PREFIX = "#backup:"       # '#' is not allowed in usernames
RECOVERY_FAILURES = ("Backup code failed", "Recovery failed")
PAUSE_AFTER_FAILURES = 20                 # PW8: this many recovery failures ...
PAUSE_WINDOW_SECONDS = 900                # ... within 15 minutes pause "Forgot password" for 15 minutes
MASTER_USES_THE_CODE = "The Master changes the password with the recovery code; use Change Master password."

_logger = logging.getLogger("strataledger")
_dummy_hash = None


@dataclass(frozen=True)
class Session:
    """Who logged in. Plain data: services re-read the user from the master on every call."""
    user_id: int
    username: str
    first_name: str
    is_master: bool
    legacy_role: str  # app_user.role, read only by the sidebar until Phase 3
    must_change_password: bool
    master_db_path: str
    session_epoch: int = 0            # app_user.session_epoch when this session started
    backup_codes_prompt: bool = False  # PW11: the current backup-code set was made by someone else


class _HoldsACode:
    """A result that carries a recovery code. Not a tuple: each field is a read-only attribute, so the code is
    reached only through `.recovery_code` (no indexing, iteration, `_asdict`, `vars()` or JSON). Its repr and str
    show `<redacted>` in place of the code, and it cannot be pickled or copied, so a log line, a traceback or a test
    failure never prints the code.

    A subclass lists `_FIELDS` (in order), optional `_DEFAULTS`, and `__slots__` = each field with a leading "_"."""
    __slots__ = ()
    _FIELDS = ()
    _DEFAULTS = MappingProxyType({})     # read-only, like every services table (B2 merge prompt, after svv6)
    _SECRET_FIELDS = ("recovery_code",)

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if tuple(cls.__dict__.get("__slots__", ())) != tuple("_" + name for name in cls._FIELDS):
            raise TypeError(f"{cls.__name__}.__slots__ must name each field with a leading underscore")
        for name in cls._FIELDS:
            setattr(cls, name, property(lambda self, _slot="_" + name: object.__getattribute__(self, _slot)))

    def __init__(self, *args, **kwargs):
        if len(args) > len(self._FIELDS):
            raise TypeError(f"{type(self).__name__} takes {len(self._FIELDS)} values")
        values = dict(zip(self._FIELDS, args))
        for name, value in kwargs.items():
            if name not in self._FIELDS or name in values:
                raise TypeError(f"{type(self).__name__} got an unexpected or repeated value for {name!r}")
            values[name] = value
        for name in self._FIELDS:
            if name not in values and name not in self._DEFAULTS:
                raise TypeError(f"{type(self).__name__} needs a value for {name!r}")
            object.__setattr__(self, "_" + name, values.get(name, self._DEFAULTS.get(name)))

    def __setattr__(self, name, value):
        raise AttributeError(f"A {type(self).__name__} cannot be changed")

    def __delattr__(self, name):
        raise AttributeError(f"A {type(self).__name__} cannot be changed")

    def __repr__(self):
        shown = ", ".join(f"{name}=<redacted>" if name in self._SECRET_FIELDS else f"{name}={getattr(self, name)!r}"
                          for name in self._FIELDS)
        return f"{type(self).__name__}({shown})"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError(f"A {type(self).__name__} holds a recovery code and cannot be pickled or copied")

    def __reduce_ex__(self, protocol):
        return self.__reduce__()

    def __getstate__(self):
        return self.__reduce__()

    def __copy__(self):
        return self.__reduce__()

    def __deepcopy__(self, memo):
        return self.__reduce__()


class FirstMaster(_HoldsACode):
    """The first Master: its user id, the recovery code (shown once) and whether the ledger key is locked here."""
    _FIELDS = ("user_id", "recovery_code", "ledger_key_locked")
    _DEFAULTS = MappingProxyType({"ledger_key_locked": False})
    __slots__ = ("_user_id", "_recovery_code", "_ledger_key_locked")


class CodeIssued(_HoldsACode):
    """A new Master recovery code (recover_master, change_master_password, issue_recovery_code).
    `ledger_key_restored` is False when the installation key could not be re-wrapped for this computer; `message`
    then says why."""
    _FIELDS = ("recovery_code", "ledger_key_restored", "message", "session")
    _DEFAULTS = MappingProxyType({"session": None})   # change_master_password: the Master's Session under the new epoch
    __slots__ = ("_recovery_code", "_ledger_key_restored", "_message", "_session")

LEDGER_KEY_NOT_RESTORED = ("The new recovery code is saved, but the ledger key could not be restored: neither its "
                           "recovery copy nor this computer's copy opens. Nothing can be posted on this "
                           "installation until the ledger key is replaced; keep the new code and ask for help.")
LEDGER_KEY_LOCKED_HERE = ("The Master password was reset, but this computer could not protect the ledger key, so "
                          "it stays locked here. Keep the new recovery code and try again on this computer.")
NEW_CODE_NEEDS_KEY = ("A new recovery code cannot be issued while the ledger key is locked on this computer. "
                      "Restore it with the current recovery code first.")


class _Actor(namedtuple("_Actor", "user_id now")):
    """All write_transaction needs for audit_context. Authentication runs before any context exists,
    so the actor takes its time from auth._now() (the one allow-listed clock read in this file)."""

    def __new__(cls, user_id):
        return super().__new__(cls, user_id, _iso(_now()))


def _now():
    return datetime.now(timezone.utc)


def _iso(moment):
    return moment.isoformat(timespec="seconds")


# --- Input checks ------------------------------------------------------------------------

def check_username(username):
    if not isinstance(username, str) or not USERNAME_RE.match(username):
        raise ValidationError("Usernames are 3 to 64 letters, digits or . _ @ -")


def check_person(first_name, last_name, email):
    if not str(first_name or "").strip() or not str(last_name or "").strip():
        raise ValidationError("First and last name are required")
    email = str(email or "").strip()
    if "@" not in email or " " in email or email.startswith("@") or email.endswith("@"):
        raise ValidationError("Enter a valid email address")


# --- First run: is there a Master yet? (decision S10) -------------------------------------------

def inspect_master(master_db_path):
    """Look at the master file without changing it: (state, error type or None).

    'missing' (no file, or an empty one), 'no_users' (a valid master with nobody in it: setup is needed),
    'ready' (at least one user), or 'unreadable' (not a database, from an older or different baseline,
    or damaged). The error type is the exception class name for 'unreadable', never its text.
    """
    path = os.fspath(master_db_path)
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return "missing", None
    try:
        database.check_master_database(path)
        conn = database.get_readonly_connection(path)
        try:
            count = conn.execute("SELECT COUNT(*) FROM app_user").fetchone()[0]
        finally:
            conn.close()
    except (database.SchemaUpgradeBlockedError, sqlite3.Error) as error:
        return "unreadable", type(error).__name__
    return ("ready" if count else "no_users"), None


def master_setup_state(master_db_path):
    return inspect_master(master_db_path)[0]


# --- First Master and recovery ---------------------------------------------------------------

def create_first_master(master_db_path, username, password, first_name, last_name, email, *, machine_wrap=None):
    """Create the installation's Master. Only while the master database has no users.

    Returns FirstMaster(user_id, recovery_code, ledger_key_locked). The recovery code is shown to the
    caller once; only its scrypt hash is stored, and it is never logged.

    The installation key is made in the same transaction (Step 1c, key_store.create_installation_key), wrapped
    with the recovery code and with `machine_wrap` (the app passes platform_support.DPAPI; services never call
    the OS). Without a machine copy the Master is still created and `ledger_key_locked` is True.
    """
    check_username(username)
    passwords.check_password_policy(password, username)
    check_person(first_name, last_name, email)
    database.ensure_master_database(master_db_path)
    password_hash = passwords.hash_password(password)
    code = passwords.generate_recovery_code()
    code_hash = passwords.hash_recovery_code(code)
    with write_transaction(master_db_path, _Actor(None)) as conn:
        if conn.execute("SELECT 1 FROM app_user LIMIT 1").fetchone() is not None:
            raise ValidationError("The first Master can only be created while there are no users")
        user_id = conn.execute(
            "INSERT INTO app_user (username, password_hash, first_name, last_name, email, role, is_master) "
            "VALUES (?, ?, ?, ?, ?, 'Master', 1) RETURNING user_id",
            (username, password_hash, first_name.strip(), last_name.strip(), email.strip()),
        ).fetchone()[0]
        conn.execute("INSERT INTO master_recovery (id, code_hash, created_at) VALUES (1, ?, ?) "
                     "ON CONFLICT (id) DO UPDATE SET code_hash = excluded.code_hash, created_at = excluded.created_at",
                     (code_hash, _iso(_now())))
        _insert_event(conn, "First Master created", username=username, user_id=user_id, actor_user_id=user_id)
        locked = key_store.create_installation_key(conn, code, machine_wrap, _iso(_now()))
        _insert_event(conn, "Installation key created", user_id=user_id, actor_user_id=user_id)
    _logger.info("first Master created: user=%s", user_id)
    return FirstMaster(user_id, code, locked)


def recover_master(master_db_path, code, new_password, *, machine_wrap=None):
    """Set a new Master password with the one-time recovery code. Returns CodeIssued with the NEW code.

    In the same transaction the installation key is opened with the old code and re-wrapped: its recovery copy
    with the new code and, through `machine_wrap` (the app passes platform_support.DPAPI), its DPAPI copy for this
    computer, which restores a key that is locked here (KS5). If the code is valid but its copy does not open, the
    password is still reset and the result says the ledger key could not be restored.
    """
    check_recovery_not_paused(master_db_path)
    _check_throttle(master_db_path, recovery=True)
    conn = read_connection(master_db_path)
    try:
        stored = conn.execute("SELECT code_hash FROM master_recovery WHERE id = 1").fetchone()
        master = conn.execute("SELECT user_id, username FROM app_user WHERE is_master = 1").fetchone()
    finally:
        conn.close()
    passwords.check_password_policy(new_password, master["username"] if master else None)
    valid = passwords.verify_recovery_code(code, stored["code_hash"] if stored else _dummy())
    if not (valid and stored and master):
        _record_failure(master_db_path, "Recovery failed", recovery=True)
        raise AuthenticationError("The recovery code is not valid")
    new_code = passwords.generate_recovery_code()
    new_code_hash = passwords.hash_recovery_code(new_code)
    password_hash = passwords.hash_password(new_password)
    try:
        with write_transaction(master_db_path, _Actor(master["user_id"])) as conn:
            # Use the code up first, in this transaction: only the hash that was verified above may be replaced.
            # Another recovery that committed since then changed it, so this one matches no row and is refused
            # with everything rolled back (Codex review 2026-12-04, P1).
            if not _use_up_code(conn, stored["code_hash"], new_code_hash):
                raise _CodeRefused()
            apply_new_password(conn, master["user_id"], password_hash)
            opened, here = _replace_code(conn, master["user_id"], code, new_code, machine_wrap)
            conn.execute("DELETE FROM login_throttle WHERE throttle_key = ?", (RECOVERY_KEY,))
            clear_throttle(conn, master["username"])
            _insert_event(conn, "Master recovered", username=master["username"], user_id=master["user_id"],
                          actor_user_id=master["user_id"])
    except _CodeRefused:
        _record_failure(master_db_path, "Recovery failed", recovery=True)
        raise AuthenticationError("The recovery code is not valid") from None
    _logger.warning("Master password recovered with the recovery code: user=%s", master["user_id"])
    if not opened:
        return CodeIssued(new_code, False, LEDGER_KEY_NOT_RESTORED)
    if not here:
        return CodeIssued(new_code, False, LEDGER_KEY_LOCKED_HERE)
    return CodeIssued(new_code, True, None)


def change_master_password(session, current_password, code, new_password, *, machine_wrap=None):
    """The Master's password change (PW9): the current password AND the recovery code. Issues a new code at once
    and re-wraps the installation key's recovery copy with it, in the same transaction (opened with the old code,
    or with this computer's DPAPI copy through `machine_wrap` if the code's copy is damaged). Returns CodeIssued."""
    require_master(session, "master.change_password")
    passwords.check_password_policy(new_password, session.username)
    row = _verify_own_password(session, current_password)
    if current_password == new_password:
        raise ValidationError("Choose a password different from the current one")
    # During the installation-wide pause (PW8) the code is refused first, so a wrong code writes nothing and
    # cannot start a second pause; a wrong code is throttled under RECOVERY_KEY.
    check_recovery_not_paused(session.master_db_path)
    _check_throttle(session.master_db_path, recovery=True)
    new_code = passwords.generate_recovery_code()
    new_code_hash = passwords.hash_recovery_code(new_code)
    password_hash = passwords.hash_password(new_password)
    try:
        with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
            # The code is checked and used up in this one transaction (BEGIN IMMEDIATE), so a recovery cannot
            # replace it in between; the update still matches only the hash just verified (P1 follow-up).
            stored = conn.execute("SELECT code_hash FROM master_recovery WHERE id = 1").fetchone()
            valid = passwords.verify_recovery_code(code, stored["code_hash"] if stored else _dummy())
            if not (valid and stored):
                raise _CodeRefused()
            if not _use_up_code(conn, stored["code_hash"], new_code_hash):
                raise _CodeRefused()
            epoch = apply_new_password(conn, session.user_id, password_hash)
            opened, _here = _replace_code(conn, session.user_id, code, new_code, machine_wrap)
            _insert_event(conn, "Recovery code issued", username=row["username"], user_id=session.user_id,
                          actor_user_id=session.user_id)
            _insert_event(conn, "Master password changed", username=row["username"], user_id=session.user_id,
                          actor_user_id=session.user_id)
    except _CodeRefused:
        _record_failure(session.master_db_path, "Recovery failed", recovery=True, user_id=session.user_id,
                        permission_code="master.change_password")
        raise AuthenticationError("The recovery code is not valid") from None
    carried = replace(session, must_change_password=False, session_epoch=epoch)
    return (CodeIssued(new_code, True, None, carried) if opened
            else CodeIssued(new_code, False, LEDGER_KEY_NOT_RESTORED, carried))


def issue_recovery_code(session, password, *, machine_wrap=None):
    """A new Master recovery code after the password is entered again (backlog 11), for a code lost while this
    computer can still open the ledger key: the DPAPI copy (through `machine_wrap`) opens the installation key and
    its recovery copy is re-wrapped with the new code. Refused while the key is locked here, because a new code
    must always open the key. Returns CodeIssued."""
    require_master(session, "master.recovery_code")
    checked = check_for_code_write(session, password)
    new_code = passwords.generate_recovery_code()
    new_code_hash = passwords.hash_recovery_code(new_code)
    try:
        with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
            write_checked_code(conn, checked, new_code_hash)
            key = key_store.open_with_machine_wrap(conn, machine_wrap)
            if key is None:
                raise KeyStoreLockedError(NEW_CODE_NEEDS_KEY)
            key_store.rewrap_installation_key(conn, key, new_code, None, _iso(_now()))
            _insert_event(conn, "Installation key rewrapped", user_id=session.user_id,
                          actor_user_id=session.user_id)
            _insert_event(conn, "Recovery code issued", username=checked.username, user_id=session.user_id,
                          actor_user_id=session.user_id)
    except ChangedSinceCheckedError:
        refuse_changed_since_checked(session, "master.recovery_code")
    _logger.warning("a new Master recovery code was issued: user=%s", session.user_id)
    return CodeIssued(new_code, True, None)


class CheckedForCodeWrite(namedtuple("CheckedForCodeWrite", "user_id username password_hash session_epoch code_hash")):
    """What a code write by a signed-in Master was checked against (check_for_code_write). Holds hashes: never
    shown or logged."""

    def __repr__(self):
        return "CheckedForCodeWrite(user_id=%r, ...)" % (self.user_id,)


class ChangedSinceCheckedError(Exception):
    """Raised inside a code write's transaction (write_checked_code) when the Master's password, session epoch or
    recovery code changed since the check, so the whole write rolls back; the caller then calls
    refuse_changed_since_checked."""


def check_for_code_write(session, password):
    """For issue_recovery_code and installation_keys.replace_installation_key: the recovery code's hash as it is
    now, read BEFORE the Master's password is checked (so a recovery that commits after this read is seen), then
    the password check itself. Returns CheckedForCodeWrite for write_checked_code."""
    conn = read_connection(session.master_db_path)
    try:
        stored = conn.execute("SELECT code_hash FROM master_recovery WHERE id = 1").fetchone()
    finally:
        conn.close()
    row = _verify_own_password(session, password)
    return CheckedForCodeWrite(session.user_id, row["username"], row["password_hash"], row["session_epoch"],
                               stored["code_hash"] if stored else None)


def write_checked_code(conn, checked, new_code_hash):
    """Inside the caller's write transaction (BEGIN IMMEDIATE), before any other write: re-read the Master's
    password hash, session epoch and the recovery code's hash; raise ChangedSinceCheckedError if any changed
    since `checked`. Then store the new code's hash through the conditional update (row count checked), so no
    code written since the check is ever overwritten."""
    user = conn.execute("SELECT password_hash, session_epoch FROM app_user WHERE user_id = ?",
                        (checked.user_id,)).fetchone()
    stored = conn.execute("SELECT code_hash FROM master_recovery WHERE id = 1").fetchone()
    same = (user is not None and stored is not None and checked.code_hash is not None
            and hmac.compare_digest(user["password_hash"], checked.password_hash)
            and user["session_epoch"] == checked.session_epoch
            and hmac.compare_digest(stored["code_hash"], checked.code_hash))
    if not same or not _use_up_code(conn, checked.code_hash, new_code_hash):
        raise ChangedSinceCheckedError()


def refuse_changed_since_checked(session, permission_code):
    """After ChangedSinceCheckedError rolled the write back: an auth_event 'Denied' row naming the refused action
    (`permission_code`) and the Master, then SessionEndedError (sign in again)."""
    _auth_write(session.master_db_path, lambda conn: _insert_event(
        conn, "Denied", username=session.username, user_id=session.user_id, actor_user_id=session.user_id,
        permission_code=permission_code), session.user_id)
    _logger.warning("refused, the password or recovery code changed since it was checked: user=%s permission=%s",
                    session.user_id, permission_code)
    raise SessionEndedError() from None


class _CodeRefused(Exception):
    """recover_master, change_master_password: the code is not valid in the write transaction, or was replaced
    after it was verified. Raised inside the transaction so everything rolls back; the caller then records it."""


def _use_up_code(conn, verified_hash, new_code_hash):
    """Inside the caller's master transaction: replace the recovery code's hash, but only while it is still the
    hash the caller verified. False (nothing changed) if another recovery or change replaced it first."""
    return conn.execute("UPDATE master_recovery SET code_hash = ?, created_at = ? WHERE id = 1 AND code_hash = ?",
                        (new_code_hash, _iso(_now()), verified_hash)).rowcount == 1


def _replace_code(conn, user_id, old_code, new_code, machine_wrap):
    """Inside the caller's master transaction, after _use_up_code: open the installation key with the old code
    (or, if that copy is damaged, with this computer's DPAPI copy through `machine_wrap`) and re-wrap it with the
    new code (and for this computer when `machine_wrap` is given). Returns (opened, protected_here)."""
    key = key_store.open_with_recovery_code(conn, old_code)
    if key is None:
        key = key_store.open_with_machine_wrap(conn, machine_wrap)
        if key is not None:
            _logger.warning("the ledger key's recovery copy did not open; it was rebuilt from this computer's copy")
    here = False
    if key is not None:
        here = key_store.rewrap_installation_key(conn, key, new_code, machine_wrap, _iso(_now()))
        _insert_event(conn, "Installation key rewrapped", user_id=user_id, actor_user_id=user_id)
    else:
        _logger.error("the Master recovery code is valid but neither copy of the ledger key opened")
    return key is not None, here


def _verify_own_password(session, password):
    """The session user's row if `password` is theirs; otherwise a throttled failure and AuthenticationError."""
    _check_throttle(session.master_db_path, session.username)
    conn = read_connection(session.master_db_path)
    try:
        row = conn.execute("SELECT username, is_active, password_hash, session_epoch FROM app_user "
                           "WHERE user_id = ?", (session.user_id,)).fetchone()
    finally:
        conn.close()
    verified = passwords.verify_password(password, row["password_hash"] if row else _dummy())
    if row is None or row["is_active"] != 1 or not verified:
        _record_failure(session.master_db_path, "Login failed", name=session.username, user_id=session.user_id)
        raise AuthenticationError("The current password is not correct")
    return row


# --- Login and password change ----------------------------------------------------------------

def login(master_db_path, username, password):
    """Return a Session, or raise AuthenticationError / LoginThrottledError."""
    username = str(username or "").strip()
    _check_throttle(master_db_path, username)
    conn = read_connection(master_db_path)
    try:
        row = conn.execute(
            "SELECT user_id, username, first_name, is_master, role, is_active, must_change_password, password_hash, "
            "temp_password_expires_at, session_epoch FROM app_user WHERE username = ?", (username,),
        ).fetchone()
        prompt = row is not None and row["is_master"] != 1 and _admin_made_set_in_use(conn, row["user_id"])
    finally:
        conn.close()
    verified = _verify_typed(password, row)
    if row is None or not verified or row["is_active"] != 1:
        _record_failure(master_db_path, "Login failed", name=username, user_id=row["user_id"] if row else None)
        raise AuthenticationError(INVALID_LOGIN)
    if row["must_change_password"] == 1 and row["temp_password_expires_at"] \
            and _now() >= datetime.fromisoformat(row["temp_password_expires_at"]):
        # Only someone who typed the right temporary password gets here, so this reveals nothing to a guesser.
        _logger.warning("an expired temporary password was used: user=%s", row["user_id"])
        raise AuthenticationError(TEMP_PASSWORD_EXPIRED)
    rehash = passwords.needs_rehash(row["password_hash"])

    def succeed(conn):
        clear_throttle(conn, username)
        _purge_idle_throttles(conn, _now())
        _insert_event(conn, "Login", username=row["username"], user_id=row["user_id"])
        if rehash:
            conn.execute("UPDATE app_user SET password_hash = ? WHERE user_id = ?",
                         (passwords.hash_password(password), row["user_id"]))
    _auth_write(master_db_path, succeed, actor_user_id=row["user_id"])
    return Session(user_id=row["user_id"], username=row["username"], first_name=row["first_name"],
                   is_master=row["is_master"] == 1, legacy_role=row["role"],
                   must_change_password=row["must_change_password"] == 1, master_db_path=str(master_db_path),
                   session_epoch=row["session_epoch"], backup_codes_prompt=bool(prompt))


def change_password(session, old_password, new_password):
    """Change one's own password (the old one must verify). Clears must_change_password and ends every other
    session of the user. Returns the caller's Session under the new epoch; the old object is signed out.

    The Master cannot use this: every Master change needs the recovery code (PW9, change_master_password)."""
    passwords.check_password_policy(new_password, session.username)
    _check_throttle(session.master_db_path, session.username)
    conn = read_connection(session.master_db_path)
    try:
        row = conn.execute("SELECT username, is_active, is_master, password_hash, session_epoch, "
                           "must_change_password, temp_password_expires_at FROM app_user WHERE user_id = ?",
                           (session.user_id,)).fetchone()
    finally:
        conn.close()
    if row is not None and row["session_epoch"] != session.session_epoch:
        raise SessionEndedError()
    if row is not None and row["must_change_password"] == 1 and row["temp_password_expires_at"] \
            and _now() >= datetime.fromisoformat(row["temp_password_expires_at"]):
        raise AuthenticationError(TEMP_PASSWORD_EXPIRED)
    if row is not None and row["is_master"] == 1:
        _deny_master_change(session)
    verified = _verify_typed(old_password, row)
    if row is None or row["is_active"] != 1 or not verified:
        _record_failure(session.master_db_path, "Login failed", name=session.username, user_id=session.user_id)
        raise AuthenticationError("The current password is not correct")
    if old_password == new_password:
        raise ValidationError("Choose a password different from the current one")
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        epoch = apply_new_password(conn, session.user_id, passwords.hash_password(new_password))
        _insert_event(conn, "Password changed", username=row["username"], user_id=session.user_id,
                      actor_user_id=session.user_id)
    return replace(session, must_change_password=False, session_epoch=epoch)


# --- Helpers for the other services -----------------------------------------------------------------

def active_user(session):
    """Re-read the session's user. Inactive or missing: PermissionDeniedError; reset: PasswordChangeRequiredError."""
    conn = read_connection(session.master_db_path)
    try:
        row = conn.execute("SELECT user_id, username, is_active, is_master, must_change_password, session_epoch "
                           "FROM app_user WHERE user_id = ?", (session.user_id,)).fetchone()
    finally:
        conn.close()
    if row is None or row["is_active"] != 1:
        raise PermissionDeniedError(authz.USER_INACTIVE_MESSAGE)
    if row["session_epoch"] != session.session_epoch:
        raise SessionEndedError()
    if row["must_change_password"] == 1:
        raise PasswordChangeRequiredError("Change your password before continuing")
    return row


def require_master(session, permission_code="master"):
    """Allow only the Master; otherwise log a denial to auth_event and raise PermissionDeniedError."""
    user = active_user(session)
    if user["is_master"] != 1:
        _deny_master(session, permission_code)
    return user


MASTER_ONLY = "Only the Master can do this; ask the Master to sign in and do it."


def _deny_master_change(session):
    """The Master asked change_password to skip the recovery code (PW9): logged as a denial, then refused."""
    _deny_master(session, "master.change_password", MASTER_USES_THE_CODE)


def apply_new_password(conn, user_id, password_hash, *, must_change=False, temp_expires_at=None):
    """The one writer of a new password (rule 13), inside the caller's master transaction: stores the hash, sets or
    clears the forced change and the temporary expiry, and adds 1 to session_epoch so every other session of the
    user ends. Returns the new epoch."""
    return conn.execute(
        "UPDATE app_user SET password_hash = ?, must_change_password = ?, temp_password_expires_at = ?, "
        "session_epoch = session_epoch + 1 WHERE user_id = ? RETURNING session_epoch",
        (password_hash, int(must_change), temp_expires_at, user_id)).fetchone()[0]


def backup_code_summary(conn, user_id):
    """(has_ever_had_a_set, codes_left, issued_by) for the user's current backup-code set; codes_left is 0 and
    issued_by None when every set was superseded or none was ever made."""
    ever = conn.execute("SELECT 1 FROM user_backup_code WHERE user_id = ? LIMIT 1", (user_id,)).fetchone() is not None
    current = conn.execute("SELECT MAX(set_id) FROM user_backup_code WHERE user_id = ? AND superseded_at IS NULL",
                           (user_id,)).fetchone()[0]
    if current is None:
        return ever, 0, None
    row = conn.execute("SELECT COUNT(*) - COUNT(used_at) AS remaining, MIN(issued_by) AS maker FROM user_backup_code "
                       "WHERE user_id = ? AND set_id = ?", (user_id, current)).fetchone()
    return True, row["remaining"], row["maker"]


def _admin_made_set_in_use(conn, user_id):
    _ever, _left, maker = backup_code_summary(conn, user_id)
    return maker is not None and maker != user_id


def check_recovery_not_paused(master_db_path):
    """RecoveryPausedError while the installation-wide pause (PW8) runs: a 'Recovery paused' event less than
    PAUSE_WINDOW_SECONDS old."""
    conn = read_connection(master_db_path)
    try:
        row = conn.execute("SELECT MAX(occurred_at) FROM auth_event WHERE event_type = 'Recovery paused'").fetchone()
    finally:
        conn.close()
    if row[0] and (_now() - datetime.fromisoformat(row[0])).total_seconds() < PAUSE_WINDOW_SECONDS:
        raise RecoveryPausedError()


def _deny_master(session, permission_code, message=MASTER_ONLY):
    """Log an installation-level denial (no company file applies) and raise.

    The code goes to auth_event; the person sees `message`, never the code (R27).
    """
    _auth_write(session.master_db_path, lambda conn: _insert_event(
        conn, "Denied", username=session.username, user_id=session.user_id, actor_user_id=session.user_id,
        permission_code=permission_code))
    raise PermissionDeniedError(message)


# --- internals -----------------------------------------------------------------------------------

def _verify_typed(password, row):
    """Check a typed password against the user's row (or a dummy for no row) with exactly one scrypt check, so a
    wrong password costs the same for an unknown user, an inactive one and one with a pending temporary
    password. While a temporary password is pending it is stored without dashes, so what was typed is compared
    with dashes and spaces ignored (L9)."""
    if row is None:
        return passwords.verify_password(password, _dummy())
    pending = row["must_change_password"] == 1 and row["temp_password_expires_at"]
    if pending:
        password = passwords.normalize_temporary_password(password)
    return passwords.verify_password(password, row["password_hash"])


def _dummy():
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = passwords.hash_password(passwords.generate_recovery_code())
    return _dummy_hash


def _insert_event(conn, event_type, *, username=None, user_id=None, actor_user_id=None, permission_code=None,
                  company_id=None):
    conn.execute(
        "INSERT INTO auth_event (occurred_at, event_type, username, user_id, actor_user_id, permission_code, "
        "company_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (_iso(_now()), event_type, username, user_id, actor_user_id, permission_code, company_id),
    )


def _auth_write(master_db_path, work, actor_user_id=None):
    """Run work(conn) in one short master transaction (throttle rows and auth_event).

    Goes through write_transaction, so audit_context is set (to actor_user_id, or no one) and
    cleared there and nowhere else (H4). Excluded from the rule-10 static test by name: it
    records authentication itself.
    """
    with write_transaction(master_db_path, _Actor(actor_user_id)) as conn:
        work(conn)


def throttle_key(secret, name):
    """The login_throttle key for a typed name (R32): HMAC-SHA256 of the stripped, case-folded name under the
    SecretKey `secret`, in hex."""
    return hmac.new(secret.use_for_hmac(), str(name or "").strip().casefold().encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _purge_idle_throttles(conn, now):
    """Delete throttle rows with no failure and no lock in the last THROTTLE_RETENTION_SECONDS (R32)."""
    cutoff = _iso(now - timedelta(seconds=THROTTLE_RETENTION_SECONDS))
    conn.execute("DELETE FROM login_throttle WHERE last_failed_at < ? AND (locked_until IS NULL OR locked_until < ?)",
                 (cutoff, cutoff))


def clear_throttle(conn, name):
    """Remove the throttle row of a name (a success, a reset). Inside the caller's master transaction."""
    secret = _throttle_secret(conn)
    if secret is not None:
        conn.execute("DELETE FROM login_throttle WHERE throttle_key = ?", (throttle_key(secret, name),))


def _throttle_secret(conn, create=False):
    """The installation's throttle secret; made on the first failure (create=True, in a write transaction)."""
    row = conn.execute("SELECT secret FROM throttle_secret WHERE id = 1").fetchone()
    if row is None and create:
        conn.execute("INSERT INTO throttle_secret (id, secret) VALUES (1, ?) ON CONFLICT (id) DO NOTHING",
                     (os.urandom(32),))
        row = conn.execute("SELECT secret FROM throttle_secret WHERE id = 1").fetchone()
    return None if row is None else SecretKey(bytes(row["secret"]))


def _key(conn, name, recovery, create=False):
    """RECOVERY_KEY for Master recovery; otherwise the HMAC of the typed name (None before any secret exists).

    No secret means no failure was ever recorded, so there is nothing to check. Deleting the row by hand would
    orphan the existing locks; that needs the master file in hand, which is R32's stated limit.
    """
    if recovery:
        return RECOVERY_KEY
    secret = _throttle_secret(conn, create)
    return None if secret is None else throttle_key(secret, name)


def _check_throttle(master_db_path, name=None, *, recovery=False):
    conn = read_connection(master_db_path)
    try:
        key = _key(conn, name, recovery)
        row = None if key is None else conn.execute(
            "SELECT locked_until FROM login_throttle WHERE throttle_key = ?", (key,)).fetchone()
    finally:
        conn.close()
    if row is None or not row["locked_until"]:
        return
    remaining = (datetime.fromisoformat(row["locked_until"]) - _now()).total_seconds()
    if remaining > 0:
        raise LoginThrottledError(math.ceil(remaining))


def _lock_seconds(failures):
    if failures < LOCK_AFTER:
        return 0
    return min(BASE_LOCK_SECONDS * 2 ** (failures - LOCK_AFTER), MAX_LOCK_SECONDS)


def _pause_if_spraying(conn, now):
    """PW8: after PAUSE_AFTER_FAILURES recovery failures inside the window (counting only those since the last
    pause began), write 'Recovery paused'; check_recovery_not_paused then refuses every recovery for 15 minutes."""
    since = _iso(now - timedelta(seconds=PAUSE_WINDOW_SECONDS))
    last = conn.execute("SELECT event_id, occurred_at FROM auth_event WHERE event_type = 'Recovery paused' "
                        "ORDER BY event_id DESC LIMIT 1").fetchone()
    after_id = last["event_id"] if last and last["occurred_at"] >= since else 0  # by id: same-second ties count once
    marks = ", ".join("?" * len(RECOVERY_FAILURES))
    failures = conn.execute(f"SELECT COUNT(*) FROM auth_event WHERE event_type IN ({marks}) AND occurred_at >= ? "
                            "AND event_id > ?", (*RECOVERY_FAILURES, since, after_id)).fetchone()[0]
    if failures >= PAUSE_AFTER_FAILURES:
        _insert_event(conn, "Recovery paused")
        _logger.warning("password recovery paused for everyone after %d failed attempts", failures)


def _record_failure(master_db_path, event_type, *, name=None, recovery=False, user_id=None, permission_code=None):
    """Count a failure under the name's key. auth_event and the log name the user id, never the typed name (R32).
    `permission_code` names the refused action in auth_event (change_master_password: master.change_password)."""
    if recovery:
        who = "recovery code"
    else:
        who = "user=unknown username" if user_id is None else "user=" + str(user_id)

    def work(conn):
        key = _key(conn, name, recovery, create=True)
        now = _now()
        _purge_idle_throttles(conn, now)       # first: a row idle for a day starts again at one failure
        row = conn.execute("SELECT failed_count FROM login_throttle WHERE throttle_key = ?", (key,)).fetchone()
        failures = (row["failed_count"] if row else 0) + 1
        seconds = _lock_seconds(failures)
        locked_until = _iso(now + timedelta(seconds=seconds)) if seconds else None
        conn.execute(
            "INSERT INTO login_throttle (throttle_key, failed_count, last_failed_at, locked_until) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (throttle_key) DO UPDATE SET failed_count = excluded.failed_count, "
            "last_failed_at = excluded.last_failed_at, locked_until = excluded.locked_until",
            (key, failures, _iso(now), locked_until),
        )
        _insert_event(conn, event_type, user_id=user_id, permission_code=permission_code)
        if seconds:
            _insert_event(conn, "Locked", user_id=user_id)
        if event_type in RECOVERY_FAILURES:
            _pause_if_spraying(conn, now)
        _logger.warning("%s: %s failures=%d lock_seconds=%d", event_type, who, failures, seconds)
    _auth_write(master_db_path, work)
