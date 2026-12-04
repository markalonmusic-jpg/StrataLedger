"""Master recovery uses up its code in the write transaction that checks it (Codex review 2026-12-04, P1 / DP-05).

Two people recovering with the same code: exactly one wins, the other is refused with nothing changed and an
audit row, and the winner's new recovery code still opens the installation key. The concurrency test is ported
from Codex's phase4-recovery tree (archive/codex_2026-11-28)."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from modules.services import auth, passwords
from modules.services.errors import AuthenticationError
from tests.test_key_recovery import _events, _first, _opens_with, master_path  # noqa: F401
from tests.test_key_store import FakeMachineWrap

FIRST = "first test recovery passphrase"
SECOND = "second test recovery passphrase"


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
