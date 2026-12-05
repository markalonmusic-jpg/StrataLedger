"""authorize(): the service layer's permission check (CLAUDE.md rule 10).

docs/roles_permissions_design.md sections 7-9. Every service function that
writes, or reads protected data, calls authorize() first, before it opens its
write transaction (a static test enforces the order).

Decision order, first match wins:
 1. Unknown permission code: ValueError (a programming error; nothing logged).
 2. Agent origin and the code is not in AGENT_ALLOWED: deny (Admin and Master
    included), before any database read.
 3. Master DB: the user must exist and be active. A user whose password was
    reset (must_change_password) gets PasswordChangeRequiredError instead.
 4. Master DB: the company must exist and be active, and context.company_db_path
    must be the registered file (resolved under BASE_PROJECT_DIR); a mismatch is
    denied without writing into the wrong file. An inactive company is denied
    to everyone, except the Master for company.backup / company.restore.
 5. The Master (app_user.is_master = 1): allow.
 6. Master DB: the user's access row for the company, else the nearest one up
    the parent_company_id chain. 'Deny' or no row: deny. The user's roles are
    that row's company's user_company_role rows, else the row's role_code (MR2);
    none: deny.
 7. Company DB: roles that do not exist or are inactive are skipped (none
    exist: no access; none active: role inactive). Admin in any role: allow.
    Otherwise at least one role must hold the permission; the permissions are
    the union of the roles.
 8. Project scope: when every role granting a PROJECT_SCOPED permission has
    project_scope 'Assigned' (MR3), it is allowed only for a project in
    user_project_scope, and denied when no project is given.

Both databases are read on EVERY call through fresh read-only connections, so a
role, access or scope change applies on the next call. A denial raises
PermissionDeniedError with a plain sentence that says why and what to do next
(decision R27: never the permission code), and writes an access_event holding
the code in its own short transaction, committed independently, so the log
survives the caller's rollback. If that write cannot get the lock, the event is
written to the error log file instead; the denial is raised either way.
"""
import logging
import re
import sqlite3
from collections import namedtuple
from types import MappingProxyType

import modules.database as database
from modules.services import money, permissions
from modules.services.errors import PasswordChangeRequiredError, PermissionDeniedError, ValidationError
from modules.services.paths import resolve_company_path, same_file

ACCESS_EVENT_BUSY_TIMEOUT_MS = 2000
_MASTER_ONLY_WHEN_INACTIVE = frozenset({"company.backup", "company.restore"})
_logger = logging.getLogger("strataledger")



class Access(namedtuple("Access", "is_master role_codes")):
    """The user's Master flag and the active role codes in the company, sorted (MR2)."""
    __slots__ = ()

    @property
    def is_admin(self):
        return "Admin" in self.role_codes


# Why a permission check denied (decision R27). The sentence comes from the reason; the code goes to the log only.
AGENT = "agent"                        # an agent asked for a code outside AGENT_ALLOWED
ROLE = "role"                          # the role does not hold the permission
PROJECT = "project"                    # project scope: the project is not assigned to the user
NO_PROJECT = "no project"              # project scope: no project was given
NO_ACCESS = "no access"                # no access row, a Deny row, no role, or the role is missing
ROLE_INACTIVE = "role inactive"
USER_INACTIVE = "user inactive"        # inactive or missing user
NO_COMPANY = "no company"              # the company is not in the registry
ARCHIVED = "archived"                  # an inactive company, for a user with access to it
ARCHIVED_MASTER = "archived, master"   # an inactive company, for the Master (anything but backup or restore)
WRONG_FILE = "wrong file"              # the context's file is not the registered one
DENIAL_REASONS = frozenset({AGENT, ROLE, PROJECT, NO_PROJECT, NO_ACCESS, ROLE_INACTIVE, USER_INACTIVE, NO_COMPANY,
                            ARCHIVED, ARCHIVED_MASTER, WRONG_FILE})

AGENT_CANNOT_POST = "The AI assistant cannot post entries; a person posts the entry after it is approved."
USER_INACTIVE_MESSAGE = "Your user account is inactive; ask an Admin or the Master to reactivate it."
_FIXED_MESSAGES = MappingProxyType({
    NO_ACCESS: "You do not have access to this company; ask an Admin to give you access.",
    ROLE_INACTIVE: "Your role in this company is inactive; ask an Admin to reactivate it or give you another role.",
    USER_INACTIVE: USER_INACTIVE_MESSAGE,
    NO_COMPANY: "This company is no longer in the company list; close it and open a company from the list.",
    ARCHIVED: "This company is archived; only the Master can back it up or restore it.",
    ARCHIVED_MASTER: "This company is archived; restore it from the company list first, then try again.",
    WRONG_FILE: "This company file is not the one registered for the company; close it and open the company "
                "from the company list.",
})


def denial_message(origin, permission, reason):
    """The sentence a person sees for a denial: why, and what to do next. Never the permission code (R27)."""
    if reason in _FIXED_MESSAGES:
        return _FIXED_MESSAGES[reason]
    action = _action_words(permission)
    if reason == AGENT:     # a code an agent may never use; an allowed code its user's role lacks gets the role one
        if permission == "je.post":
            return AGENT_CANNOT_POST
        return f"The AI assistant cannot {action}; a person must do this."
    if reason == PROJECT:
        return f"You can {action} only for projects assigned to you; ask an Admin to assign this project to you."
    if reason == NO_PROJECT:
        return f"You can {action} only for a project assigned to you; choose one of your projects first."
    return f"Your role does not allow you to {action}; ask an Admin to add this to your role."


def _action_words(permission):
    """'Send (post) invoices' -> 'send invoices': the permission's description as words inside a sentence."""
    entry = permissions.PERMISSIONS.get(permission)
    if entry is None:
        return "do this"
    words = re.sub(r"\s*\([^)]*\)", "", entry.description).strip()
    return words[:1].lower() + words[1:]


class _WrongCompanyFile(Exception):
    """The context's company_db_path is not the file registered for its company.

    no_access: the user has no access either; they are told only that (R36), and nothing is written to the file.
    """

    def __init__(self, no_access=False):
        super().__init__()
        self.no_access = no_access


AUTO_POST_PERMISSION = "je.post"


def authorize(context, permission, project_id=None, *, record_type=None, record_id=None, agent_auto_post=False):
    """Return None if allowed; otherwise log the denial and raise PermissionDeniedError.

    agent_auto_post (B2 item 2; owner 12/01 20:40, 12/02 14:40 answer 4): only ledger.auto_post_entry passes it (a
    static test), only with je.post and an Agent context. The assistant then posts as the person it runs as, so the
    person's own roles must hold je.post; the six auto-post checks follow inside the posting service. Nothing else
    in AGENT_ALLOWED changes."""
    if permission not in permissions.PERMISSIONS:
        raise ValueError(f"Unknown permission code: {permission!r}")
    if agent_auto_post and (permission != AUTO_POST_PERMISSION or context.origin != "Agent"):
        raise ValueError("agent_auto_post is only for the assistant posting its own entry (je.post)")
    if context.origin == "Agent" and permission not in permissions.AGENT_ALLOWED and not agent_auto_post:
        _deny(context, permission, "Agent", record_type, record_id, denial_message(context.origin, permission, AGENT))
    allowed, is_master, reason = _checked_decide(context, permission, project_id)
    if not allowed:
        _deny(context, permission, _actor_type(context, is_master), record_type, record_id,
              denial_message(context.origin, permission, reason))


def is_allowed(context, permission, project_id=None):
    """The same decision as authorize(), without logging or raising on a plain denial."""
    if permission not in permissions.PERMISSIONS:
        raise ValueError(f"Unknown permission code: {permission!r}")
    if context.origin == "Agent" and permission not in permissions.AGENT_ALLOWED:
        return False
    try:
        return _decide(context, permission, project_id)[0]
    except _WrongCompanyFile:
        return False


def check_company_access(context):
    """May the user open this company at all? (Master, or a Grant row with an active role.)

    The same order as authorize() without a permission code; a denial is logged
    with record_type 'company'. An inactive company opens only for the Master.
    """
    allowed, is_master, reason = _checked_decide(context, None, None)
    if not allowed:
        _deny(context, None, _actor_type(context, is_master), "company", context.company_id,
              denial_message(context.origin, None, reason))


def _checked_decide(context, permission, project_id):
    try:
        return _decide(context, permission, project_id)
    except _WrongCompanyFile as wrong:
        _logger.error("context company file does not match the registry: company_id=%s user=%s permission=%s",
                      context.company_id, context.user_id, permission)
        # Not _deny: its access_event row would go into the unchecked file. The log line above is the record.
        sentence = _FIXED_MESSAGES[NO_ACCESS] if wrong.no_access else _FIXED_MESSAGES[WRONG_FILE]
        raise PermissionDeniedError(sentence) from None


def deny(context, permission=None, *, record_type=None, record_id=None, message=None):
    """Log a denial decided by another service rule and raise PermissionDeniedError.

    Used for rules beyond the permission itself (an approval slot the user cannot
    fill, the separate-approver rule, a non-person approving). `message` is the
    sentence the person sees; without one it is the role sentence for the permission
    (denial_message). Call it before opening a write transaction.
    """
    is_master = False if context.origin == "Agent" else current_access(context).is_master
    _deny(context, permission, _actor_type(context, is_master), record_type, record_id, message)


def record_denial(context, permission=None, *, record_type=None, record_id=None):
    """Log a denial without raising: for a refusal raised inside a write transaction, logged after its rollback
    (errors.DeferredDenialError). On a lock or database error the event goes to the error log file instead."""
    is_master = False if context.origin == "Agent" else current_access(context).is_master
    _write_access_event(
        context.company_db_path, user_id=context.user_id, actor_type=_actor_type(context, is_master),
        event_type="Denied", permission_code=permission, record_type=record_type, record_id=record_id,
        origin=context.origin, now=context.now,
    )


def current_access(context):
    """The user's Master flag and active role codes in the context's company, read fresh (MR2)."""
    master = database.get_readonly_connection(context.master_db_path)
    try:
        user = master.execute("SELECT is_master FROM app_user WHERE user_id = ?", (context.user_id,)).fetchone()
        if user is None:
            return Access(False, ())
        if user["is_master"] == 1:
            return Access(True, ())
        role_codes = _access_roles(master, context.user_id, context.company_id)
    finally:
        master.close()
    if not role_codes:
        return Access(False, ())
    company = database.get_readonly_connection(context.company_db_path)
    try:
        return Access(False, tuple(r["role_code"] for r in _role_rows(company, role_codes) if r["is_active"] == 1))
    finally:
        company.close()


# Who a person sees in job lists (MR3, owner 2026-12-03 18:05): `limited` is True when every active role of the person
# has project scope 'Assigned'; `project_ids` is then the sorted ids in user_project_scope. Not limited: ().
JobScope = namedtuple("JobScope", "limited project_ids")
# Read-only like every services table (B2 merge prompt, after svv6); namedtuple only writes it, never reads it.
JobScope._field_defaults = MappingProxyType(JobScope._field_defaults)


def job_scope(context):
    """The person's job scope now, read fresh, for any role, with or without project.view (the assistant's "only
    their jobs" lists call it).

    Limited when every active role the person holds is 'Assigned'; one active 'All' role, an Admin role or the Master
    is not limited (the same union rule as authorize, MR3). Fails closed: a person with no access, an inactive user,
    an archived company or a file that is not the registered one is limited to no jobs. The assistant's context gets
    the person's own answer. A plain read: a denial logs and raises nothing; any unexpected error is logged (its type
    only) and also answers limited-and-empty.
    """
    try:
        return _job_scope(context)
    except Exception as error:      # fail closed on anything (owner 2026-12-03 22:02); the type only: no data in the log
        _logger.error("job_scope failed, limited to no jobs: %s", type(error).__name__)
        return JobScope(True, ())


def _job_scope(context):
    try:
        allowed, is_master, _ = _decide(context, None, None)
    except _WrongCompanyFile:
        return JobScope(True, ())
    if not allowed:
        return JobScope(True, ())
    if is_master:
        return JobScope(False, ())
    access = current_access(context)
    if access.is_admin or not access.role_codes:
        return JobScope(not access.is_admin, ())
    company = database.get_readonly_connection(context.company_db_path)
    try:
        roles = [r for r in _role_rows(company, access.role_codes) if r["is_active"] == 1]
        if not roles or any(r["project_scope"] != "Assigned" for r in roles):
            return JobScope(not roles, ())
        return JobScope(True, tuple(r["project_id"] for r in company.execute(
            "SELECT project_id FROM user_project_scope WHERE user_id = ? ORDER BY project_id", (context.user_id,))))
    finally:
        company.close()


def granting_roles(context, permission):
    """The user's active role codes that hold the permission, sorted; Admin first when the user holds it (MR5)."""
    access = current_access(context)
    if not access.role_codes:
        return ()
    company = database.get_readonly_connection(context.company_db_path)
    try:
        holding = _holding(company, access.role_codes, permission)
    finally:
        company.close()
    return (("Admin",) if access.is_admin else ()) + tuple(c for c in access.role_codes if c in holding)


def record_company_open(context):
    """Write an 'Open company' access_event when the Master opens a company. Returns True if written."""
    if not current_access(context).is_master:
        return False
    _write_access_event(context.company_db_path, user_id=context.user_id, actor_type="Master",
                        event_type="Open company", origin=context.origin, now=context.now)
    return True


def check_approval_limit(context, document_type, amount_cents, project_id=None, *, record_type=None, record_id=None,
                         not_counted=frozenset()):
    """Authorize the document's approve permission, then its approval limit.

    Master and Admin are unlimited. Otherwise the role needs an approval_limit row
    for the document type with max_amount_cents >= amount_cents. not_counted: user ids the refusal does not
    count as holders of a role that could approve (R37: the creator and submitter when separation is on).
    """
    if document_type not in permissions.APPROVE_PERMISSION:
        raise ValueError(f"Unknown document type: {document_type!r}")
    permission = permissions.APPROVE_PERMISSION[document_type]
    authorize(context, permission, project_id, record_type=record_type, record_id=record_id)
    access = current_access(context)
    if access.is_master or access.is_admin:
        return
    company = database.get_readonly_connection(context.company_db_path)
    try:
        # MR4: the highest limit among the active roles that hold the approve permission.
        holding = sorted(_holding(company, access.role_codes, permission))
        limit = company.execute(
            f"SELECT MAX(max_amount_cents) FROM approval_limit WHERE document_type = ? "
            f"AND role_code IN ({_marks(holding)})", (document_type, *holding),
        ).fetchone()[0] if holding else None
    finally:
        company.close()
    if limit is None or amount_cents > limit:
        row = None if limit is None else {"max_amount_cents": limit}
        names = _roles_that_can_approve(context, permission, document_type, amount_cents, not_counted)
        who = _ask_target(names, _admin_target(context, not_counted))
        if who is None:
            message = NO_ONE_ELSE_CAN_APPROVE
        elif row is None and who == "an Admin":
            message = (f"Your role has no approval limit for {_with_article(document_type.lower())}; ask an Admin "
                       f"to set one or to approve it.")
        elif row is None:
            message = (f"Your role has no approval limit for {_with_article(document_type.lower())}; ask an Admin "
                       f"to set one, or ask {who} to approve it.")
        else:
            message = (f"This amount ({money.text(amount_cents)}) is over your approval limit "
                       f"({money.text(row['max_amount_cents'])}); ask {who} to approve it.")
        _deny(context, permission, "User", record_type, record_id, message)


# R39: with separation on, the creator and submitter are left out, and no one else (no role holder, no other
# Admin, not the Master) can approve.
NO_ONE_ELSE_CAN_APPROVE = ("No one else in this company can approve it; add another approver, or turn off "
                           "separation of duties in Settings > Controls.")


def _ask_target(names, admin):
    """'someone in the Controller or PM role, or an Admin,' from the role names and the Admin target (R34, R39).
    None when there is no one to ask."""
    if not names:
        return admin
    roles = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"
    if admin is None:
        return f"someone in the {roles} role"
    if len(names) == 1:
        return f"someone in the {roles} role or {admin}"
    return f"someone in the {roles} role, or {admin},"     # "...role, or an Admin, to approve it"


def _admin_target(context, not_counted):
    """Who beyond the role holders can approve (R39). 'an Admin' when no one is left out (separation off) or no
    one left out is an Admin; 'another Admin' when one left out is an Admin and another active Admin holds the
    role here; else 'the Master' when the Master is active and not left out; else None."""
    if not not_counted:
        return "an Admin"
    master = database.get_readonly_connection(context.master_db_path)
    try:
        users = master.execute("SELECT user_id, is_master FROM app_user WHERE is_active = 1 "
                               "ORDER BY user_id").fetchall()
        admins = {u["user_id"] for u in users if u["is_master"] == 0
                  and "Admin" in _access_roles(master, u["user_id"], context.company_id)}
    finally:
        master.close()
    available = admins - set(not_counted)
    if available:
        return "another Admin" if admins & set(not_counted) else "an Admin"
    if any(u["is_master"] == 1 and u["user_id"] not in not_counted for u in users):
        return "the Master"
    return None


def _roles_that_can_approve(context, permission, document_type, amount_cents, not_counted=frozenset()):
    """The names of the active roles holding the permission whose limit covers the amount, and only those at least
    one active user holds here (R34), users in not_counted aside (R37). Admin is never listed (_admin_target)."""
    company = database.get_readonly_connection(context.company_db_path)
    try:
        candidates = [(r["role_code"], r["name"]) for r in company.execute(
            "SELECT role.role_code, role.name FROM role "
            "JOIN role_permission ON role_permission.role_code = role.role_code "
            "AND role_permission.permission_code = ? "
            "JOIN approval_limit ON approval_limit.role_code = role.role_code AND approval_limit.document_type = ? "
            "WHERE role.is_active = 1 AND role.role_code <> 'Admin' AND approval_limit.max_amount_cents >= ? "
            "ORDER BY role.name", (permission, document_type, amount_cents))]
    finally:
        company.close()
    held = _held_roles(context, {code for code, _ in candidates}, not_counted) if candidates else set()
    return [name for code, name in candidates if code in held]


def _held_roles(context, role_codes, not_counted=frozenset()):
    """The role codes among `role_codes` that at least one active user other than the Master, and not in
    `not_counted`, holds in the context's company, by the same nearest-row rule as the access check (a Deny row
    holds nothing)."""
    master = database.get_readonly_connection(context.master_db_path)
    try:
        held = set()
        for user in master.execute("SELECT user_id FROM app_user WHERE is_active = 1 AND is_master = 0 "
                                   "ORDER BY user_id").fetchall():
            if user["user_id"] in not_counted:
                continue
            held.update(set(_access_roles(master, user["user_id"], context.company_id)) & set(role_codes))
        return held
    finally:
        master.close()


def _with_article(noun):
    return ("an " if noun[:1] in "aeiou" else "a ") + noun


# --- internals -----------------------------------------------------------------------

def _decide(context, permission, project_id):
    """Return (allowed, is_master, reason); reason is None when allowed. Reads both databases; never writes."""
    master = database.get_readonly_connection(context.master_db_path)
    try:
        user = master.execute(
            "SELECT is_active, is_master, must_change_password FROM app_user WHERE user_id = ?", (context.user_id,)
        ).fetchone()
        if user is None or user["is_active"] != 1:
            return False, False, USER_INACTIVE
        if user["must_change_password"] == 1:
            raise PasswordChangeRequiredError("Change your password before continuing")
        is_master = user["is_master"] == 1
        company = master.execute(
            "SELECT is_active, database_file_path FROM company_registry WHERE company_id = ?", (context.company_id,)
        ).fetchone()
        if company is None:     # only the Master learns that the company is missing (no oracle for others)
            return False, is_master, NO_COMPANY if is_master else NO_ACCESS
        # R36: a user without access learns only that, never whether the file is the registered one. The file is
        # still compared first, so a denial is never written into a file that is not the company's.
        role_codes = () if is_master else _access_roles(master, context.user_id, context.company_id)
        no_access = not is_master and not role_codes
        try:
            registered = resolve_company_path(company["database_file_path"])
        except ValidationError:
            raise _WrongCompanyFile(no_access) from None
        if not same_file(registered, context.company_db_path):
            raise _WrongCompanyFile(no_access)
        if no_access:
            return False, False, NO_ACCESS
        if company["is_active"] != 1:
            allowed = is_master and (permission is None or permission in _MASTER_ONLY_WHEN_INACTIVE)
            if allowed:
                return True, True, None
            if is_master:
                return False, True, ARCHIVED_MASTER
            return False, False, ARCHIVED     # only a user with access gets here (R36)
        if is_master:
            return True, True, None
    finally:
        master.close()

    company = database.get_readonly_connection(context.company_db_path)
    try:
        roles = _role_rows(company, role_codes)
        if not roles:
            return False, False, NO_ACCESS
        active = [r for r in roles if r["is_active"] == 1]
        if not active:
            return False, False, ROLE_INACTIVE
        if permission is None:  # check_company_access: an active role is enough
            return True, False, None
        holding = _holding(company, [r["role_code"] for r in active], permission)
        granting = [r for r in active if r["role_code"] == "Admin" or r["role_code"] in holding]
        if not granting:
            return False, False, ROLE
        if (all(r["project_scope"] == "Assigned" for r in granting)
                and permission in permissions.PROJECT_SCOPED):
            if project_id is None:
                return False, False, NO_PROJECT
            if company.execute(
                "SELECT 1 FROM user_project_scope WHERE user_id = ? AND project_id = ?", (context.user_id, project_id)
            ).fetchone() is None:
                return False, False, PROJECT
        return True, False, None
    finally:
        company.close()


def _access_roles(master, user_id, company_id):
    """The role codes from the nearest access row (this company, then up the parent chain), sorted (MR2).

    A Deny row or no row: (). A Grant row: its own company's user_company_role rows, else its role_code. Whether
    the roles exist and are active is the company file's business (_role_rows).
    """
    seen = set()
    current = company_id
    while current is not None and current not in seen:
        seen.add(current)
        row = master.execute(
            "SELECT role_code, access_mode FROM user_company_access WHERE user_id = ? AND company_id = ?",
            (user_id, current),
        ).fetchone()
        if row is not None:
            if row["access_mode"] == "Deny":
                return ()
            rows = tuple(r["role_code"] for r in master.execute(
                "SELECT role_code FROM user_company_role WHERE user_id = ? AND company_id = ? ORDER BY role_code",
                (user_id, current)))
            if rows:
                return rows
            return () if row["role_code"] is None else (row["role_code"],)
        parent = master.execute(
            "SELECT parent_company_id FROM company_registry WHERE company_id = ?", (current,)
        ).fetchone()
        current = parent["parent_company_id"] if parent else None
    return ()


def _marks(values):
    return ", ".join("?" for _ in values)


def _role_rows(company, role_codes):
    """The company's role rows (role_code, is_active, project_scope) for the codes that exist, by role_code."""
    codes = sorted(set(role_codes))
    if not codes:
        return []
    return company.execute(f"SELECT role_code, is_active, project_scope FROM role WHERE role_code IN "
                           f"({_marks(codes)}) ORDER BY role_code", codes).fetchall()


def _holding(company, role_codes, permission):
    """The codes among role_codes whose role_permission rows hold the permission."""
    codes = sorted(set(role_codes))
    if not codes:
        return set()
    return {r["role_code"] for r in company.execute(
        f"SELECT role_code FROM role_permission WHERE permission_code = ? AND role_code IN ({_marks(codes)})",
        (permission, *codes))}


def _actor_type(context, is_master):
    if context.origin == "Agent":
        return "Agent"
    return "Master" if is_master else "User"


def _deny(context, permission, actor_type, record_type, record_id, message=None):
    _write_access_event(
        context.company_db_path, user_id=context.user_id, actor_type=actor_type, event_type="Denied",
        permission_code=permission, record_type=record_type, record_id=record_id, origin=context.origin,
        now=context.now,
    )
    if message is None:
        message = denial_message(context.origin, permission, ROLE if permission else NO_ACCESS)
    raise PermissionDeniedError(message)


def _write_access_event(company_db_path, *, user_id, actor_type, event_type, now, permission_code=None,
                        record_type=None, record_id=None, origin=None):
    """Append one access_event in its own short transaction. Never stores field values.

    Excluded from the rule-10 static test by name: it is the denial log writer.
    On a lock or database error the event goes to the error log file instead.
    """
    try:
        conn = database.get_connection(company_db_path)
        try:
            conn.isolation_level = None
            database.set_busy_timeout(conn, ACCESS_EVENT_BUSY_TIMEOUT_MS)
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO access_event (occurred_at, user_id, actor_type, event_type, permission_code, "
                    "record_type, record_id, origin) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (now, user_id, actor_type, event_type, permission_code, record_type, record_id, origin),
                )
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()
        return True
    except sqlite3.Error as error:
        _logger.error(
            "access_event not written (%s): event=%s permission=%s user=%s actor=%s record_type=%s record_id=%s",
            error, event_type, permission_code, user_id, actor_type, record_type, record_id,
        )
        return False
