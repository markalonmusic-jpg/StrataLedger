"""Typed service-layer exceptions.

Services raise these; the UI catches them and shows a dialog (CLAUDE.md rules 5
and 12). SchemaUpgradeBlockedError stays in modules/database.py.
"""


class ServiceError(Exception):
    """Base class for every error a service function raises on purpose.

    log_message (decision R30): a fixed sentence the log file gets instead of the message, for a message that
    quotes what a person typed (a rejection reason). The person still sees the full message.
    """

    def __init__(self, *args, log_message=None):
        super().__init__(*args)
        self.log_message = log_message


def log_text(error):
    """The text the log file gets for an error: its log_message when it has one, else the message."""
    log_message = getattr(error, "log_message", None)
    return log_message if log_message is not None else str(error)


class ValidationError(ServiceError):
    """Input is missing, malformed or breaks a business rule."""


class NotFoundError(ServiceError):
    """A referenced record does not exist."""


class PostingError(ServiceError):
    """A ledger posting was refused (unbalanced, not postable, already posted...)."""


class AutoPostRefusedError(PostingError):
    """The assistant's entry did not pass the six auto-post checks (B2 item 2). Nothing was posted: the entry stays a
    draft and shows in the assistant review list for a person. The message is the first reason, in plain words."""


class KeyUnavailableError(PostingError):
    """The ledger chain key cannot be had on this computer, so nothing can be posted (decision K3).

    The message names at most a key id, never key material.
    """


class KeyStoreLockedError(KeyUnavailableError):
    """The installation key is locked on this computer (DPAPI failed and the Master has not restored it with the
    recovery code yet), so no new ledger key can be made: creating a company is refused (KS6)."""


class SaveFailedError(ServiceError):
    """An unexpected database error stopped a write; everything was rolled back (decision R35).

    The person sees MESSAGE only. The database's own text goes to the log file (tx.write_transaction logs it
    before raising this, with no cause attached).
    """

    MESSAGE = "Something went wrong saving this; nothing was saved. The details are in the log."

    def __init__(self):
        super().__init__(self.MESSAGE)


class PermissionDeniedError(ServiceError):
    """The acting user lacks the permission for this action."""


class DeferredDenialError(PermissionDeniedError):
    """A refusal raised inside a write transaction. A denial row written there would be rolled back with the
    caller's work, so tx.write_transaction calls `log_denial` after the rollback, in its own transaction."""

    def __init__(self, message, log_denial):
        super().__init__(message)
        self.log_denial = log_denial


class PeriodClosedError(ServiceError):
    """The fiscal period is closed to this kind of entry."""


class AuthenticationError(ServiceError):
    """Login or password verification failed. The message never says which part was wrong."""


class LoginThrottledError(ServiceError):
    """Too many failed attempts for this username; retry_after is the wait in whole seconds."""

    def __init__(self, retry_after):
        self.retry_after = int(retry_after)
        super().__init__(f"Too many failed attempts; try again in {self.retry_after} seconds")


class RecoveryPausedError(ServiceError):
    """Too many failed recovery attempts across the whole installation (PW8): "Forgot password" is paused for a while."""

    MESSAGE = "Password recovery is paused for a few minutes after many failed attempts."

    def __init__(self):
        super().__init__(self.MESSAGE)


class SessionEndedError(ServiceError):
    """The user's password was changed or reset after this session started (session_epoch): sign in again."""

    MESSAGE = "Your password was changed. Sign in again."

    def __init__(self):
        super().__init__(self.MESSAGE)


class PasswordChangeRequiredError(ServiceError):
    """The user's password was reset; only change_password is allowed until it is changed."""


class DuplicateContactError(ValidationError):
    """A contact with the same name, tax ID or email exists; the caller must confirm to create anyway.

    `matches` is the list find_duplicates returned (tax IDs already masked for the acting user).
    """

    def __init__(self, message, matches):
        super().__init__(message)
        self.matches = matches


class ConfirmationRequiredError(ValidationError):
    """A change would remove a user's role rows in a company; nothing was saved (MR8, owner 2026-11-17).

    `removed_roles` lists the role codes it would remove, sorted, so the screen can show "This removes: ..." and
    call again with confirm_removal=True.
    """

    def __init__(self, removed_roles):
        self.removed_roles = list(removed_roles)
        super().__init__(f"This removes: {', '.join(self.removed_roles)}. Confirm to continue.")


class AddonError(ServiceError):
    """An add-on could not do its part, so the caller's transaction was rolled back (HA2). The sentence names the
    add-on and the next step; the details go to the log only."""


class InstallationError(ServiceError):
    """Something the installation must provide is missing or damaged (for example time zone data)."""
