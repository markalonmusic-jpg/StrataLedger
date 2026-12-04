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
    try:
        conn = database.get_connection(db_path)
        conn.isolation_level = None  # explicit transaction control
        conn.execute("BEGIN IMMEDIATE")
        try:
            if getattr(context, "origin", None) == "Agent":
                database.refuse_ddl(conn)      # no schema change under the assistant's stamp, whatever a service runs
            stamp.begin(conn)
            yield conn
            stamp.end(conn)
            conn.execute("COMMIT")
        except BaseException as error:
            if conn.in_transaction:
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


class AuditStamp:
    """Sets audit_context for one transaction so the audit triggers name who is writing (H4: only here). Used by
    write_transaction and by the add-on migration runner (HA9)."""

    def __init__(self, context, company=False):
        self.context = context
        self.company = company   # True for the company file, whose audit_context also holds origin and agent_run_id

    def begin(self, conn):
        """In the company file the whole stamp is one statement, the first change on write_transaction's new
        connection: after an assistant's transaction that is the only way the stamp moves off its run
        (audit_context_agent_stamp_locked, G4, owner 2026-12-02 17:58)."""
        if self.company:
            conn.execute(
                "UPDATE audit_context SET user_id = ?, terminal_id = ?, software_version_tag = ?, set_at = ?, "
                "origin = ?, agent_run_id = ? WHERE id = 1",
                (self.context.user_id, socket.gethostname(), config.APP_VERSION, self.context.now,
                 self.context.origin, self.context.agent_run_id),
            )
            return
        conn.execute(
            "UPDATE audit_context SET user_id = ?, terminal_id = ?, "
            "software_version_tag = ?, set_at = ? WHERE id = 1",
            (self.context.user_id, socket.gethostname(), config.APP_VERSION, self.context.now),
        )

    def end(self, conn):
        """Cleared before COMMIT, so a user never leaks into a later write. In the company file the origin, user,
        terminal and version are cleared in one statement, the last before COMMIT (a static test): while the origin
        is 'Agent' that is the only change the schema allows. agent_run_id stays, so anything written after the clear
        is still the assistant's (agent_writer, G4, owner 2026-12-02 17:58); the next transaction's stamp replaces
        it."""
        if self.company:
            conn.execute("UPDATE audit_context SET user_id = NULL, terminal_id = NULL, software_version_tag = NULL, "
                         "origin = NULL WHERE id = 1")
            return
        conn.execute(
            "UPDATE audit_context SET user_id = NULL, terminal_id = NULL, "
            "software_version_tag = NULL WHERE id = 1"
        )


def read_connection(db_path):
    """Return a read-only connection. The caller closes it."""
    return database.get_readonly_connection(db_path)


# The assistant's own connection (owner 2026-12-02 14:16 and 14:40, owner_decisions v177). It is read-only, so it
# carries no Agent stamp: nothing written through it could read one. The assistant's writes go through services under
# as_agent, on write_transaction's normal connections, where AuditStamp stamps origin 'Agent' and every Agent guard in
# the baseline applies.
ASSISTANT_DENIED_TABLES = (
    "audit_context", "agent_writer", "audit_log", "access_event",   # the writer stamp, its view and the audit logs
    "ledger_chain_key",
)
ASSISTANT_DENIED_TABLE_PREFIXES = ("payroll",)       # payroll tables (none in the baseline yet; covered when added)
ASSISTANT_DENIED_COLUMNS = (
    # tax IDs: the assistant sees at most the last 4, through a later report service
    ("contact", "tax_id"), ("company_settings", "tax_id"),
    # bank details never reach the assistant
    ("bank_account", "account_number"), ("bank_account", "routing_number"), ("bank_account", "account_last4"),
    ("contact", "bank_payee_id"),
    # payroll costs reach it only through report services
    ("time_entry", "wage_cents"), ("time_entry", "burden_cents"),
)


def open_assistant_connection(db_path):
    """The assistant's only connection: read-only (mode=ro, query_only), locked by database's authorizer, and blind
    to the tables and columns above. The caller closes it."""
    return database.get_assistant_connection(db_path, denied_tables=ASSISTANT_DENIED_TABLES,
                                             denied_columns=ASSISTANT_DENIED_COLUMNS,
                                             denied_prefixes=ASSISTANT_DENIED_TABLE_PREFIXES)
