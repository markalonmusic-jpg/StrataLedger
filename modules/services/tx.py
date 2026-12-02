"""Transaction helpers: the only way services touch a company database.

write_transaction sets audit_context so the audit triggers in the baseline know
who is writing. In the company file it also sets `origin` and `agent_run_id`
("AI and vendor enablers"), which every audit trigger copies.

Services call authorize() BEFORE opening a write transaction (rule 10, static
test): a denial is then logged in its own transaction and never waits on, or is
rolled back with, the caller's.

A database error that reaches write_transaction (one the service did not turn into
its own sentence) is logged with its details and raised as SaveFailedError, whose
plain sentence is all the person sees (decision R35).
"""
import logging
import os
import socket
import sqlite3
from contextlib import contextmanager

import config
import modules.database as database
from modules.services.errors import DeferredDenialError, PermissionDeniedError, SaveFailedError

_logger = logging.getLogger("strataledger")


@contextmanager
def write_transaction(db_path, context):
    """Yield a connection inside BEGIN IMMEDIATE with audit_context set.

    Commits on success (after clearing audit_context so a user never leaks into
    a later write), rolls back everything, including the audit_context change,
    on any exception, and always closes the connection. A read-only context (Auditor) cannot open a write
    on its company file; it may still record in the master (a verification result, design section 6).
    """
    if getattr(context, "read_only", False) and str(db_path) == str(context.company_db_path):
        raise PermissionDeniedError("This company is open read-only; open it with a role that can make changes, "
                                    "or ask an Admin.")
    conn = None
    deferred = None
    # Only the company file stamps origin and agent_run_id (the agent never writes the master).
    company_path = getattr(context, "company_db_path", None)   # a master-only actor (auth) carries none
    stamp = AuditStamp(context, company=company_path is not None and _same_file(db_path, company_path))
    # An assistant write runs on its own locked connection (owner 2026-12-02 14:16, decisions v177).
    assistant = stamp.company and context.origin == "Agent"
    finished = False
    try:
        if assistant:
            conn = open_assistant_connection(db_path, user_id=context.user_id, agent_run_id=context.agent_run_id,
                                             now=context.now)
        else:
            conn = database.get_connection(db_path)
            conn.isolation_level = None  # explicit transaction control
            conn.execute("BEGIN IMMEDIATE")
        try:
            if assistant:
                yield conn
                finished = True
                finish_assistant_connection(conn, commit=True)
            else:
                stamp.begin(conn)
                yield conn
                stamp.end(conn)
                conn.execute("COMMIT")
        except BaseException as error:
            if assistant:
                if not finished:
                    finished = True
                    finish_assistant_connection(conn, commit=False)
            elif conn.in_transaction:
                conn.execute("ROLLBACK")
            if isinstance(error, DeferredDenialError):
                deferred = error
            raise
    except sqlite3.Error as error:     # R35: rolled back above; the details go to the log only
        # Only this error: an earlier one it interrupted (a service sentence that may quote typed text) is not
        # printed with it.
        error.__suppress_context__ = True
        _logger.error("a database error stopped a save; nothing was saved", exc_info=error)
        raise SaveFailedError() from None
    finally:
        if conn is not None:
            conn.close()
        if deferred is not None:      # a refusal raised inside the transaction: logged now, in its own transaction
            try:
                deferred.log_denial()
            except Exception as error:              # never hide the refusal itself (step-reviewer finding 6)
                _logger.error("the denial row could not be written after a rollback", exc_info=error)


def _same_file(a, b):
    """True when two paths name the same file, whatever their spelling (case, relative or absolute)."""
    return os.path.normcase(os.path.abspath(os.fspath(a))) == os.path.normcase(os.path.abspath(os.fspath(b)))


_STAMP_TABLE = "audit_context"
_CLEAR_STAMP = ("UPDATE audit_context SET user_id = NULL, terminal_id = NULL, software_version_tag = NULL, "
                "origin = NULL, agent_run_id = NULL WHERE id = 1")


def open_assistant_connection(db_path, *, user_id, agent_run_id, now):
    """The one way an assistant write gets a connection (owner 2026-12-02 14:16, decisions v177): a fresh connection,
    one transaction, stamped 'Agent' once and then locked (database.lock_assistant_connection), so nothing sent through
    it can change or clear the stamp, change the schema, attach a file, write a PRAGMA or end the transaction. One
    assistant write transaction = one fresh connection, never shared with a person's work. The caller ends it with
    finish_assistant_connection; write_transaction does this for every Agent context in the company file."""
    conn = database.get_assistant_connection(db_path)
    try:
        conn.isolation_level = None   # explicit transaction control; Python opens no transaction of its own
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE audit_context SET user_id = ?, terminal_id = ?, software_version_tag = ?, set_at = ?, "
                     "origin = 'Agent', agent_run_id = ? WHERE id = 1",
                     (user_id, socket.gethostname(), config.APP_VERSION, now, agent_run_id))
        database.lock_assistant_connection(conn, _STAMP_TABLE)
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        conn.close()
        raise
    return conn


def finish_assistant_connection(conn, *, commit):
    """End an assistant transaction and close its connection; only tx.py does this. The stamp is a row in the shared
    file, so it is removed before COMMIT (a stamp left behind would block the next person, or be cleared by them and
    leave a later assistant write unstamped). The removal is tx.py's own step, run unlocked; no statement sent
    through the connection can do it. A roll-back removes it with everything else."""
    try:
        with conn._unlocked():
            if commit:
                conn.execute(_CLEAR_STAMP)
                conn.execute("COMMIT")
            elif conn.in_transaction:
                conn.execute("ROLLBACK")
    except BaseException:
        with conn._unlocked():
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


class AuditStamp:
    """Sets audit_context for one transaction so the audit triggers name who is writing (H4: only here). Used by
    write_transaction and by the add-on migration runner (HA9)."""

    def __init__(self, context, company=False):
        self.context = context
        self.company = company   # True for the company file, whose audit_context also holds origin and agent_run_id

    def begin(self, conn):
        if isinstance(conn, database.AssistantConnection):   # stamped once when opened; never restamped (v177)
            return
        conn.execute(
            "UPDATE audit_context SET user_id = ?, terminal_id = ?, "
            "software_version_tag = ?, set_at = ? WHERE id = 1",
            (self.context.user_id, socket.gethostname(), config.APP_VERSION, self.context.now),
        )
        if self.company:
            conn.execute("UPDATE audit_context SET origin = ?, agent_run_id = ? WHERE id = 1",
                         (self.context.origin, self.context.agent_run_id))

    def end(self, conn):
        """Cleared before COMMIT, so a user never leaks into a later write. In the company file every stamp column is
        cleared in one statement: while the origin is 'Agent' that is the only change the schema allows
        (audit_context_agent_stamp_locked, owner 2026-12-02 12:35). Skipped on an assistant connection, whose stamp
        only finish_assistant_connection removes (v177)."""
        if isinstance(conn, database.AssistantConnection):
            return
        if self.company:
            conn.execute("UPDATE audit_context SET user_id = NULL, terminal_id = NULL, software_version_tag = NULL, "
                         "origin = NULL, agent_run_id = NULL WHERE id = 1")
            return
        conn.execute(
            "UPDATE audit_context SET user_id = NULL, terminal_id = NULL, "
            "software_version_tag = NULL WHERE id = 1"
        )


def read_connection(db_path):
    """Return a read-only connection. The caller closes it."""
    return database.get_readonly_connection(db_path)
