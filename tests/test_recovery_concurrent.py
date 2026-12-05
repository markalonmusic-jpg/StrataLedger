"""Master recovery uses up its code in the write transaction that checks it (Codex review 2026-12-04, P1 / DP-05).

Two people recovering with the same code: exactly one wins, the other is refused with nothing changed and an
audit row, and the winner's new recovery code still opens the installation key. The concurrency test is ported
from Codex's phase4-recovery tree (archive/codex_2026-11-28).

The Master's password change (PW9) checks the code and uses it up in one write transaction (follow-up, Planning
12:52): a recovery that commits first refuses the change, and a recovery that starts during the change's check
waits for the change to commit and is then refused. Either way the winner's new code stays valid."""
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

import modules.database as database
from modules.services import auth, installation_keys, key_wrap, passwords
from modules.services.errors import (AuthenticationError, LoginThrottledError, SessionEndedError,
                                     ValidationError)
from modules.services.keys import SecretKey
from tests.authz_world import PASSWORD
from tests.test_key_recovery import _events, _first, _master_session, _opens_with, _row, master_path  # noqa: F401
from tests.test_key_store import FakeMachineWrap

FIRST = "first test recovery passphrase"
SECOND = "second test recovery passphrase"
CHANGED = "changed test master passphrase"


def _refusals(master_path):
    """(event_type, user_id, permission_code) of every 'Recovery failed' row."""
    conn = sqlite3.connect(master_path)
    try:
        return list(conn.execute("SELECT event_type, user_id, permission_code FROM auth_event "
                                 "WHERE event_type = 'Recovery failed' ORDER BY event_id"))
    finally:
        conn.close()


def _code_hash(master_path):
    conn = sqlite3.connect(master_path)
    try:
        return conn.execute("SELECT code_hash FROM master_recovery WHERE id = 1").fetchone()[0]
    finally:
        conn.close()


def _recovery_failures(master_path):
    conn = sqlite3.connect(master_path)
    try:
        row = conn.execute("SELECT failed_count FROM login_throttle WHERE throttle_key = ?",
                           (auth.RECOVERY_KEY,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else 0


def test_only_one_of_two_recoveries_can_use_the_same_current_code(master_path, monkeypatch):
    issued = _first(master_path)
    code = issued.recovery_code
    entered = Barrier(2)
    verify = passwords.verify_recovery_code

    def verified_together(candidate, stored):
        result = verify(candidate, stored)
        entered.wait(timeout=15)
        return result

    monkeypatch.setattr(passwords, "verify_recovery_code", verified_together)

    def recover(new_password):
        try:
            return auth.recover_master(master_path, code, new_password, machine_wrap=FakeMachineWrap())
        except AuthenticationError:
            return None

    test_passphrases = (FIRST, SECOND)
    with ThreadPoolExecutor(max_workers=2) as threads:
        outcomes = list(threads.map(recover, test_passphrases))
    monkeypatch.setattr(passwords, "verify_recovery_code", verify)

    successful = [i for i, result in enumerate(outcomes) if result is not None]
    assert len(successful) == 1
    index = successful[0]
    result = outcomes[index]
    assert auth.login(master_path, "owner", test_passphrases[index]).is_master
    with pytest.raises(AuthenticationError):
        auth.login(master_path, "owner", test_passphrases[1 - index])
    assert _opens_with(master_path, result.recovery_code)
    assert _events(master_path).count("Master recovered") == 1
    assert _events(master_path).count("Recovery failed") == 1


def test_a_single_recovery_works_and_is_audited(master_path):
    code = _first(master_path).recovery_code
    result = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
    assert result.recovery_code != code
    assert auth.login(master_path, "owner", FIRST).is_master
    assert _opens_with(master_path, result.recovery_code)
    assert not _opens_with(master_path, code)
    assert passwords.verify_recovery_code(result.recovery_code, _code_hash(master_path))
    events = _events(master_path)
    assert events.count("Master recovered") == 1
    assert "Recovery failed" not in events


def test_a_used_code_is_refused(master_path):
    code = _first(master_path).recovery_code
    result = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
    stored = _code_hash(master_path)
    with pytest.raises(AuthenticationError):
        auth.recover_master(master_path, code, SECOND, machine_wrap=FakeMachineWrap())
    assert _events(master_path)[-1] == "Recovery failed"
    assert _code_hash(master_path) == stored
    assert auth.login(master_path, "owner", FIRST).is_master
    assert _opens_with(master_path, result.recovery_code)


def test_a_second_attempt_that_checked_before_the_first_committed_is_refused_and_audited(master_path, monkeypatch):
    """Deterministic race: the second attempt verifies the code on its read connection, then the first attempt
    runs to its commit, then the second reaches its write transaction with a code that is already used."""
    code = _first(master_path).recovery_code
    verify = passwords.verify_recovery_code
    first = {}

    def verify_then_let_the_first_finish(candidate, stored):
        result = verify(candidate, stored)
        if not first:
            first["result"] = None      # mark first, so the nested recovery's own check runs unpatched
            first["result"] = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
            first["hash"] = _code_hash(master_path)
            first["events"] = len(_events(master_path))
        return result

    monkeypatch.setattr(passwords, "verify_recovery_code", verify_then_let_the_first_finish)
    with pytest.raises(AuthenticationError):
        auth.recover_master(master_path, code, SECOND, machine_wrap=FakeMachineWrap())
    monkeypatch.setattr(passwords, "verify_recovery_code", verify)

    winner = first["result"]
    assert winner is not None and winner.ledger_key_restored
    assert _code_hash(master_path) == first["hash"]                 # the second attempt changed nothing
    assert passwords.verify_recovery_code(winner.recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, winner.recovery_code)          # the first person's new code still works
    events = _events(master_path)
    assert events[first["events"]:] == ["Recovery failed"]          # audited, and nothing else written
    assert events.count("Master recovered") == 1
    assert _recovery_failures(master_path) == 1                    # it counts toward the recovery throttle
    assert auth.login(master_path, "owner", FIRST).is_master
    with pytest.raises(AuthenticationError):
        auth.login(master_path, "owner", SECOND)
    again = auth.recover_master(master_path, winner.recovery_code, "third test recovery passphrase",
                                machine_wrap=FakeMachineWrap())
    assert _opens_with(master_path, again.recovery_code)


# --- change_master_password (PW9) against a recovery with the same code --------------------------------------

def test_a_normal_master_password_change_still_works_and_is_audited(master_path):
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    result = auth.change_master_password(session, PASSWORD, code, CHANGED, machine_wrap=FakeMachineWrap())
    assert result.ledger_key_restored and result.session.session_epoch > session.session_epoch
    assert _events(master_path)[-3:] == ["Installation key rewrapped", "Recovery code issued",
                                         "Master password changed"]
    assert _refusals(master_path) == []
    assert passwords.verify_recovery_code(result.recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, result.recovery_code) and not _opens_with(master_path, code)
    assert _master_session(master_path, CHANGED).is_master


def test_a_wrong_code_in_a_master_password_change_is_refused_and_names_the_change(master_path):
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    stored, key_row = _code_hash(master_path), _row(master_path)
    with pytest.raises(AuthenticationError, match="recovery code"):
        auth.change_master_password(session, PASSWORD, "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH", CHANGED,
                                    machine_wrap=FakeMachineWrap())
    assert _refusals(master_path) == [("Recovery failed", session.user_id, "master.change_password")]
    assert _recovery_failures(master_path) == 1
    assert (_code_hash(master_path), _row(master_path)) == (stored, key_row)
    assert _opens_with(master_path, code) and _master_session(master_path).is_master


def test_a_recovery_that_commits_before_the_change_writes_refuses_the_change(master_path, monkeypatch):
    """Deterministic: the recovery commits after the change has checked the Master's password and before the
    change's write. The change is refused with an audit row naming it; the recovered code stays valid."""
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    verify_password = passwords.verify_password
    recovered = {}

    def password_checked_then_recovery_commits(candidate, stored):
        result = verify_password(candidate, stored)
        if not recovered:
            recovered["result"] = None
            recovered["result"] = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
            recovered["state"] = (_code_hash(master_path), _row(master_path), len(_events(master_path)))
        return result

    monkeypatch.setattr(passwords, "verify_password", password_checked_then_recovery_commits)
    with pytest.raises(AuthenticationError, match="recovery code"):
        auth.change_master_password(session, PASSWORD, code, CHANGED, machine_wrap=FakeMachineWrap())
    monkeypatch.setattr(passwords, "verify_password", verify_password)

    winner = recovered["result"]
    code_hash, key_row, events_before = recovered["state"]
    assert (_code_hash(master_path), _row(master_path)) == (code_hash, key_row)     # nothing else changed
    assert _events(master_path)[events_before:] == ["Recovery failed"]
    assert _refusals(master_path) == [("Recovery failed", session.user_id, "master.change_password")]
    assert passwords.verify_recovery_code(winner.recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, winner.recovery_code)                           # the recovered code works
    assert _master_session(master_path, FIRST).is_master
    with pytest.raises(AuthenticationError):
        _master_session(master_path, CHANGED)


def test_a_recovery_started_during_the_changes_code_check_waits_for_it_and_is_refused(master_path, monkeypatch):
    """The change checks the code inside its write transaction (BEGIN IMMEDIATE), so a recovery that starts while
    the change is checking cannot commit in between: it waits for the change's commit, then its own conditional
    update matches no row and it is refused. The change's new code stays valid."""
    monkeypatch.setattr(database, "BUSY_TIMEOUT_MS", 30_000)    # the waiting recovery must not time out
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    verify = passwords.verify_recovery_code
    main = threading.current_thread()
    recovery = {}

    def recover():
        try:
            recovery["result"] = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
        except AuthenticationError as error:
            recovery["error"] = error

    def checked_while_a_recovery_starts(candidate, stored):
        result = verify(candidate, stored)
        if threading.current_thread() is main and "thread" not in recovery:
            recovery["thread"] = threading.Thread(target=recover)
            recovery["thread"].start()
            recovery["thread"].join(timeout=3)      # enough for a recovery that is not blocked to commit
        return result

    monkeypatch.setattr(passwords, "verify_recovery_code", checked_while_a_recovery_starts)
    changed = auth.change_master_password(session, PASSWORD, code, CHANGED, machine_wrap=FakeMachineWrap())
    recovery["thread"].join(timeout=60)
    monkeypatch.setattr(passwords, "verify_recovery_code", verify)

    assert not recovery["thread"].is_alive()
    assert "result" not in recovery and isinstance(recovery["error"], AuthenticationError)
    assert _events(master_path).count("Master password changed") == 1
    assert _events(master_path).count("Master recovered") == 0
    assert _refusals(master_path) == [("Recovery failed", None, None)]              # the recovery's refusal
    assert passwords.verify_recovery_code(changed.recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, changed.recovery_code)
    assert _master_session(master_path, CHANGED).is_master
    with pytest.raises(AuthenticationError):
        _master_session(master_path, FIRST)


# --- issue_recovery_code and replace_installation_key against a recovery (follow-up 2, owner 15:45) ---------

def _denials(master_path):
    """(user_id, permission_code) of every 'Denied' row."""
    conn = sqlite3.connect(master_path)
    try:
        return list(conn.execute("SELECT user_id, permission_code FROM auth_event WHERE event_type = 'Denied' "
                                 "ORDER BY event_id"))
    finally:
        conn.close()


def _state(master_path):
    """Everything a refused write must leave as it was: the code hash, the key row, the Master's password row,
    and how many auth_event rows exist."""
    conn = sqlite3.connect(master_path)
    try:
        user = conn.execute("SELECT * FROM app_user WHERE is_master = 1").fetchone()
        keys_rows = list(conn.execute("SELECT * FROM installation_key ORDER BY id"))
    finally:
        conn.close()
    return _code_hash(master_path), keys_rows, user, len(_events(master_path))


def _recovery_after_the_password_check(monkeypatch, master_path, code):
    """Patch the password check so that, the first time it passes, a recovery with `code` commits."""
    verify_password = passwords.verify_password
    recovered = {}

    def password_checked_then_recovery_commits(candidate, stored):
        result = verify_password(candidate, stored)
        if not recovered:
            recovered["result"] = None
            recovered["result"] = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
            recovered["state"] = _state(master_path)
        return result

    monkeypatch.setattr(passwords, "verify_password", password_checked_then_recovery_commits)
    return recovered


def _lose_the_key_here(master_path, *, damage_recovery_copy=False):
    """No DPAPI copy on this computer; optionally a recovery copy that no code opens (a different salt)."""
    conn = sqlite3.connect(master_path)
    conn.execute("UPDATE installation_key SET machine_blob = NULL, machine_wrapped_at = NULL WHERE is_active = 1")
    if damage_recovery_copy:
        conn.execute("UPDATE installation_key SET recovery_salt = ? WHERE is_active = 1", (bytes(range(16)),))
    conn.commit()
    conn.close()


def test_a_normal_recovery_code_issue_still_works_and_is_audited(master_path):
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    issued = auth.issue_recovery_code(session, PASSWORD, machine_wrap=FakeMachineWrap())
    assert _events(master_path)[-2:] == ["Installation key rewrapped", "Recovery code issued"]
    assert _denials(master_path) == []
    assert passwords.verify_recovery_code(issued.recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, issued.recovery_code) and not _opens_with(master_path, code)


def test_a_recovery_that_commits_after_the_issues_password_check_refuses_the_issue(master_path, monkeypatch):
    """Deterministic: a recovery commits between issue_recovery_code's password check and its write. The issue is
    refused (sign in again) with an audit row naming it; the recovered code still opens the key."""
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    recovered = _recovery_after_the_password_check(monkeypatch, master_path, code)
    with pytest.raises(SessionEndedError, match="Sign in again"):
        auth.issue_recovery_code(session, PASSWORD, machine_wrap=FakeMachineWrap())
    monkeypatch.undo()

    code_hash, key_rows, user, events_before = recovered["state"]
    assert _state(master_path)[:3] == (code_hash, key_rows, user)                   # nothing else changed
    assert _events(master_path)[events_before:] == ["Denied"]
    assert _denials(master_path) == [(session.user_id, "master.recovery_code")]
    winner = recovered["result"]
    assert passwords.verify_recovery_code(winner.recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, winner.recovery_code)                           # the recovered code works
    assert _master_session(master_path, FIRST).is_master


def _key_check_then_recovery_commits(monkeypatch, master_path, code):
    """Patch replace_installation_key's own "is the key lost here?" check (outside its write) so that a recovery
    with `code` commits right after it: between the replacement's checks and its write."""
    opens_here = installation_keys._key_opens_here
    recovered = {}

    def checked_then_recovery_commits(path, machine_wrap):
        result = opens_here(path, machine_wrap)
        if not recovered:
            recovered["result"] = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
            recovered["state"] = _state(master_path)
        return result

    monkeypatch.setattr(installation_keys, "_key_opens_here", checked_then_recovery_commits)
    return recovered


def test_a_recovery_that_restores_the_key_during_a_replacement_is_kept_by_the_key_lost_check(master_path,
                                                                                               monkeypatch):
    """Probe, item 2: the recovery copy opens, so the recovery re-wraps the key for this computer; the
    replacement's in-transaction "key still lost" check refuses it and nothing it carried is written."""
    code = _first(master_path).recovery_code
    _lose_the_key_here(master_path)
    session = _master_session(master_path)
    recovered = _key_check_then_recovery_commits(monkeypatch, master_path, code)
    with pytest.raises(ValidationError, match="not lost"):
        installation_keys.replace_installation_key(session, PASSWORD, confirm_text=installation_keys.CONFIRM_PHRASE,
                                                   machine_wrap=FakeMachineWrap())
    monkeypatch.undo()

    winner = recovered["result"]
    assert winner.ledger_key_restored
    code_hash, key_rows, user, events_before = recovered["state"]
    assert _state(master_path) == (code_hash, key_rows, user, events_before)       # nothing at all written
    assert passwords.verify_recovery_code(winner.recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, winner.recovery_code)


def test_a_recovery_that_cannot_restore_the_key_during_a_replacement_refuses_the_replacement(master_path,
                                                                                              monkeypatch):
    """Probe, item 2: the recovery copy is damaged too, so the recovery resets the password and issues a new code
    but cannot restore the key; the key is still lost, so only the replacement's own guard (password, epoch and
    code hash re-read in the write) stops it from overwriting the recovered person's code."""
    code = _first(master_path).recovery_code
    monkeypatch.setattr(key_wrap, "new_secret_key", lambda: SecretKey(bytes(range(100, 132))))  # a new key
    _lose_the_key_here(master_path, damage_recovery_copy=True)
    session = _master_session(master_path)
    recovered = _key_check_then_recovery_commits(monkeypatch, master_path, code)
    with pytest.raises(SessionEndedError, match="Sign in again"):
        installation_keys.replace_installation_key(session, PASSWORD, confirm_text=installation_keys.CONFIRM_PHRASE,
                                                   machine_wrap=FakeMachineWrap())
    monkeypatch.undo()

    winner = recovered["result"]
    assert not winner.ledger_key_restored
    code_hash, key_rows, user, events_before = recovered["state"]
    assert _state(master_path)[:3] == (code_hash, key_rows, user)                   # nothing else changed
    assert _events(master_path)[events_before:] == ["Denied"]
    assert _denials(master_path) == [(session.user_id, installation_keys.PERMISSION)]
    assert passwords.verify_recovery_code(winner.recovery_code, _code_hash(master_path))
    assert _master_session(master_path, FIRST).is_master


def test_after_five_wrong_codes_in_a_master_password_change_even_the_right_code_waits(master_path):
    """Item 4: the change's recovery throttle. Five wrong codes lock it; the right code is then refused with the
    wait message and nothing changes."""
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    for _ in range(auth.LOCK_AFTER):
        with pytest.raises(AuthenticationError, match="recovery code"):
            auth.change_master_password(session, PASSWORD, "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF-GGGG-HHHH", CHANGED,
                                        machine_wrap=FakeMachineWrap())
    before = _state(master_path)
    with pytest.raises(LoginThrottledError, match="try again in"):
        auth.change_master_password(session, PASSWORD, code, CHANGED, machine_wrap=FakeMachineWrap())
    assert _state(master_path) == before
    assert _opens_with(master_path, code)
    assert _master_session(master_path).is_master


def test_a_recovery_that_commits_just_before_the_issues_write_opens_refuses_the_issue(master_path, monkeypatch):
    """The last window before the write: every check outside the transaction has passed, then a recovery commits,
    then the issue's write transaction opens. Only the re-read inside the transaction can see it."""
    code = _first(master_path).recovery_code
    session = _master_session(master_path)
    real_write_transaction = auth.write_transaction
    recovered = {}

    def recovery_commits_first(path, actor):
        if not recovered:
            recovered["result"] = None                  # the recovery's own write goes straight through
            recovered["result"] = auth.recover_master(master_path, code, FIRST, machine_wrap=FakeMachineWrap())
            recovered["state"] = _state(master_path)
        return real_write_transaction(path, actor)

    monkeypatch.setattr(auth, "write_transaction", recovery_commits_first)
    with pytest.raises(SessionEndedError, match="Sign in again"):
        auth.issue_recovery_code(session, PASSWORD, machine_wrap=FakeMachineWrap())
    monkeypatch.setattr(auth, "write_transaction", real_write_transaction)

    code_hash, key_rows, user, events_before = recovered["state"]
    assert _state(master_path)[:3] == (code_hash, key_rows, user)
    assert _events(master_path)[events_before:] == ["Denied"]
    assert passwords.verify_recovery_code(recovered["result"].recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, recovered["result"].recovery_code)


# --- follow-up 3 (owner 20:25, rcvv2 breaks i and e) ------------------------------------------------------------

def test_a_second_windows_issue_between_the_first_windows_password_check_and_code_read_refuses_the_first(
        master_path, monkeypatch):
    """The same Master issues a code from two windows. Window B's issue commits right after window A's password
    check, so a code read placed after that check would see B's code and A would overwrite it. A must be refused
    (its code hash was read before the password check) and B's code must still open the key."""
    _first(master_path)
    window_a, window_b = _master_session(master_path), _master_session(master_path)
    verify_password = passwords.verify_password
    other = {}

    def a_checked_then_b_issues(candidate, stored):
        result = verify_password(candidate, stored)
        if not other:                                   # window A's password check only
            other["result"] = None                      # window B's own check goes straight through
            other["result"] = auth.issue_recovery_code(window_b, PASSWORD, machine_wrap=FakeMachineWrap())
            other["state"] = _state(master_path)
        return result

    monkeypatch.setattr(passwords, "verify_password", a_checked_then_b_issues)
    with pytest.raises(SessionEndedError, match="Sign in again"):
        auth.issue_recovery_code(window_a, PASSWORD, machine_wrap=FakeMachineWrap())
    monkeypatch.undo()

    code_hash, key_rows, user, events_before = other["state"]
    assert _state(master_path)[:3] == (code_hash, key_rows, user)                   # nothing else changed
    assert _events(master_path)[events_before:] == ["Denied"]
    assert _denials(master_path) == [(window_a.user_id, "master.recovery_code")]
    assert _events(master_path).count("Recovery code issued") == 1
    assert passwords.verify_recovery_code(other["result"].recovery_code, _code_hash(master_path))
    assert _opens_with(master_path, other["result"].recovery_code)                 # window B's code works


def test_a_code_only_change_during_a_replacement_refuses_the_replacement(master_path, monkeypatch):
    """The key is lost here. Between replace_installation_key's checks and its write, only the recovery code's hash
    changes (a direct write; the Master's password hash is unchanged). The replacement's guard re-reads the code
    hash too, so it is refused with its own audit row and the changed hash is kept."""
    _first(master_path)
    monkeypatch.setattr(key_wrap, "new_secret_key", lambda: SecretKey(bytes(range(100, 132))))  # a new key
    _lose_the_key_here(master_path)
    session = _master_session(master_path)
    opens_here = installation_keys._key_opens_here
    changed = {}

    def checked_then_only_the_code_changes(path, machine_wrap):
        result = opens_here(path, machine_wrap)
        if not changed:
            changed["password"] = _row_password_hash(master_path)
            conn = sqlite3.connect(master_path)
            conn.execute("UPDATE master_recovery SET code_hash = ? WHERE id = 1",
                         (passwords.hash_recovery_code(passwords.generate_recovery_code()),))
            conn.commit()
            conn.close()
            changed["state"] = _state(master_path)
        return result

    monkeypatch.setattr(installation_keys, "_key_opens_here", checked_then_only_the_code_changes)
    with pytest.raises(SessionEndedError, match="Sign in again"):
        installation_keys.replace_installation_key(session, PASSWORD, confirm_text=installation_keys.CONFIRM_PHRASE,
                                                   machine_wrap=FakeMachineWrap())
    monkeypatch.undo()

    code_hash, key_rows, user, events_before = changed["state"]
    assert _row_password_hash(master_path) == changed["password"]                  # only the code changed
    assert _state(master_path)[:3] == (code_hash, key_rows, user)                   # nothing else changed
    assert _events(master_path)[events_before:] == ["Denied"]
    assert _denials(master_path) == [(session.user_id, installation_keys.PERMISSION)]


def _row_password_hash(master_path):
    conn = sqlite3.connect(master_path)
    try:
        return conn.execute("SELECT password_hash FROM app_user WHERE is_master = 1").fetchone()[0]
    finally:
        conn.close()
