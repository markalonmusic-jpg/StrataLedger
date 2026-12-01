"""Personal backup codes (PW5, PW7, PW8, PW11; docs/password_recovery_design.md section 2).

* A set is 10 codes of 10 base32 characters, shown as two groups of five. Only a scrypt hash with its own salt is
  stored (user_backup_code); a code is never logged and the result that carries codes redacts them in its repr.
* A reissue adds a new set and marks the old one superseded in the same transaction.
* recover_with_code is the "Forgot password" path. Every attempt hashes the input against all 10 slots (a used or
  superseded slot, an inactive user and an unknown username check against a dummy hash), so the work is the same
  for every failure, and every failure gives one message. Attempts are throttled per username (key
  '#backup:<username>') and, across the installation, paused after 20 failures in 15 minutes (auth.py).
* The Master has the recovery code instead and no backup codes.
"""
from dataclasses import dataclass

from modules.services import auth, passwords
from modules.services.auth import _HoldsACode, _Actor, _iso, active_user
from modules.services.errors import AuthenticationError, ValidationError
from modules.services.tx import read_connection, write_transaction

SET_SIZE = 10
LOW_WARNING_AT = 2
NEUTRAL_FAILURE = "That username and code do not match. Check the code and try again."
MASTER_HAS_NO_CODES = "The Master has the recovery code instead of backup codes."
USE_YOUR_OWN = "Use Make new codes to replace your own backup codes."


class BackupCodeSet(_HoldsACode):
    """A new set of codes, shown once. `codes` are redacted from repr and str; not picklable or copyable."""
    _FIELDS = ("codes", "set_id")
    _SECRET_FIELDS = ("codes",)
    __slots__ = ("_codes", "_set_id")


@dataclass(frozen=True)
class RecoveryResult:
    """What a successful recovery with a backup code reports. Holds no secret."""
    codes_left: int
    warning: str | None


class PreparedSet:
    """Codes and their hashes, made before the write transaction opens (scrypt is slow). Redacted like any code."""
    __slots__ = ("codes", "hashes")

    def __init__(self):
        self.codes = [passwords.generate_backup_code() for _ in range(SET_SIZE)]
        self.hashes = [passwords.hash_password(passwords.normalize_recovery_code(code)) for code in self.codes]

    def __repr__(self):
        return "PreparedSet(<redacted>)"

    __str__ = __repr__

    def __reduce__(self):
        raise TypeError("A PreparedSet holds backup codes and cannot be pickled or copied")

    def __reduce_ex__(self, protocol):
        return self.__reduce__()

    def __copy__(self):
        return self.__reduce__()

    def __deepcopy__(self, memo):
        return self.__reduce__()


def prepare_set():
    return PreparedSet()


def insert_set(conn, user_id, issued_by, prepared, now):
    """Inside the caller's master transaction: mark the user's current set superseded and add the new one, then
    record 'Backup codes issued'. Returns the new set id."""
    stamp = _iso(now)
    conn.execute("UPDATE user_backup_code SET superseded_at = ? WHERE user_id = ? AND superseded_at IS NULL",
                 (stamp, user_id))
    set_id = conn.execute("SELECT COALESCE(MAX(set_id), 0) + 1 FROM user_backup_code WHERE user_id = ?",
                          (user_id,)).fetchone()[0]
    conn.executemany(
        "INSERT INTO user_backup_code (user_id, set_id, slot, code_hash, issued_at, issued_by) VALUES (?, ?, ?, ?, ?, ?)",
        [(user_id, set_id, slot, code_hash, stamp, issued_by) for slot, code_hash in enumerate(prepared.hashes, 1)])
    username = conn.execute("SELECT username FROM app_user WHERE user_id = ?", (user_id,)).fetchone()[0]
    auth._insert_event(conn, "Backup codes issued", username=username, user_id=user_id, actor_user_id=issued_by)
    return set_id


def status(session):
    """For the account screen and the sign-in flow: has_set, codes_left, made_by_other (PW11 prompt), low (2 left or
    fewer), needs_first_set (the user has never had a set; a Master never needs one)."""
    user = active_user(session)
    conn = read_connection(session.master_db_path)
    try:
        ever, left, maker = auth.backup_code_summary(conn, session.user_id)
    finally:
        conn.close()
    current = maker is not None
    return {"has_set": current, "codes_left": left if current else 0,
            "made_by_other": current and maker != session.user_id,
            "low": current and left <= LOW_WARNING_AT,
            "needs_first_set": user["is_master"] != 1 and not ever}


def issue_own_set(session, password):
    """The user's own set: the first one right after the first forced password change, or a reissue ("Make new
    codes"). Needs the current password; supersedes any old set. Self-service, like change_password."""
    user = active_user(session)
    if user["is_master"] == 1:
        raise ValidationError(MASTER_HAS_NO_CODES)
    auth._verify_own_password(session, password)
    prepared = prepare_set()
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        set_id = insert_set(conn, session.user_id, session.user_id, prepared, auth._now())
    return BackupCodeSet(tuple(prepared.codes), set_id)


def issue_set_for(session, target_user_id):
    """An Admin (user.reset_password for that user, same scope as a reset) or the Master makes a new set for the
    user on its own (PW7); the codes are handed over once like a temporary password."""
    from modules.services import users     # users imports this module for the reset; keep the cycle out of import time
    actor = active_user(session)
    target = users._target(session, target_user_id)
    if target["user_id"] == actor["user_id"]:
        raise ValidationError(USE_YOUR_OWN)
    users.authorize_reset(session, actor, target)
    if target["is_master"] == 1:
        raise ValidationError(MASTER_HAS_NO_CODES)
    prepared = prepare_set()
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        set_id = insert_set(conn, target_user_id, session.user_id, prepared, auth._now())
    return BackupCodeSet(tuple(prepared.codes), set_id)


def recover_with_code(master_db_path, username, code, new_password):
    """Forgot password: username, one backup code and the new password in one call. Returns RecoveryResult, or
    raises AuthenticationError with NEUTRAL_FAILURE (the same for every failure), LoginThrottledError or
    RecoveryPausedError. A match marks that slot used, sets the password, ends other sessions and clears the
    username's throttle. No permission applies: the code proves who is asking."""
    username = str(username or "").strip()
    key_name = auth.BACKUP_THROTTLE_PREFIX + username
    auth.check_recovery_not_paused(master_db_path)
    auth._check_throttle(master_db_path, key_name)
    passwords.check_password_policy(new_password, username)
    conn = read_connection(master_db_path)
    try:
        user = conn.execute("SELECT user_id, username, is_active, is_master FROM app_user WHERE username = ?",
                            (username,)).fetchone()
        slots, read_set = {}, None
        if user is not None and user["is_active"] == 1 and user["is_master"] != 1:
            read_set = conn.execute("SELECT MAX(set_id) FROM user_backup_code WHERE user_id = ? AND superseded_at IS NULL",
                                    (user["user_id"],)).fetchone()[0]
            if read_set is not None:
                slots = {r["slot"]: r["code_hash"] for r in conn.execute(
                    "SELECT slot, code_hash FROM user_backup_code WHERE user_id = ? AND set_id = ? AND used_at IS NULL",
                    (user["user_id"], read_set))}
    finally:
        conn.close()
    candidate = passwords.normalize_recovery_code(code)
    matched = None
    for slot in range(1, SET_SIZE + 1):                  # always all 10: used and missing slots check a dummy
        if passwords.verify_password(candidate, slots.get(slot) or auth._dummy()) and slot in slots and matched is None:
            matched = slot
    if matched is None:
        auth._record_failure(master_db_path, "Backup code failed", name=key_name,
                             user_id=user["user_id"] if user is not None else None)
        raise AuthenticationError(NEUTRAL_FAILURE)
    new_hash = passwords.hash_password(new_password)
    now = auth._now()
    with write_transaction(master_db_path, _Actor(user["user_id"])) as conn:
        used = conn.execute("UPDATE user_backup_code SET used_at = ? WHERE user_id = ? AND set_id = ? AND slot = ? "
                            "AND used_at IS NULL AND superseded_at IS NULL",
                            (_iso(now), user["user_id"], read_set, matched)).rowcount
        if used != 1:                                    # the code was spent between the check and now
            raise AuthenticationError(NEUTRAL_FAILURE)
        auth.apply_new_password(conn, user["user_id"], new_hash)
        auth.clear_throttle(conn, key_name)
        auth.clear_throttle(conn, username)
        auth._insert_event(conn, "Backup code used", username=user["username"], user_id=user["user_id"],
                           actor_user_id=user["user_id"])
        auth._insert_event(conn, "Password changed", username=user["username"], user_id=user["user_id"],
                           actor_user_id=user["user_id"])
        _ever, left, _maker = auth.backup_code_summary(conn, user["user_id"])
    auth._logger.info("a backup code was used: user=%s", user["user_id"])
    warning = None
    if left <= LOW_WARNING_AT:
        warning = (f"You have {left} backup code{'s' if left != 1 else ''} left. "
                   "Make a new set in Settings > My account > Backup codes.")
    return RecoveryResult(left, warning)
