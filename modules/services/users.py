"""Users and company access (docs/roles_permissions_design.md section 9).

Every service re-reads the acting user from the master on every call. User and
access changes need company.users.manage in the TARGET company (so an Admin of
a parent covers its subsidiaries). On top of that:

* Only the Master assigns or removes the Admin role (directly or by denying an
  inherited Admin).
* Privilege ceiling: an actor who is neither Master nor Admin may assign only
  roles whose permission set is a subset of their own role's in that company.
* No change may leave a company without an active Admin (counting Admins
  inherited from a parent). The Master needs no access rows and cannot be
  deactivated.
* deactivate_user is Master only (a user can belong to clients the Admin cannot see).
* reset_password (PW1-PW4, PW7): the app generates a temporary password that expires after 72 hours and signs the
  user out everywhere; "Also make new backup codes" is on by default. The Master resets anyone but the Master;
  others need user.reset_password in the ONE company the target belongs to (AA-02: a person in two or more
  companies is the Master's to reset), and never for the Master or anyone holding Admin.
* A non-Master creating a user whose email exists gets a neutral message.
* own_profile / update_own_profile: any signed-in, active user reads and changes their own name and email;
  no company permission applies (owner, 2026-11-28, security Phase 1). Passwords change only through
  auth.change_password.
"""
from datetime import timedelta

from modules.services import auth, authz, backup_codes, passwords
from modules.services.auth import _Actor, _HoldsACode, _iso, active_user, require_master
from modules.services.authz import authorize
from modules.services.context import ServiceContext
from modules.services.errors import ConfirmationRequiredError, NotFoundError, ValidationError
from modules.services.paths import resolve_company_path
from modules.services.tx import read_connection, write_transaction

NEUTRAL_EMAIL = "This person may already have an account. Ask your Master to grant access."
USERS_MANAGE = "company.users.manage"
RESET_PASSWORD = "user.reset_password"
# The refusals a person sees (R27: the code goes to the denial log only).
ADMIN_ROLE_IS_THE_MASTERS = "Only the Master can give someone the Admin role; ask the Master."
BROADER_ROLE = "You can only assign a role whose permissions your own role also has; ask an Admin."
ADMIN_CHANGE_IS_THE_MASTERS = "Only the Master can change or remove an Admin's access; ask the Master."
RESET_MASTER_OR_ADMIN = "Only the Master can reset the password of the Master or an Admin; ask the Master."
RESET_OUTSIDE = "You can reset passwords only for users in a company where you manage users; ask an Admin."
RESET_SEVERAL = "This person belongs to more than one company, so only the Master can reset their password."
RESET_SELF = "Use change password for your own account"
RESET_MASTER = "The Master's password changes only with the recovery code; there is no reset."


class TemporaryPassword(_HoldsACode):
    """A reset's result, shown once: the generated temporary password, when it expires and, when asked for, the new
    backup codes. The secrets are redacted from repr and str; not picklable or copyable."""
    _FIELDS = ("temporary_password", "expires_at", "backup_codes")
    _SECRET_FIELDS = ("temporary_password", "backup_codes")
    __slots__ = ("_temporary_password", "_expires_at", "_backup_codes")


# --- Users -------------------------------------------------------------------------------------

def create_user(session, username, password, first_name, last_name, email, *, company_id=None, role_code=None):
    """Create a user; with company_id and role_code, also grant access there. Returns the user_id."""
    auth.check_username(username)
    passwords.check_password_policy(password, username)
    auth.check_person(first_name, last_name, email)
    if (company_id is None) != (role_code is None):
        raise ValidationError("Give both a company and a role, or neither")
    actor = active_user(session)
    if company_id is None:
        require_master(session)
    else:
        context = _company_context(session, company_id)
        authorize(context, USERS_MANAGE, record_type="app_user")
        _check_assignable(actor, context, role_code)
    password_hash = passwords.hash_password(password)
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        if conn.execute("SELECT 1 FROM app_user WHERE lower(email) = lower(?)", (email.strip(),)).fetchone():
            raise ValidationError("That email address is already used by another user"
                                  if actor["is_master"] == 1 else NEUTRAL_EMAIL)
        # Case-insensitive (usernames are ASCII): the throttle key folds case, so "Ann" and "ann" may not
        # both exist (R32).
        if conn.execute("SELECT 1 FROM app_user WHERE lower(username) = lower(?)", (username,)).fetchone():
            raise ValidationError("That username is not available")
        user_id = conn.execute(
            "INSERT INTO app_user (username, password_hash, first_name, last_name, email, role) "
            "VALUES (?, ?, ?, ?, ?, ?) RETURNING user_id",
            (username, password_hash, first_name.strip(), last_name.strip(), email.strip(), role_code),
        ).fetchone()[0]
        if company_id is not None:
            conn.execute("INSERT INTO user_company_access (user_id, company_id, role_code, access_mode) "
                         "VALUES (?, ?, ?, 'Grant')", (user_id, company_id, role_code))
        return user_id


def deactivate_user(session, target_user_id):
    """Master only. The Master and a company's last Admin cannot be deactivated."""
    require_master(session)
    target = _target(session, target_user_id)
    if target["is_master"] == 1:
        raise ValidationError("The Master cannot be deactivated")
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        before = _companies_without_admin(conn)
        conn.execute("UPDATE app_user SET is_active = 0 WHERE user_id = ?", (target_user_id,))
        _check_admins_kept(conn, before)


def reset_password(session, target_user_id, *, new_backup_codes=True):
    """Give a user a generated temporary password (PW4) that works for 72 hours (PW1); they must change it at the next
    sign-in and every session they have is signed out. With new_backup_codes (the default, PW7) their old set is
    superseded in the same transaction and the new codes come back with the password. Returns TemporaryPassword."""
    actor = active_user(session)
    target = _target(session, target_user_id)
    if target["user_id"] == actor["user_id"]:
        raise ValidationError(RESET_SELF)
    authorize_reset(session, actor, target)
    if target["is_master"] == 1:
        raise ValidationError(RESET_MASTER)
    temporary = passwords.generate_temporary_password()
    password_hash = passwords.hash_password(passwords.normalize_temporary_password(temporary))
    prepared = backup_codes.prepare_set() if new_backup_codes else None
    now = auth._now()
    expires_at = _iso(now + timedelta(hours=auth.TEMP_PASSWORD_HOURS))
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        auth.apply_new_password(conn, target_user_id, password_hash, must_change=True, temp_expires_at=expires_at)
        auth.clear_throttle(conn, target["username"])
        auth.clear_throttle(conn, auth.BACKUP_THROTTLE_PREFIX + target["username"])
        auth._insert_event(conn, "Temporary password issued", username=target["username"], user_id=target_user_id,
                           actor_user_id=session.user_id)
        auth._insert_event(conn, "Password reset", username=target["username"], user_id=target_user_id,
                           actor_user_id=session.user_id)
        if prepared is not None:
            backup_codes.insert_set(conn, target_user_id, session.user_id, prepared, now)
        else:
            auth._insert_event(conn, "Backup codes not issued", username=target["username"],
                               user_id=target_user_id, actor_user_id=session.user_id)
    return TemporaryPassword(temporary, expires_at, tuple(prepared.codes) if prepared is not None else None)


def own_profile(session):
    """The signed-in user's own username, first name, last name and email."""
    active_user(session)
    conn = read_connection(session.master_db_path)
    try:
        row = conn.execute("SELECT username, first_name, last_name, email FROM app_user WHERE user_id = ?",
                           (session.user_id,)).fetchone()
    finally:
        conn.close()
    return {"username": row["username"], "first_name": row["first_name"], "last_name": row["last_name"],
            "email": row["email"]}


def update_own_profile(session, first_name, last_name, email):
    """Change the signed-in user's own first name, last name and email (self-service, no permission code)."""
    auth.check_person(first_name, last_name, email)
    actor = active_user(session)
    email = email.strip()
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        if conn.execute("SELECT 1 FROM app_user WHERE lower(email) = lower(?) AND user_id <> ?",
                        (email, session.user_id)).fetchone():
            raise ValidationError("That email address is already used by another user"
                                  if actor["is_master"] == 1 else NEUTRAL_EMAIL)
        conn.execute("UPDATE app_user SET first_name = ?, last_name = ?, email = ? WHERE user_id = ?",
                     (first_name.strip(), last_name.strip(), email, session.user_id))


def authorize_reset(session, actor, target):
    """The Master may reset anyone. Anyone else needs user.reset_password in the ONE company the target belongs to
    (a person in two or more companies, or none, is not theirs to reset), and may never reset the Master or a user
    holding Admin anywhere. Checked at reset time, so a person who has since joined a second company is refused."""
    if actor["is_master"] == 1:
        return
    if target["is_master"] == 1 or _holds_admin_anywhere(session, target["user_id"]):
        auth._deny_master(session, RESET_PASSWORD, RESET_MASTER_OR_ADMIN)
    memberships = _member_companies(session, target["user_id"])
    if not memberships:
        auth._deny_master(session, RESET_PASSWORD, RESET_OUTSIDE)
    if len(memberships) > 1:
        holds = False
        for company_id in memberships:
            try:
                holds = holds or authz.is_allowed(_company_context(session, company_id), RESET_PASSWORD)
            except (NotFoundError, ValidationError):
                continue
        auth._deny_master(session, RESET_PASSWORD, RESET_SEVERAL if holds else RESET_OUTSIDE)
    try:
        context = _company_context(session, memberships[0])
    except (NotFoundError, ValidationError):
        auth._deny_master(session, RESET_PASSWORD, RESET_OUTSIDE)
    if not authz.is_allowed(context, RESET_PASSWORD):
        auth._deny_master(session, RESET_PASSWORD, RESET_OUTSIDE)


# --- Access ----------------------------------------------------------------------------------

def grant_access(session, target_user_id, company_id, role_code, *, confirm_removal=False):
    """Give a user access to a company with a role (creates or replaces the row as a Grant).

    The role replaces any user_company_role rows the user has in that company (MR8): removing any but the role
    being set needs confirm_removal=True, else ConfirmationRequiredError names them. Returns {'removed_roles'}."""
    actor = active_user(session)
    context = _company_context(session, company_id)
    authorize(context, USERS_MANAGE, record_type="app_user", record_id=target_user_id)
    target = _target(session, target_user_id)
    if target["is_master"] == 1:
        raise ValidationError("The Master has access to every company and needs no access rows")
    _check_assignable(actor, context, role_code)
    _guard_admin_removal(actor, context, target_user_id, new_role=role_code)
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        before = _companies_without_admin(conn)
        conn.execute(
            "INSERT INTO user_company_access (user_id, company_id, role_code, access_mode) VALUES (?, ?, ?, 'Grant') "
            "ON CONFLICT (user_id, company_id) DO UPDATE SET role_code = excluded.role_code, access_mode = 'Grant'",
            (target_user_id, company_id, role_code))
        removed = _remove_role_rows(conn, target_user_id, company_id, keep=role_code)
        _check_admins_kept(conn, before)
        _confirm_removal(removed, confirm_removal)
    return {"removed_roles": removed}


def set_role(session, target_user_id, company_id, role_code, *, confirm_removal=False):
    """Change the role on an existing Grant row; it replaces the user's role rows in that company (MR8), confirmed
    as in grant_access. Returns {'removed_roles'}."""
    actor = active_user(session)
    context = _company_context(session, company_id)
    authorize(context, USERS_MANAGE, record_type="app_user", record_id=target_user_id)
    _target(session, target_user_id)
    conn = read_connection(session.master_db_path)
    try:
        row = conn.execute("SELECT 1 FROM user_company_access WHERE user_id = ? AND company_id = ? "
                           "AND access_mode = 'Grant'", (target_user_id, company_id)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise NotFoundError("That user has no access row in this company; use grant access")
    _check_assignable(actor, context, role_code)
    _guard_admin_removal(actor, context, target_user_id, new_role=role_code)
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        before = _companies_without_admin(conn)
        conn.execute("UPDATE user_company_access SET role_code = ? WHERE user_id = ? AND company_id = ?",
                     (role_code, target_user_id, company_id))
        removed = _remove_role_rows(conn, target_user_id, company_id, keep=role_code)
        _check_admins_kept(conn, before)
        _confirm_removal(removed, confirm_removal)
    return {"removed_roles": removed}


def add_role(session, target_user_id, company_id, role_code):
    """Give a user one more role in a company where they already have a Grant row (owner 12/04 21:22). The same
    permission, refusals and ceiling as set_role: company.users.manage in the target company, never the Master,
    an unknown or inactive role refused, the Admin role only from the Master, a non-Admin only a role its own roles
    cover; an archived company is refused by authorize. Adding a role the user already has is a no-op.

    The user's roles are their user_company_role rows when there are any, else the Grant row's role_code (MR2), so
    the first added role also writes that role_code as a row (the user keeps it); the audit trigger logs every row
    written. Returns {'added_roles'}: [role_code], or [] for the no-op."""
    actor = active_user(session)
    context = _company_context(session, company_id)
    authorize(context, USERS_MANAGE, record_type="app_user", record_id=target_user_id)
    target = _target(session, target_user_id)
    if target["is_master"] == 1:
        raise ValidationError("The Master has access to every company and needs no access rows")
    if _grant_row(session.master_db_path, target_user_id, company_id) is None:
        raise NotFoundError("That user has no access row in this company; use grant access")
    _check_assignable(actor, context, role_code)
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        row = conn.execute("SELECT role_code FROM user_company_access WHERE user_id = ? AND company_id = ? "
                           "AND access_mode = 'Grant'", (target_user_id, company_id)).fetchone()
        if row is None:                                   # denied or removed since the check above
            raise NotFoundError("That user has no access row in this company; use grant access")
        rows =[r["role_code"] for r in conn.execute(
            "SELECT role_code FROM user_company_role WHERE user_id = ? AND company_id = ?",
            (target_user_id, company_id))]
        held = rows or ([row["role_code"]] if row["role_code"] is not None else [])
        if role_code in held:
            return {"added_roles": []}
        for code in sorted({*held, role_code} - set(rows)):
            conn.execute("INSERT INTO user_company_role (user_id, company_id, role_code, granted_by, granted_at) "
                         "VALUES (?, ?, ?, ?, ?)", (target_user_id, company_id, code, session.user_id, context.now))
    return {"added_roles": [role_code]}


def deny_access(session, target_user_id, company_id, *, confirm_removal=False):
    """Deny a user this company (also narrows access inherited from a parent); clears its role rows (MR8), confirmed
    as in grant_access. Returns {'removed_roles'}."""
    actor = active_user(session)
    context = _company_context(session, company_id)
    authorize(context, USERS_MANAGE, record_type="app_user", record_id=target_user_id)
    target = _target(session, target_user_id)
    if target["is_master"] == 1:
        raise ValidationError("The Master's access cannot be removed")
    _guard_admin_removal(actor, context, target_user_id, new_role=None)
    with write_transaction(session.master_db_path, _Actor(session.user_id)) as conn:
        before = _companies_without_admin(conn)
        conn.execute(
            "INSERT INTO user_company_access (user_id, company_id, role_code, access_mode) VALUES (?, ?, NULL, 'Deny') "
            "ON CONFLICT (user_id, company_id) DO UPDATE SET role_code = NULL, access_mode = 'Deny'",
            (target_user_id, company_id))
        removed = _remove_role_rows(conn, target_user_id, company_id, keep=None)
        _check_admins_kept(conn, before)
        _confirm_removal(removed, confirm_removal)
    return {"removed_roles": removed}


# --- internals -------------------------------------------------------------------------------

def _remove_role_rows(conn, user_id, company_id, *, keep):
    """MR8: delete the user's role rows in that company except `keep` (the role being set); the audit triggers log
    each deleted row. Returns the removed role codes, sorted."""
    removed = sorted(r["role_code"] for r in conn.execute(
        "SELECT role_code FROM user_company_role WHERE user_id = ? AND company_id = ?", (user_id, company_id))
        if r["role_code"] != keep)
    for role_code in removed:
        conn.execute("DELETE FROM user_company_role WHERE user_id = ? AND company_id = ? AND role_code = ?",
                     (user_id, company_id, role_code))
    return removed


def _grant_row(master_db_path, user_id, company_id):
    conn = read_connection(master_db_path)
    try:
        return conn.execute("SELECT role_code FROM user_company_access WHERE user_id = ? AND company_id = ? "
                            "AND access_mode = 'Grant'", (user_id, company_id)).fetchone()
    finally:
        conn.close()


def _confirm_removal(removed, confirmed):
    """Raised inside the transaction after every other check, so it rolls back and the person confirms only a
    change that would otherwise be saved (owner, 2026-11-17)."""
    if removed and confirmed is not True:
        raise ConfirmationRequiredError(removed)


def _company_context(session, company_id):
    """A ServiceContext for the target company, its file resolved from the registry."""
    conn = read_connection(session.master_db_path)
    try:
        row = conn.execute("SELECT database_file_path FROM company_registry WHERE company_id = ?",
                           (company_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise NotFoundError(f"No such company: {company_id}")
    return ServiceContext(user_id=session.user_id, company_id=company_id, origin="Human",
                          company_db_path=resolve_company_path(row["database_file_path"]),
                          master_db_path=session.master_db_path)


def _target(session, user_id):
    conn = read_connection(session.master_db_path)
    try:
        row = conn.execute("SELECT user_id, username, is_master, is_active FROM app_user WHERE user_id = ?",
                           (user_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise NotFoundError(f"No such user: {user_id}")
    return row


def _role_permissions(context, role_code):
    """(is_active, permission set) for a role in the context's company, or None if it does not exist."""
    conn = read_connection(context.company_db_path)
    try:
        role = conn.execute("SELECT is_active FROM role WHERE role_code = ?", (role_code,)).fetchone()
        if role is None:
            return None
        codes = {r[0] for r in conn.execute("SELECT permission_code FROM role_permission WHERE role_code = ?",
                                             (role_code,))}
    finally:
        conn.close()
    return role["is_active"] == 1, codes


def _check_assignable(actor, context, role_code):
    info = _role_permissions(context, role_code)
    if info is None:
        raise NotFoundError(f"No such role in this company: {role_code}")
    active, codes = info
    if not active:
        raise ValidationError(f"The role {role_code} is inactive")
    if actor["is_master"] == 1:
        return
    if role_code == "Admin":
        authz.deny(context, USERS_MANAGE, record_type="role", message=ADMIN_ROLE_IS_THE_MASTERS)
    actor_access = authz.current_access(context)
    if actor_access.is_admin:
        return
    held = set()                     # MR2: the union of the actor's active roles' permissions
    for actor_role in actor_access.role_codes:
        info = _role_permissions(context, actor_role)
        held |= info[1] if info else set()
    if not codes <= held:
        authz.deny(context, USERS_MANAGE, record_type="role", message=BROADER_ROLE)


def _guard_admin_removal(actor, context, target_user_id, *, new_role):
    """Changing away from, or denying, an Admin (direct or inherited) is the Master's call."""
    if actor["is_master"] == 1 or new_role == "Admin":
        return
    conn = read_connection(context.master_db_path)
    try:
        is_admin = "Admin" in authz._access_roles(conn, target_user_id, context.company_id)
    finally:
        conn.close()
    if is_admin:
        authz.deny(context, USERS_MANAGE, record_type="app_user", record_id=target_user_id,
                   message=ADMIN_CHANGE_IS_THE_MASTERS)


def _holds_admin_anywhere(session, user_id):
    conn = read_connection(session.master_db_path)
    try:
        companies = [r[0] for r in conn.execute("SELECT company_id FROM company_registry")]
        return any("Admin" in authz._access_roles(conn, user_id, c) for c in companies)
    finally:
        conn.close()


def _member_companies(session, user_id):
    """The companies the user is a member of: their Grant rows (an inherited subsidiary is not another membership)."""
    conn = read_connection(session.master_db_path)
    try:
        return [r[0] for r in conn.execute(
            "SELECT company_id FROM user_company_access WHERE user_id = ? AND access_mode = 'Grant' "
            "ORDER BY company_id", (user_id,))]
    finally:
        conn.close()


def _companies_without_admin(conn):
    """Active companies with no active non-Master user whose effective role is Admin."""
    users = [r[0] for r in conn.execute(
        "SELECT user_id FROM app_user WHERE is_active = 1 AND is_master = 0 "
        "AND user_id IN (SELECT user_id FROM user_company_access)")]
    missing = set()
    for (company_id,) in conn.execute("SELECT company_id FROM company_registry WHERE is_active = 1").fetchall():
        if not any("Admin" in authz._access_roles(conn, user_id, company_id) for user_id in users):
            missing.add(company_id)
    return missing


def _check_admins_kept(conn, before):
    if _companies_without_admin(conn) - before:
        raise ValidationError("That would leave a company without an Admin")
