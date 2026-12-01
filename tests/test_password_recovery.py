"""Step 2.8a: password recovery (PW1-PW11; docs/password_recovery_design.md sections 1-5 and 10).

Every password, temporary password, backup code and recovery code in this file is made up for the test.
Scrypt is made cheap (N=16) so the 10-checks-per-attempt rule stays fast to test; the rule's shape is unchanged.
"""
import inspect
import logging
import re
import sqlite3
from datetime import timedelta

import pytest

from modules.services import auth, backup_codes, key_store, logging_setup, passwords, users
from modules.services.errors import (
    AuthenticationError, LoginThrottledError, PasswordChangeRequiredError, PermissionDeniedError,
    RecoveryPausedError, SaveFailedError, SessionEndedError, ValidationError,
)
from tests.authz_world import PASSWORD, world  # noqa: F401  (fixture)
from tests.test_auth import all_master_text
from tests.test_phase1_signin_matrix import SUMMIT, WESTLINE, install_role

NEW = "a brand new passphrase"
NEWER = "an even newer passphrase"
NEUTRAL = "That username and code do not match. Check the code and try again."
TEMP_RE = re.compile(r"^[A-Z2-7]{4}(-[A-Z2-7]{4}){3}$")
CODE_RE = re.compile(r"^[A-Z2-7]{5}-[A-Z2-7]{5}$")


@pytest.fixture(autouse=True)
def cheap_scrypt(monkeypatch):
    monkeypatch.setattr(passwords, "N", 2 ** 4)


@pytest.fixture
def clock(monkeypatch):
    state = {"now": auth._now()}
    monkeypatch.setattr(auth, "_now", lambda: state["now"])
    return lambda seconds: state.__setitem__("now", state["now"] + timedelta(seconds=seconds))


@pytest.fixture
def log_file(tmp_path):
    path = tmp_path / "Logs" / "strataledger.log"
    logger = logging_setup.configure_logging(path)
    yield path
    for handler in list(logger.handlers):
        if getattr(handler, "baseFilename", None) == str(path.resolve()):
            logger.removeHandler(handler)
            handler.close()


@pytest.fixture
def org(world):
    """Summit (PARENT) with its Admin 'boss', an Accountant 'ann' (Summit only) and the Master 'owner'."""
    install_role(world, SUMMIT, "Admin")
    install_role(world, SUMMIT, "Accountant")
    install_role(world, WESTLINE, "Accountant")
    boss = world.user("boss")
    world.grant(boss, SUMMIT, "Admin")
    ann = world.user("ann")
    world.grant(ann, SUMMIT, "Accountant")
    owner = world.user("owner", master=True)
    return {"w": world, "boss": boss, "ann": ann, "owner": owner,
            "s": lambda user_id: world.session(user_id)}


def master_exec(world, sql, params=()):
    conn = sqlite3.connect(world.master)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def user_row(world, user_id):
    return world.master_rows("SELECT * FROM app_user WHERE user_id = ?", (user_id,))[0]


def event_types(world):
    return [e["event_type"] for e in world.master_rows("SELECT event_type FROM auth_event ORDER BY event_id")]


# --- schema ------------------------------------------------------------------------------------------------

def test_app_user_has_the_two_area_18_columns_and_nothing_else_new(world):
    columns = {r["name"]: r for r in world.master_rows("SELECT * FROM pragma_table_info('app_user')")}
    assert columns["temp_password_expires_at"]["type"] == "TEXT" and columns["temp_password_expires_at"]["notnull"] == 0
    assert columns["session_epoch"]["type"] == "INTEGER" and columns["session_epoch"]["notnull"] == 1
    assert columns["session_epoch"]["dflt_value"] == "0"
    assert "credential_epoch" not in columns


def test_user_backup_code_rows_are_append_only_except_used_and_superseded(org):
    w = org["w"]
    backup_codes.issue_set_for(org["s"](org["owner"]), org["ann"])
    assert len(w.master_rows("SELECT * FROM user_backup_code")) == 10
    for sql in ("DELETE FROM user_backup_code",
                "UPDATE user_backup_code SET code_hash = 'x'",
                "UPDATE user_backup_code SET issued_by = 99",
                "UPDATE user_backup_code SET slot = slot + 10"):
        with pytest.raises(sqlite3.DatabaseError):
            master_exec(w, sql)
    master_exec(w, "UPDATE user_backup_code SET used_at = '2026-01-01T00:00:00+00:00' WHERE slot = 1")
    with pytest.raises(sqlite3.DatabaseError):                    # set once
        master_exec(w, "UPDATE user_backup_code SET used_at = '2026-02-02T00:00:00+00:00' WHERE slot = 1")
    master_exec(w, "UPDATE user_backup_code SET superseded_at = '2026-01-01T00:00:00+00:00' WHERE slot = 2")


def test_user_reset_password_is_a_sensitive_company_permission_held_by_admin(org):
    from modules.services import permissions
    permission = permissions.PERMISSIONS["user.reset_password"]
    assert (permission.module, permission.is_sensitive) == ("Company", True)
    w = org["w"]
    assert w.rows(SUMMIT, "SELECT 1 FROM role_permission WHERE role_code = 'Admin' "
                          "AND permission_code = 'user.reset_password'")
    assert "user.reset_password" not in permissions.AGENT_ALLOWED


# --- PW1, PW4: the generated temporary password ---------------------------------------------------------------

def test_reset_takes_no_typed_password_and_generates_one(org, clock):
    assert "new_password" not in inspect.signature(users.reset_password).parameters
    first = users.reset_password(org["s"](org["owner"]), org["ann"])
    second = users.reset_password(org["s"](org["owner"]), org["ann"])
    assert TEMP_RE.match(first.temporary_password)
    assert first.temporary_password != second.temporary_password


def test_temporary_password_signs_in_and_forces_a_change_before_anything_else(org, clock):
    result = users.reset_password(org["s"](org["boss"]), org["ann"])
    row = user_row(org["w"], org["ann"])
    assert row["must_change_password"] == 1
    assert row["temp_password_expires_at"] == result.expires_at
    assert result.expires_at == (auth._now() + timedelta(hours=72)).isoformat(timespec="seconds")
    session = auth.login(org["w"].master, "ann", result.temporary_password)
    assert session.must_change_password
    with pytest.raises(PasswordChangeRequiredError):
        users.own_profile(session)
    new_session = auth.change_password(session, result.temporary_password, NEW)
    assert user_row(org["w"], org["ann"])["temp_password_expires_at"] is None
    assert users.own_profile(new_session)["username"] == "ann"


def test_temporary_password_expires_after_72_hours(org, clock):
    result = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    clock(71 * 3600 + 59 * 60)
    assert auth.login(org["w"].master, "ann", result.temporary_password).must_change_password
    clock(2 * 60)                                       # now past 72 hours
    with pytest.raises(AuthenticationError) as expired:
        auth.login(org["w"].master, "ann", result.temporary_password)
    assert str(expired.value) == "This temporary password has expired. Ask your administrator for a new one."
    with pytest.raises(AuthenticationError) as guess:   # a wrong password learns nothing about the expiry
        auth.login(org["w"].master, "ann", "not the password")
    assert str(guess.value) == auth.INVALID_LOGIN
    assert org["w"].master_rows("SELECT * FROM login_throttle")[0]["failed_count"] == 1   # the guess only


# --- PW2, PW3, test 8: who may reset whom ------------------------------------------------------------------------

def test_an_admin_resets_a_user_of_only_their_company_and_the_master_resets_anyone(org):
    users.reset_password(org["s"](org["boss"]), org["ann"])
    users.reset_password(org["s"](org["owner"]), org["ann"])
    users.reset_password(org["s"](org["owner"]), org["boss"])


def test_only_the_master_resets_an_admin_or_the_master_and_nobody_resets_themselves(org):
    w = org["w"]
    other_admin = w.user("boss2")
    w.grant(other_admin, SUMMIT, "Admin")
    with pytest.raises(PermissionDeniedError):
        users.reset_password(org["s"](org["boss"]), other_admin)
    with pytest.raises(PermissionDeniedError):
        users.reset_password(org["s"](org["boss"]), org["owner"])
    with pytest.raises(ValidationError):
        users.reset_password(org["s"](org["owner"]), org["owner"])
    with pytest.raises(ValidationError):
        users.reset_password(org["s"](org["boss"]), org["boss"])


def test_a_role_without_user_reset_password_cannot_reset_even_with_users_manage(org):
    w = org["w"]
    w.role(SUMMIT, "HR", ["company.users.manage"])
    hr = w.user("hr")
    w.grant(hr, SUMMIT, "HR")
    with pytest.raises(PermissionDeniedError):
        users.reset_password(org["s"](hr), org["ann"])
    w.grant_permission(SUMMIT, "HR", "user.reset_password")
    users.reset_password(org["s"](hr), org["ann"])
    clerk = w.user("clerk")
    w.grant(clerk, SUMMIT, "Accountant")
    with pytest.raises(PermissionDeniedError):
        users.reset_password(org["s"](clerk), org["ann"])


def test_an_admin_cannot_reset_a_user_in_two_companies_but_the_master_can(org):
    w = org["w"]
    jamie = w.user("jamie")
    w.grant(jamie, SUMMIT, "Accountant")
    w.grant(jamie, WESTLINE, "Accountant")
    with pytest.raises(PermissionDeniedError):
        users.reset_password(org["s"](org["boss"]), jamie)
    users.reset_password(org["s"](org["owner"]), jamie)


def test_a_user_who_joins_a_second_company_is_refused_on_the_next_reset(org):
    users.reset_password(org["s"](org["boss"]), org["ann"])
    org["w"].grant(org["ann"], WESTLINE, "Accountant")
    with pytest.raises(PermissionDeniedError):
        users.reset_password(org["s"](org["boss"]), org["ann"])


def test_a_user_with_no_company_is_not_an_admins_to_reset(org):
    loner = org["w"].user("loner")
    with pytest.raises(PermissionDeniedError):
        users.reset_password(org["s"](org["boss"]), loner)


# --- PW5, PW7: backup codes -----------------------------------------------------------------------------------

def test_backup_codes_are_ten_unique_base32_codes_stored_only_as_salted_scrypt(org):
    issued = backup_codes.issue_set_for(org["s"](org["owner"]), org["ann"])
    assert len(issued.codes) == len(set(issued.codes)) == 10
    assert all(CODE_RE.match(code) for code in issued.codes)
    rows = org["w"].master_rows("SELECT * FROM user_backup_code ORDER BY slot")
    assert [r["slot"] for r in rows] == list(range(1, 11))
    assert len({r["code_hash"] for r in rows}) == 10
    assert all(r["code_hash"].startswith("scrypt$") and r["used_at"] is None and r["issued_by"] == org["owner"]
               for r in rows)
    text = all_master_text(org["w"])
    assert all(code not in text and code.replace("-", "") not in text for code in issued.codes)


def test_a_backup_code_works_once_with_any_case_spacing_and_dash(org):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    code = issued.codes[3]
    messy = " " + code.replace("-", "").lower()[:4] + " " + code.replace("-", "").lower()[4:] + " "
    result = backup_codes.recover_with_code(org["w"].master, "ann", messy, NEW)
    assert result.codes_left == 9 and result.warning is None
    assert auth.login(org["w"].master, "ann", NEW).must_change_password is False
    with pytest.raises(AuthenticationError) as again:
        backup_codes.recover_with_code(org["w"].master, "ann", code, NEWER)
    assert str(again.value) == NEUTRAL
    with pytest.raises(AuthenticationError):
        auth.login(org["w"].master, "ann", NEWER)


def test_using_codes_warns_at_two_left_and_the_used_slot_is_marked(org):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    for position in range(8):
        result = backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[position], NEW)
    assert result.codes_left == 2 and "new set" in result.warning
    assert len(org["w"].master_rows("SELECT 1 FROM user_backup_code WHERE used_at IS NOT NULL")) == 8
    assert backup_codes.status(auth.login(org["w"].master, "ann", NEW))["codes_left"] == 2


def test_recovery_by_code_sets_the_policy_checked_password_and_clears_a_forced_change(org):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    for bad in ("short", " " * 12, "ANN"):
        with pytest.raises(ValidationError):
            backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], bad)
    assert org["w"].master_rows("SELECT 1 FROM user_backup_code WHERE used_at IS NOT NULL") == []
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)
    row = user_row(org["w"], org["ann"])
    assert row["must_change_password"] == 0 and row["temp_password_expires_at"] is None


def test_wrong_codes_superseded_codes_and_codes_of_another_user_fail(org):
    old = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    new = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    other = org["w"].user("bob")
    org["w"].grant(other, SUMMIT, "Accountant")
    bobs = backup_codes.issue_set_for(org["s"](org["boss"]), other)
    for username, code in (("ann", "AAAAA-AAAAA"), ("ann", old.codes[0]), ("ann", bobs.codes[0]),
                           ("bob", new.codes[0])):
        with pytest.raises(AuthenticationError) as failed:
            backup_codes.recover_with_code(org["w"].master, username, code, NEW)
        assert str(failed.value) == NEUTRAL
    backup_codes.recover_with_code(org["w"].master, "ann", new.codes[0], NEW)


def test_reissue_supersedes_the_whole_old_set_and_is_audited(org):
    old = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    new = backup_codes.issue_own_set(org["s"](org["ann"]), PASSWORD)
    rows = org["w"].master_rows("SELECT set_id, superseded_at, issued_by FROM user_backup_code")
    assert len(rows) == 20 and len({r["set_id"] for r in rows}) == 2
    assert sum(r["superseded_at"] is not None for r in rows) == 10
    for code in (old.codes[0], old.codes[9]):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(org["w"].master, "ann", code, NEW)
    assert event_types(org["w"]).count("Backup codes issued") == 2
    backup_codes.recover_with_code(org["w"].master, "ann", new.codes[0], NEW)


def test_own_reissue_needs_the_current_password_and_the_master_has_no_codes(org):
    with pytest.raises(AuthenticationError):
        backup_codes.issue_own_set(org["s"](org["ann"]), "not the password")
    with pytest.raises(ValidationError):
        backup_codes.issue_own_set(org["s"](org["owner"]), PASSWORD)
    with pytest.raises(ValidationError):
        backup_codes.issue_set_for(org["s"](org["owner"]), org["owner"])
    with pytest.raises(PermissionDeniedError):
        backup_codes.issue_set_for(org["s"](org["boss"]), org["owner"])


def test_the_first_set_is_the_users_own_after_the_first_forced_change(org):
    reset = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    session = auth.login(org["w"].master, "ann", reset.temporary_password)
    assert backup_codes.status(auth.change_password(session, reset.temporary_password, NEW))["needs_first_set"]
    session = auth.login(org["w"].master, "ann", NEW)
    with pytest.raises(AuthenticationError):
        backup_codes.issue_own_set(session, "not the password")
    first = backup_codes.issue_own_set(session, NEW)
    assert len(first.codes) == 10
    status = backup_codes.status(session)
    assert status["needs_first_set"] is False and status["made_by_other"] is False


def test_a_reset_by_an_admin_can_only_reissue_for_a_user_they_may_reset(org):
    org["w"].grant(org["ann"], WESTLINE, "Accountant")
    with pytest.raises(PermissionDeniedError):
        backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])


def test_reset_with_new_backup_codes_on_is_atomic_and_audited(org):
    old = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    result = users.reset_password(org["s"](org["boss"]), org["ann"])          # on by default
    assert len(result.backup_codes) == 10
    for code in (old.codes[0], old.codes[9]):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(org["w"].master, "ann", code, NEW)
    assert event_types(org["w"])[-3:] == ["Temporary password issued", "Password reset", "Backup codes issued"] or \
        {"Temporary password issued", "Backup codes issued"} <= set(event_types(org["w"]))
    backup_codes.recover_with_code(org["w"].master, "ann", result.backup_codes[0], NEW)


def test_a_failure_while_making_the_codes_undoes_the_reset(org):
    old = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    before_events = len(event_types(org["w"]))
    master_exec(org["w"], "CREATE TRIGGER boom BEFORE INSERT ON user_backup_code BEGIN "
                          "SELECT RAISE(ABORT, 'x'); END")
    with pytest.raises(SaveFailedError):
        users.reset_password(org["s"](org["boss"]), org["ann"])
    row = user_row(org["w"], org["ann"])
    assert row["must_change_password"] == 0 and row["temp_password_expires_at"] is None
    auth.login(org["w"].master, "ann", PASSWORD)                    # the old password still works
    assert len(event_types(org["w"])) == before_events + 1          # only that login
    master_exec(org["w"], "DROP TRIGGER boom")
    backup_codes.recover_with_code(org["w"].master, "ann", old.codes[0], NEW)   # the old set still works


def test_reset_with_new_backup_codes_off_leaves_the_old_codes_valid(org):
    old = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    result = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    assert result.backup_codes is None
    assert "Backup codes issued" not in event_types(org["w"])[event_types(org["w"]).index("Temporary password issued"):]
    backup_codes.recover_with_code(org["w"].master, "ann", old.codes[0], NEW)


# --- PW11: the prompt for an admin-made set ------------------------------------------------------------------

def test_login_prompts_for_an_admin_made_set_until_the_user_makes_their_own(org):
    reset = users.reset_password(org["s"](org["boss"]), org["ann"])
    session = auth.login(org["w"].master, "ann", reset.temporary_password)
    assert session.backup_codes_prompt and session.must_change_password
    session = auth.change_password(session, reset.temporary_password, NEW)
    assert auth.login(org["w"].master, "ann", NEW).backup_codes_prompt         # "Later": signs in, prompt returns
    assert auth.login(org["w"].master, "ann", NEW).backup_codes_prompt
    backup_codes.issue_own_set(auth.login(org["w"].master, "ann", NEW), NEW)
    assert auth.login(org["w"].master, "ann", NEW).backup_codes_prompt is False


def test_no_prompt_for_a_set_the_user_made_or_for_a_user_with_no_set(org):
    assert auth.login(org["w"].master, "ann", PASSWORD).backup_codes_prompt is False
    backup_codes.issue_own_set(auth.login(org["w"].master, "ann", PASSWORD), PASSWORD)
    assert auth.login(org["w"].master, "ann", PASSWORD).backup_codes_prompt is False
    backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    assert auth.login(org["w"].master, "ann", PASSWORD).backup_codes_prompt is True


# --- PW8: abuse limits ----------------------------------------------------------------------------------------

def test_five_wrong_codes_lock_that_username_the_cooling_off_doubles_and_success_clears(org, clock):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    for _ in range(5):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(org["w"].master, "ann", "AAAAA-AAAAA", NEW)
    with pytest.raises(LoginThrottledError) as locked:
        backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)     # even a right code
    assert locked.value.retry_after == 30
    clock(31)
    with pytest.raises(AuthenticationError):
        backup_codes.recover_with_code(org["w"].master, "ann", "AAAAA-AAAAA", NEW)
    with pytest.raises(LoginThrottledError) as doubled:
        backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)
    assert doubled.value.retry_after == 60
    clock(61)
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)
    for _ in range(4):                                         # the per-account key was cleared by the success
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(org["w"].master, "ann", "AAAAA-AAAAA", NEW)


def test_password_sign_in_and_backup_code_attempts_are_counted_apart(org, clock):
    for _ in range(5):
        with pytest.raises(AuthenticationError):
            auth.login(org["w"].master, "ann", "wrong password here")
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)       # not locked by sign-ins


def test_twenty_failures_in_fifteen_minutes_pause_recovery_for_everyone_but_not_sign_in(org, clock):
    w = org["w"]
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    for index in range(20):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(w.master, f"nobody{index}", "AAAAA-AAAAA", NEW)
        clock(10)
    with pytest.raises(RecoveryPausedError) as paused:
        backup_codes.recover_with_code(w.master, "ann", issued.codes[0], NEW)
    assert str(paused.value) == "Password recovery is paused for a few minutes after many failed attempts."
    assert "Recovery paused" in event_types(w)
    assert auth.login(w.master, "ann", PASSWORD)                                  # sign-in is not paused
    clock(15 * 60 + 1)
    backup_codes.recover_with_code(w.master, "ann", issued.codes[0], NEW)


def test_failures_spread_over_more_than_fifteen_minutes_do_not_pause(org, clock):
    for index in range(25):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(org["w"].master, f"nobody{index}", "AAAAA-AAAAA", NEW)
        clock(60)
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)


def test_master_recovery_failures_count_toward_the_installation_pause(world, clock):
    owner = auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    for index in range(20):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(world.master, f"nobody{index}", "AAAAA-AAAAA", NEW)
        clock(1)
    with pytest.raises(RecoveryPausedError):
        auth.recover_master(world.master, owner.recovery_code, NEW)


# --- test 5: no enumeration -----------------------------------------------------------------------------------

def test_every_failure_gives_one_message_and_runs_the_same_number_of_scrypt_checks(org, monkeypatch):
    w = org["w"]
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    backup_codes.recover_with_code(w.master, "ann", issued.codes[0], NEW)            # slot 1 is now used
    gone = w.user("gone", active=False)
    backup_codes.issue_set_for(org["s"](org["owner"]), gone)
    gone_codes = [r for r in w.master_rows("SELECT 1 FROM user_backup_code WHERE user_id = ?", (gone,))]
    assert len(gone_codes) == 10
    calls = []
    real = passwords.verify_password
    monkeypatch.setattr(passwords, "verify_password", lambda *a, **k: calls.append(1) or real(*a, **k))
    counts, messages = [], []
    for username, code in (("nobody", "AAAAA-AAAAA"), ("ann", "AAAAA-AAAAA"), ("ann", issued.codes[0]),
                           ("gone", "AAAAA-AAAAA")):
        calls.clear()
        with pytest.raises(AuthenticationError) as failed:
            backup_codes.recover_with_code(w.master, username, code, NEWER)
        counts.append(len(calls))
        messages.append(str(failed.value))
    assert set(messages) == {NEUTRAL} and len(set(counts)) == 1 and counts[0] >= 10


# --- test 7: sessions end -------------------------------------------------------------------------------------

def test_another_session_ends_after_a_reset(org):
    other_window = auth.login(org["w"].master, "ann", PASSWORD)
    users.own_profile(other_window)
    users.reset_password(org["s"](org["boss"]), org["ann"])
    assert user_row(org["w"], org["ann"])["session_epoch"] == 1
    with pytest.raises(SessionEndedError) as ended:
        users.own_profile(other_window)
    assert str(ended.value) == "Your password was changed. Sign in again."


def test_another_session_ends_after_a_change_but_the_changing_session_carries_on(org):
    window_one = auth.login(org["w"].master, "ann", PASSWORD)
    window_two = auth.login(org["w"].master, "ann", PASSWORD)
    kept = auth.change_password(window_one, PASSWORD, NEW)
    users.own_profile(kept)
    for stale in (window_one, window_two):
        with pytest.raises(SessionEndedError):
            users.own_profile(stale)


def test_another_session_ends_after_a_backup_code_recovery(org):
    window = auth.login(org["w"].master, "ann", PASSWORD)
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    users.own_profile(auth.login(org["w"].master, "ann", PASSWORD))
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)
    with pytest.raises(SessionEndedError):
        users.own_profile(window)


def test_the_master_session_ends_after_a_recovery_or_a_change(world):
    owner = auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    window = auth.login(world.master, "owner", PASSWORD)
    changed = auth.change_master_password(window, PASSWORD, owner.recovery_code, NEW)
    with pytest.raises(SessionEndedError):
        users.own_profile(window)
    users.own_profile(changed.session)
    other = auth.login(world.master, "owner", NEW)
    auth.recover_master(world.master, changed.recovery_code, NEWER)
    with pytest.raises(SessionEndedError):
        users.own_profile(other)


# --- PW9: the Master ------------------------------------------------------------------------------------------

def test_the_master_cannot_change_the_password_without_the_recovery_code(world):
    auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    session = auth.login(world.master, "owner", PASSWORD)
    with pytest.raises(PermissionDeniedError):
        auth.change_password(session, PASSWORD, NEW)
    auth.login(world.master, "owner", PASSWORD)                                   # nothing changed


def test_a_master_change_needs_the_code_issues_a_new_one_and_rewraps_the_key(world):
    owner = auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    session = auth.login(world.master, "owner", PASSWORD)
    with pytest.raises(AuthenticationError):
        auth.change_master_password(session, PASSWORD, "AAAA-AAAA-AAAA-AAAA", NEW)
    issued = auth.change_master_password(session, PASSWORD, owner.recovery_code, NEW)
    assert issued.recovery_code != owner.recovery_code and issued.ledger_key_restored
    auth.login(world.master, "owner", NEW)
    conn = sqlite3.connect(world.master)
    conn.row_factory = sqlite3.Row
    try:
        assert key_store.open_with_recovery_code(conn, issued.recovery_code) is not None
        assert key_store.open_with_recovery_code(conn, owner.recovery_code) is None
    finally:
        conn.close()
    with pytest.raises(AuthenticationError):                                       # the old code is dead
        auth.change_master_password(auth.login(world.master, "owner", NEW), NEW, owner.recovery_code, NEWER)
    assert "Master password changed" in event_types(world)


def test_master_recovery_issues_a_new_code_and_the_old_one_fails(world):
    owner = auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    issued = auth.recover_master(world.master, owner.recovery_code, NEW)
    assert issued.recovery_code != owner.recovery_code
    with pytest.raises(AuthenticationError):
        auth.recover_master(world.master, owner.recovery_code, NEWER)


# --- PW10: policy ---------------------------------------------------------------------------------------------

def test_policy_lengths_spaces_and_the_username():
    check = passwords.check_password_policy
    check("a" * 12)
    check("a" * 1024)
    for bad in ("a" * 11, "a" * 1025, " " * 12, " " * 40, "\t" * 14):
        with pytest.raises(ValidationError):
            check(bad)
    for typed in ("Anna.Longname", "anna.longname", "ANNA.LONGNAME", "aNNa.lOnGnAmE"):
        with pytest.raises(ValidationError):
            check(typed, username="Anna.Longname")
    check("anna.longname2", username="Anna.Longname")
    check("a" * 12, username=None)


def test_the_policy_additions_apply_to_every_new_password(org):
    window = org["s"](org["ann"])
    for bad in ("ANN" + " " * 9, " " * 12):
        with pytest.raises(ValidationError):
            auth.change_password(window, PASSWORD, bad)
    with pytest.raises(ValidationError):
        users.create_user(org["s"](org["owner"]), "ann.smith.x", "ANN.SMITH.X", "A", "B", "x@x.test")
    with pytest.raises(ValidationError):
        users.create_user(org["s"](org["owner"]), "ann.smith.y", " " * 12, "A", "B", "y@x.test")
    with pytest.raises(ValidationError):                                 # the username in another case
        auth.change_password(window, PASSWORD, "ANN")
    assert user_row(org["w"], org["ann"])["session_epoch"] == 0           # nothing changed


# --- test 1: nothing secret is stored, logged or shown -------------------------------------------------------------

def test_no_secret_reaches_logs_audit_rows_errors_or_reprs(org, caplog, log_file):
    w = org["w"]
    owner = auth.create_first_master(world_master := w.master, "root", PASSWORD, "R", "T", "r@x.test") \
        if False else None
    secrets_seen, texts = [], []
    logging.getLogger("strataledger").setLevel(logging.DEBUG)
    with caplog.at_level(logging.DEBUG, logger="strataledger"):
        reset = users.reset_password(org["s"](org["boss"]), org["ann"])
        secrets_seen += [reset.temporary_password, *reset.backup_codes]
        texts += [repr(reset), str(reset)]
        session = auth.login(w.master, "ann", reset.temporary_password)
        auth.change_password(session, reset.temporary_password, NEW)
        secrets_seen.append(NEW)
        own = backup_codes.issue_own_set(auth.login(w.master, "ann", NEW), NEW)
        secrets_seen += list(own.codes)
        texts.append(repr(own))
        for code in ("AAAAA-AAAAA", "BBBBB-BBBBB"):
            with pytest.raises(AuthenticationError) as failed:
                backup_codes.recover_with_code(w.master, "ann", code, NEWER)
            texts.append(str(failed.value))
            secrets_seen.append(code)
        backup_codes.recover_with_code(w.master, "ann", own.codes[0], NEWER)
        secrets_seen.append(NEWER)
    stored = all_master_text(w)
    audit = repr(w.master_rows("SELECT * FROM audit_log"))
    log_text = log_file.read_text(encoding="utf-8") + caplog.text + "\n".join(texts)
    for secret in secrets_seen:
        for form in {secret, secret.replace("-", ""), secret.lower(), secret.upper(),
                     secret.replace("-", "").lower()}:
            assert form not in log_text, "a secret reached a log, an error or a repr"
            assert form not in audit
            if secret not in ("AAAAA-AAAAA", "BBBBB-BBBBB"):       # typed wrong codes are never stored either
                assert form not in stored
    assert "password_hash" not in audit and "scrypt$" not in audit and "code_hash" not in audit
    assert "<redacted>" in repr(reset) and "<redacted>" in repr(own)


def test_results_that_hold_secrets_cannot_be_pickled_or_copied(org):
    import copy
    import pickle
    result = users.reset_password(org["s"](org["boss"]), org["ann"])
    for secret_holder in (result, backup_codes.prepare_set(),
                          backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])):
        for action in (pickle.dumps, copy.copy, copy.deepcopy):
            with pytest.raises(TypeError):
                action(secret_holder)
    with pytest.raises(AttributeError):
        result.temporary_password = "x"


def test_an_old_session_or_an_expired_temporary_password_cannot_change_the_password(org, clock):
    reset = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    session = auth.login(org["w"].master, "ann", reset.temporary_password)
    clock(73 * 3600)
    with pytest.raises(AuthenticationError):
        auth.change_password(session, reset.temporary_password, NEW)
    stale = org["s"](org["ann"])
    users.reset_password(org["s"](org["owner"]), org["ann"], new_backup_codes=False)
    with pytest.raises(SessionEndedError):
        auth.change_password(stale, PASSWORD, NEW)


def test_master_recovery_and_backup_code_failures_both_count_toward_the_pause(world, clock):
    owner = auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    for index in range(15):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(world.master, f"nobody{index}", "AAAAA-AAAAA", NEW)
    for _ in range(5):
        with pytest.raises(AuthenticationError):
            auth.recover_master(world.master, "AAAA-AAAA-AAAA-AAAA", NEW)
    assert "Recovery paused" in event_types(world)
    with pytest.raises(RecoveryPausedError):
        auth.recover_master(world.master, owner.recovery_code, NEW)
    with pytest.raises(RecoveryPausedError):
        backup_codes.recover_with_code(world.master, "anyone", "AAAAA-AAAAA", NEW)


def test_the_first_masters_password_cannot_be_its_username(world):
    with pytest.raises(ValidationError):
        auth.create_first_master(world.master, "owner.account", "OWNER.ACCOUNT", "A", "O", "o@x.test")


def test_a_code_from_a_set_replaced_during_the_check_is_refused(org, monkeypatch):
    old = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    real = passwords.verify_password
    state = {"done": False}

    def replace_set_midway(*args, **kwargs):
        if not state["done"]:
            state["done"] = True
            backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
        return real(*args, **kwargs)
    monkeypatch.setattr(passwords, "verify_password", replace_set_midway)
    with pytest.raises(AuthenticationError):
        backup_codes.recover_with_code(org["w"].master, "ann", old.codes[0], NEW)
    assert org["w"].master_rows("SELECT 1 FROM user_backup_code WHERE used_at IS NOT NULL") == []


def test_a_user_with_no_reset_permission_cannot_learn_whether_someone_has_several_companies(org):
    org["w"].grant(org["ann"], WESTLINE, "Accountant")
    bystander = org["w"].user("bystander")
    org["w"].grant(bystander, SUMMIT, "Accountant")
    with pytest.raises(PermissionDeniedError) as refused:
        users.reset_password(org["s"](bystander), org["ann"])
    assert str(refused.value) == users.RESET_OUTSIDE


def test_turning_new_backup_codes_off_is_recorded(org):
    users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    rows = org["w"].master_rows("SELECT event_type, actor_user_id, user_id FROM auth_event ORDER BY event_id")
    assert [r["event_type"] for r in rows] == ["Temporary password issued", "Password reset", "Backup codes not issued"]
    assert all(r["actor_user_id"] == org["boss"] and r["user_id"] == org["ann"] for r in rows)


@pytest.mark.parametrize("form", ["dashes", "none", "lower", "spaces", "padded"])
def test_a_temporary_password_works_with_or_without_its_dashes(org, form):
    result = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    bare = result.temporary_password.replace("-", "")
    typed = {"dashes": result.temporary_password, "none": bare, "lower": bare.lower(),
             "spaces": " ".join(bare[i:i + 4] for i in range(0, 16, 4)), "padded": f"  {result.temporary_password} "}[form]
    session = auth.login(org["w"].master, "ann", typed.strip() if form == "padded" else typed)
    assert session.must_change_password
    changed = auth.change_password(session, typed, NEW)             # the forced change takes the same forms
    users.own_profile(changed)


def test_a_wrong_temporary_password_and_a_settled_password_ignore_dashes_rule(org):
    result = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    with pytest.raises(AuthenticationError):
        auth.login(org["w"].master, "ann", "AAAA-AAAA-AAAA-AAAA")
    session = auth.login(org["w"].master, "ann", result.temporary_password)
    auth.change_password(session, result.temporary_password, "Dash-Free-Passphrase-1")
    with pytest.raises(AuthenticationError):                       # a normal password is compared exactly
        auth.login(org["w"].master, "ann", "dashfreepassphrase1")


# --- mutation-test additions (step 2.8a) ---------------------------------------------------------------------------

def _until(clock, moment_iso):
    from datetime import datetime
    clock((datetime.fromisoformat(moment_iso) - auth._now()).total_seconds())


def test_a_temporary_password_is_expired_at_the_exact_moment_it_expires(org, clock):
    result = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    session = auth.login(org["w"].master, "ann", result.temporary_password)
    _until(clock, result.expires_at)
    with pytest.raises(AuthenticationError) as at_login:
        auth.login(org["w"].master, "ann", result.temporary_password)
    assert str(at_login.value) == auth.TEMP_PASSWORD_EXPIRED
    with pytest.raises(AuthenticationError) as at_change:
        auth.change_password(session, result.temporary_password, NEW)
    assert str(at_change.value) == auth.TEMP_PASSWORD_EXPIRED


def test_a_spent_code_tried_again_is_a_counted_failure(org):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)
    with pytest.raises(AuthenticationError):
        backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEWER)
    assert event_types(org["w"]).count("Backup code failed") == 1


def test_a_code_spent_between_the_check_and_the_write_is_refused(org, monkeypatch):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    real = passwords.verify_password
    state = {"done": False}

    def spend_midway(*args, **kwargs):
        if not state["done"]:
            state["done"] = True
            master_exec(org["w"], "UPDATE user_backup_code SET used_at = '2026-01-01T00:00:00+00:00'")
        return real(*args, **kwargs)
    monkeypatch.setattr(passwords, "verify_password", spend_midway)
    with pytest.raises(AuthenticationError) as refused:
        backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)
    assert str(refused.value) == NEUTRAL
    monkeypatch.setattr(passwords, "verify_password", real)
    auth.login(org["w"].master, "ann", PASSWORD)                        # the password did not change


def _hand_made_set(world, user_id, code, issued_by):
    master_exec(world, "INSERT INTO user_backup_code (user_id, set_id, slot, code_hash, issued_at, issued_by) "
                       "VALUES (?, 1, 1, ?, '2026-01-01T00:00:00+00:00', ?)",
                (user_id, passwords.hash_password(passwords.normalize_recovery_code(code)), issued_by))


def test_the_master_and_an_inactive_user_cannot_use_a_backup_code(org):
    w = org["w"]
    _hand_made_set(w, org["owner"], "AAAAA-BBBBB", org["boss"])
    gone = w.user("gone", active=False)
    _hand_made_set(w, gone, "CCCCC-DDDDD", org["boss"])
    for username, code in (("owner", "AAAAA-BBBBB"), ("gone", "CCCCC-DDDDD")):
        with pytest.raises(AuthenticationError) as refused:
            backup_codes.recover_with_code(w.master, username, code, NEW)
        assert str(refused.value) == NEUTRAL
    assert event_types(w).count("Backup code failed") == 2


def test_an_admin_cannot_make_their_own_set_through_the_admin_path(org):
    with pytest.raises(ValidationError):
        backup_codes.issue_set_for(org["s"](org["boss"]), org["boss"])


def test_the_installation_pause_lasts_exactly_fifteen_minutes(org, clock):
    for index in range(20):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(org["w"].master, f"nobody{index}", "AAAAA-AAAAA", NEW)
    clock(899)
    with pytest.raises(RecoveryPausedError):
        backup_codes.recover_with_code(org["w"].master, "ann", "AAAAA-AAAAA", NEW)
    clock(1)
    with pytest.raises(AuthenticationError):                             # no longer paused: an ordinary failure
        backup_codes.recover_with_code(org["w"].master, "ann", "AAAAA-AAAAA", NEW)


def test_the_master_never_gets_the_backup_code_prompt(org):
    _hand_made_set(org["w"], org["owner"], "AAAAA-BBBBB", org["boss"])
    assert auth.login(org["w"].master, "owner", PASSWORD).backup_codes_prompt is False


def test_status_reports_who_made_the_set_and_when_codes_run_low(org):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    assert backup_codes.status(auth.login(org["w"].master, "ann", PASSWORD))["made_by_other"] is True
    for position in range(7):
        backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[position], NEW)
    three = backup_codes.status(auth.login(org["w"].master, "ann", NEW))
    assert (three["codes_left"], three["low"]) == (3, False)
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[7], NEW)
    two = backup_codes.status(auth.login(org["w"].master, "ann", NEW))
    assert (two["codes_left"], two["low"]) == (2, True)
    own = backup_codes.issue_own_set(auth.login(org["w"].master, "ann", NEW), NEW)
    assert own.codes and backup_codes.status(auth.login(org["w"].master, "ann", NEW))["made_by_other"] is False


def test_recovering_with_a_code_clears_the_sign_in_cooling_off_too(org, clock):
    issued = backup_codes.issue_set_for(org["s"](org["boss"]), org["ann"])
    for _ in range(5):
        with pytest.raises(AuthenticationError):
            auth.login(org["w"].master, "ann", "wrong password here")
    with pytest.raises(LoginThrottledError):
        auth.login(org["w"].master, "ann", PASSWORD)
    backup_codes.recover_with_code(org["w"].master, "ann", issued.codes[0], NEW)
    assert auth.login(org["w"].master, "ann", NEW)


def test_dash_and_space_forgiveness_is_only_for_a_pending_temporary_password(org):
    result = users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)
    session = auth.login(org["w"].master, "ann", result.temporary_password)
    auth.change_password(session, result.temporary_password, "ABCDEFGHIJKLMNOP")
    with pytest.raises(AuthenticationError):
        auth.login(org["w"].master, "ann", "abcd efgh ijkl mnop")
    assert auth.login(org["w"].master, "ann", "ABCDEFGHIJKLMNOP")


# --- follow-up to the 2.8a verifier (M13, M35, login timing) ------------------------------------------------------

def test_an_admin_reset_clears_the_backup_code_cooling_off_so_new_codes_work_at_once(org, clock):
    w = org["w"]
    for _ in range(5):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(w.master, "ann", "AAAAA-AAAAA", NEW)
    with pytest.raises(LoginThrottledError):
        backup_codes.recover_with_code(w.master, "ann", "AAAAA-AAAAA", NEW)
    conn = sqlite3.connect(w.master)
    conn.row_factory = sqlite3.Row
    try:
        secret = auth._throttle_secret(conn)
    finally:
        conn.close()
    key = auth.throttle_key(secret, auth.BACKUP_THROTTLE_PREFIX + "ann")
    assert w.master_rows("SELECT 1 FROM login_throttle WHERE throttle_key = ?", (key,))
    issued = users.reset_password(org["s"](org["boss"]), org["ann"])
    assert not w.master_rows("SELECT 1 FROM login_throttle WHERE throttle_key = ?", (key,))
    backup_codes.recover_with_code(w.master, "ann", issued.backup_codes[0], NEW)      # no waiting


def test_a_wrong_master_code_during_the_pause_writes_nothing_and_does_not_extend_it(world, clock):
    owner = auth.create_first_master(world.master, "owner", PASSWORD, "A", "O", "o@x.test")
    session = auth.login(world.master, "owner", PASSWORD)
    for index in range(20):
        with pytest.raises(AuthenticationError):
            backup_codes.recover_with_code(world.master, f"nobody{index}", "AAAAA-AAAAA", NEW)
    assert event_types(world).count("Recovery paused") == 1
    clock(1)
    before = len(event_types(world))
    for _ in range(25):
        with pytest.raises(RecoveryPausedError):
            auth.change_master_password(session, PASSWORD, "AAAA-AAAA-AAAA-AAAA", NEW)
        clock(1)
    assert event_types(world).count("Recovery paused") == 1 and len(event_types(world)) == before
    clock(900 - 26)                                           # the pause still ends 15 minutes after it began
    with pytest.raises(AuthenticationError):
        auth.change_master_password(session, PASSWORD, "AAAA-AAAA-AAAA-AAAA", NEW)
    assert auth.change_master_password(session, PASSWORD, owner.recovery_code, NEW)


def test_a_wrong_password_runs_one_scrypt_check_for_every_kind_of_user(org, monkeypatch):
    w = org["w"]
    users.reset_password(org["s"](org["boss"]), org["ann"], new_backup_codes=False)    # ann: temporary password pending
    w.user("gone", active=False)
    calls = []
    real = passwords.verify_password
    monkeypatch.setattr(passwords, "verify_password", lambda *a, **k: calls.append(1) or real(*a, **k))
    counts = []
    for name in ("nobody", "gone", "boss", "ann"):
        calls.clear()
        with pytest.raises(AuthenticationError):
            auth.login(w.master, name, "AAAA-AAAA-AAAA-AAAA")
        counts.append(len(calls))
    assert counts == [1, 1, 1, 1]
