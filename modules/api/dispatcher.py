"""The dispatcher: one entry point for every call from the front end (plan 3A, 3F; spike notes section 4).

`call(action, params, request_id)` returns the contract's reply (docs/contracts/reports.md sections 1 and 9):
{"ok": true, "result": ..., "warnings": []} or {"ok": false, "error": {kind, message, field, problems, ref}}. It never
raises and never puts a traceback in the reply (spike 2a: pywebview sends any escaping exception's stack to JS); an
internal error's traceback goes to the log line that carries the reply's ref (modules/api/errors.py). On every call
it:

1. checks the name, the registry row (unknown, unbuilt) and the 1 MB payload limit;
2. for a writing action, needs a client request id and returns the first result for a repeat (a double click or a
   retried call never writes twice);
3. re-reads the signed-in person (`auth.active_user`), which checks session_epoch: a password change or reset
   elsewhere ends this session at its next call (owner 11/30 item 2);
4. builds the ServiceContext for a company action from the open company (a fresh `now` per call);
5. parses the input shape, runs the handler (writes take the database's writer lock; the services open one
   connection per call and write inside BEGIN IMMEDIATE), and checks the output shape.

At most MAX_CONCURRENT_CALLS calls run at once: transports hand calls to `submit`, a pool of that many workers, and
`call` itself holds a slot. A control action (task.cancel) has its own worker so it is never queued behind a full
pool. The dispatcher holds no business logic: handlers are thin adapters over services.
"""
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from modules.api.errors import (
    BAD_REQUEST, IN_PROGRESS, INTERNAL, NO_COMPANY_OPEN, NOT_BUILT, NOT_SIGNED_IN, PAYLOAD_TOO_LARGE, REQUEST_REUSED,
    UNKNOWN_ACTION, ApiError, from_service_error, refusal, success,
)
from modules.api.files import FileStore
from modules.services import auth, companies
from modules.services.errors import (
    PasswordChangeRequiredError, PermissionDeniedError, ServiceError, SessionEndedError,
)
from modules.api import shapes

MAX_CONCURRENT_CALLS = 8
MAX_PAYLOAD_BYTES = 1_048_576          # 1 MB per call, in and out (files go by file_id)
REQUEST_LOG_SIZE = 2048                # finished writing requests remembered for repeats
ACTION_NAME = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

_logger = logging.getLogger("strataledger.api")


def payload_size(value):
    """The UTF-8 size of a value as compact JSON; raises ApiError(bad_request) when it is not JSON."""
    try:
        return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise ApiError(BAD_REQUEST) from None


class SessionHolder:
    """The one signed-in person of this window (the desktop runs one person per window) and the open company.

    The page never holds a token: the session lives here, in Python, and the bridge carries only action calls."""

    def __init__(self, on_change=None):
        self._lock = threading.Lock()
        self._session = None
        self._company = None
        self._on_change = on_change      # files chosen by one person are never handed to the next

    def snapshot(self):
        with self._lock:
            return self._session, self._company

    def sign_in(self, session):
        with self._lock:
            self._session, self._company = session, None
        if self._on_change is not None:
            self._on_change()

    def open_company(self, context):
        with self._lock:
            self._company = context

    def sign_out(self, session=None):
        """Sign out; with `session`, only if that session is still the current one (a late call cannot end a newer
        sign-in)."""
        with self._lock:
            ended = session is None or self._session is session
            if ended:
                self._session, self._company = None, None
        if ended and self._on_change is not None:
            self._on_change()


class EventHub:
    """The one event hook to the page (progress of long calls). The transport sets the sink; a sink failure is
    logged, never raised into the call that reported progress."""

    def __init__(self):
        self._sink = None

    def set_sink(self, sink):
        self._sink = sink

    def emit(self, payload):
        sink = self._sink
        if sink is None:
            return
        try:
            sink(payload)
        except Exception as error:      # the page may be gone; the call goes on
            _logger.warning("an event could not be sent to the page", exc_info=error)


class ApiCall:
    """What a handler gets: the person, the context, the registry, progress and cancel, and files by id."""

    def __init__(self, dispatcher, action, request_id, session, user, context, cancel_event):
        self.dispatcher = dispatcher
        self.registry = dispatcher.registry
        self.action = action
        self.request_id = request_id
        self.session = session
        self.user = user                 # the app_user row active_user re-read (None before sign-in)
        self.context = context           # a ServiceContext for a company action, else None
        self.master_db_path = dispatcher.master_db_path
        self.holder = dispatcher.holder
        self.files = dispatcher.files
        self._cancel = cancel_event

    @property
    def cancelled(self):
        return self._cancel is not None and self._cancel.is_set()

    def progress(self, done, total, text=""):
        self.dispatcher.events.emit({"type": "progress", "task_id": self.request_id, "done": int(done),
                                     "total": int(total), "text": str(text)})


class _Pending:
    __slots__ = ("fingerprint", "user_id", "done", "result")

    def __init__(self, fingerprint, user_id):
        self.fingerprint, self.user_id = fingerprint, user_id
        self.done = threading.Event()
        self.result = None


class Dispatcher:
    def __init__(self, master_db_path, registry=None, *, max_concurrent=MAX_CONCURRENT_CALLS, dialogs=None):
        if registry is None:
            from modules.api.registry import default_registry
            registry = default_registry()
        self.master_db_path = os.fspath(master_db_path)
        self.registry = registry
        self.files = FileStore(dialogs)
        self.holder = SessionHolder(on_change=self.files.forget_all)
        self.events = EventHub()
        self.max_concurrent = max_concurrent
        self._slots = threading.BoundedSemaphore(max_concurrent)
        self._pool = ThreadPoolExecutor(max_workers=max_concurrent, thread_name_prefix="api-call")
        self._control = ThreadPoolExecutor(max_workers=1, thread_name_prefix="api-control")
        self._requests = OrderedDict()
        self._requests_lock = threading.Lock()
        # Fingerprints are keyed hashes under a per-process key: a repeat must match every field, the password of a
        # sign-in included, yet the log keeps nothing a typed password could be read back from.
        self._fingerprint_key = secrets.token_bytes(32)
        self._writers = {}
        self._writers_lock = threading.Lock()
        self._tasks = {}
        self._tasks_lock = threading.Lock()

    # --- transports ----------------------------------------------------------------------------------------------

    def submit(self, action, params=None, request_id=None):
        """Run the call on the bounded pool; returns a Future whose result is the envelope (never an exception)."""
        row = self.registry.get(action) if isinstance(action, str) else None
        executor = self._control if row is not None and row.control else self._pool
        return executor.submit(self.call, action, params, request_id)

    def shutdown(self):
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._control.shutdown(wait=False, cancel_futures=True)

    # --- the call ------------------------------------------------------------------------------------------------

    def call(self, action, params=None, request_id=None):
        try:
            envelope = self._call(action, params, request_id)
            size = payload_size(envelope)
            if size > MAX_PAYLOAD_BYTES:
                return refusal(PAYLOAD_TOO_LARGE, action=_name(action), detail=f"the reply is {size} bytes")
            return envelope
        except Exception as error:   # the last net: nothing escapes to the transport (spike 2a)
            return refusal(INTERNAL, action=_name(action), exc_info=error)

    def _call(self, action_name, params, request_id):
        try:
            action = self._row(action_name)
            if payload_size(params) > MAX_PAYLOAD_BYTES:
                raise ApiError(PAYLOAD_TOO_LARGE)
            if request_id is not None and (not isinstance(request_id, str) or not REQUEST_ID.match(request_id)):
                raise ApiError(BAD_REQUEST)
            if (action.writes or action.long) and request_id is None:
                raise ApiError(BAD_REQUEST)
        except ApiError as error:
            return refusal(error.code, action=_name(action_name), message=error.message, field=error.field)
        if not action.writes:
            return self._slotted(action, params, request_id)
        return self._once(action, params, request_id)

    def _row(self, name):
        if not isinstance(name, str) or not ACTION_NAME.match(name):
            raise ApiError(BAD_REQUEST)
        action = self.registry.get(name)
        if action is None:
            raise ApiError(UNKNOWN_ACTION)
        if not action.built:
            raise ApiError(NOT_BUILT)
        return action

    def _once(self, action, params, request_id):
        """A writing call runs once per request id. A repeat gets the first result; while the first call is still
        running it gets `in_progress` at once, so repeats never hold pool workers."""
        # A signed-in action's repeat must come from the same person; an action before sign-in (session.signin)
        # is repeated by the same window, whose person changed when the first call succeeded.
        session, _ = self.holder.snapshot()
        user_id = session.user_id if session is not None and action.scope != "none" else None
        fingerprint = hmac.new(self._fingerprint_key, json.dumps(
            [action.name, params], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
            hashlib.sha256).hexdigest()
        with self._requests_lock:
            pending = self._requests.get(request_id)
            first = pending is None
            if first:
                pending = self._requests[request_id] = _Pending(fingerprint, user_id)
                self._forget_old()
        if not first:
            if pending.fingerprint != fingerprint or pending.user_id != user_id:
                return refusal(REQUEST_REUSED, action=action.name)
            if not pending.done.is_set():
                return refusal(IN_PROGRESS, action=action.name)
            return pending.result
        try:
            pending.result = self._slotted(action, params, request_id)
        except Exception as error:      # the first caller and every repeat get the same reply and ref
            pending.result = refusal(INTERNAL, action=action.name, exc_info=error)
        except BaseException:
            pending.result = refusal(INTERNAL, action=action.name, detail="stopped")
            raise
        finally:
            pending.done.set()
        return pending.result

    def _forget_old(self):
        """Drop the oldest finished entries past the size; a call still running is kept and skipped."""
        excess = len(self._requests) - REQUEST_LOG_SIZE
        for request_id in [rid for rid, p in self._requests.items() if p.done.is_set()][:max(excess, 0)]:
            del self._requests[request_id]

    def _slotted(self, action, params, request_id):
        if action.control:
            return self._run(action, params, request_id)
        with self._slots:
            return self._run(action, params, request_id)

    def _run(self, action, params, request_id):
        session = None
        try:
            session, company = self.holder.snapshot()
            user = None
            if session is not None:
                user = self._check_session(action, session)
                if user is None:            # ended before sign-in: carry on signed out
                    session, company = None, None
            if action.scope != "none" and session is None:
                raise ApiError(NOT_SIGNED_IN)
            context = None
            if action.scope == "company":
                if company is None:
                    raise ApiError(NO_COMPANY_OPEN)
                context = companies.action_context(company)
            parsed = shapes.parse_input(action.input, params)
            cancel = self._start_task(request_id) if action.long else None
            if action.long and cancel is None:
                raise ApiError(IN_PROGRESS)
            try:
                call = ApiCall(self, action, request_id, session, user, context, cancel)
                if action.writes:
                    with self._writer_lock(context.company_db_path if context is not None else self.master_db_path):
                        data = action.handler(call, parsed)
                else:
                    data = action.handler(call, parsed)
            finally:
                if cancel is not None:
                    self._end_task(request_id)
            if not shapes.output_matches(action.output, data):
                return refusal(INTERNAL, action=action.name, detail="the result does not match its output shape")
            return success(data)
        except ApiError as error:
            return refusal(error.code, action=action.name, message=error.message, field=error.field)
        except SessionEndedError as error:
            self.holder.sign_out(session)
            return from_service_error(error, action.name)
        except ServiceError as error:
            return from_service_error(error, action.name)

    def _check_session(self, action, session):
        """Re-read the person (session_epoch on every call). Returns the user row; None when the session ended and
        the action needs no sign-in (it then runs signed out)."""
        try:
            return auth.active_user(session)
        except SessionEndedError:
            self.holder.sign_out(session)
            if action.scope == "none":
                return None
            raise
        except PasswordChangeRequiredError:
            if action.password_change_pending_ok:
                return {"user_id": session.user_id, "is_master": int(session.is_master), "must_change_password": 1}
            if action.scope == "none":           # signing in again (as anyone) is never blocked by a stale session
                self.holder.sign_out(session)
                return None
            raise
        except PermissionDeniedError:
            if action.scope == "none":           # a deactivated person's session ends; the window carries on
                self.holder.sign_out(session)
                return None
            raise

    # --- writer lock, tasks ----------------------------------------------------------------------------------------

    def _writer_lock(self, db_path):
        key = os.path.normcase(os.path.abspath(os.fspath(db_path)))
        with self._writers_lock:
            return self._writers.setdefault(key, threading.Lock())

    def _start_task(self, task_id):
        """The cancel event of a new long call; None when a call with this task id is already running."""
        with self._tasks_lock:
            if task_id in self._tasks:
                return None
            event = self._tasks[task_id] = threading.Event()
        return event

    def _end_task(self, task_id):
        with self._tasks_lock:
            self._tasks.pop(task_id, None)

    def cancel_task(self, task_id):
        """Ask a running long call to stop. True when it was running."""
        with self._tasks_lock:
            event = self._tasks.get(task_id)
        if event is None:
            return False
        event.set()
        return True


def _name(action):
    return action if isinstance(action, str) and ACTION_NAME.match(action) else "(bad name)"
