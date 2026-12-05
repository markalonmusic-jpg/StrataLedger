"""The desktop transport: pywebview's JS bridge, one method, behind a guard (spike notes 2a, 2b, section 4;
owner 12/05 01:45 item 1).

pywebview dispatches any dotted name a page posts (`chrome.webview.postMessage([name, params, id])`) by walking
attributes, so enumeration is not the boundary: the spike read a private token and module globals that way. So:

* no `js_api` object: the window exposes one plain function, `call`, through `window.expose`;
* the guard replaces pywebview's message hook (`EdgeChrome.on_script_notify`) and its dispatcher
  (`js_bridge_call`, in `webview.util` and `webview.platforms.edgechromium`). Only `call` and
  `pywebviewAsyncCallback` get through; every other name (pywebview's own `_pywebviewAlert`, `console`,
  `pywebviewStateUpdate`, file drops, and any dotted walk) is refused and logged;
* only the app's own pages (https://app.melara.invalid/) may call: a message from any other page is refused, and
  the host cancels navigation anywhere else;
* the hook runs on the UI thread, and a webview call made there deadlocks (spike 2b: "Not Responding"). So the hook
  only reads the message text and hands it to the intake worker; nothing on the hook logs, parses, dispatches or
  touches the webview;
* `call` goes to the dispatcher's bounded pool; the answer goes back with every value passed through json.dumps,
  never pasted into script text. The dispatcher never raises, so no Python traceback reaches JS.

The guard patches pywebview internals, so pywebview is pinned (requirements.txt) and a contract test checks the
version and that the guard is installed (tests/test_api_bridge_guard.py).
"""
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from modules.api.dispatcher import MAX_PAYLOAD_BYTES

PYWEBVIEW_VERSION = "6.2.1"
APP_HOST = "app.melara.invalid"         # .invalid never resolves (RFC 2606); served by the virtual-host mapping
APP_ORIGIN = f"https://{APP_HOST}/"     # the only pages that may call the API or be navigated to
ALLOWED_NAMES = ("call", "pywebviewAsyncCallback")
RAW_MESSAGE_LIMIT = 2 * MAX_PAYLOAD_BYTES + 4096     # beyond this a message is refused unread
VALUE_ID = re.compile(r"^[0-9A-Za-z_.-]{1,64}$")
SHOWN_NAME_LENGTH = 80

_logger = logging.getLogger("strataledger.host")
_state = {"bridge": None, "original_js_bridge_call": None}


def allowed_navigation(uri):
    """True only for the app's own pages. The host cancels every other navigation (a link to a website, a file)."""
    return isinstance(uri, str) and uri.startswith(APP_ORIGIN)


def _shown(name):
    text = name if isinstance(name, str) else type(name).__name__
    return text[:SHOWN_NAME_LENGTH]


class Bridge:
    """Routes guarded messages from one window to the dispatcher."""

    def __init__(self, dispatcher):
        self.dispatcher = dispatcher
        self.intake = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bridge-intake")
        self.refused = 0

    def exposed_call(self):
        """The one function the window exposes. pywebview builds `pywebview.api.call(action, params, request_id)`
        from its name and arguments; the guard routes the messages, so pywebview never runs it on its own thread."""
        dispatcher = self.dispatcher

        def call(action, params=None, request_id=None):
            return dispatcher.call(action, params, request_id)
        return call

    # --- on the UI thread: hand off and return ------------------------------------------------------------------

    def on_message(self, window, raw, source):
        self.intake.submit(self._route_raw, window, raw, source)

    def on_dispatch(self, window, func_name, param, value_id):
        self.intake.submit(self._route, window, func_name, param, value_id)

    # --- on the intake worker -----------------------------------------------------------------------------------

    def _route_raw(self, window, raw, source):
        try:
            if not allowed_navigation(source):     # a page from anywhere else never reaches the API
                self.refused += 1
                _logger.warning("the bridge refused a message from another page")
                return
            if not isinstance(raw, str) or len(raw) > RAW_MESSAGE_LIMIT:
                self._refuse("(oversized or unreadable message)")
                return
            message = json.loads(raw)
            if not (isinstance(message, list) and len(message) == 3 and isinstance(message[1], str)):
                self._refuse(message if isinstance(message, str) else "(not a bridge message)")
                return
            func_name, param_text, value_id = message
            self._route(window, func_name, json.loads(param_text), value_id)
        except Exception as error:   # a malformed message: refused, never raised into the webview
            _logger.warning("the bridge refused an unreadable message", exc_info=error)
            self.refused += 1

    def _route(self, window, func_name, param, value_id):
        try:
            if func_name == "call":
                self._call(window, param, value_id)
            elif func_name == "pywebviewAsyncCallback":
                _state["original_js_bridge_call"](window, func_name, param, value_id)
            else:
                self._refuse(func_name)
        except Exception as error:
            _logger.warning("the bridge could not route a message", exc_info=error)

    def _refuse(self, func_name):
        self.refused += 1
        _logger.warning("the bridge refused a message: name=%r", _shown(func_name))

    def _call(self, window, param, value_id):
        if not (isinstance(value_id, str) and VALUE_ID.match(value_id)):
            self._refuse("call (bad reply id)")
            return
        args = param if isinstance(param, list) else []
        action = args[0] if len(args) > 0 else None
        params = args[1] if len(args) > 1 else None
        request_id = args[2] if len(args) > 2 else None
        future = self.dispatcher.submit(action, params, request_id)
        future.add_done_callback(lambda done: self._reply(window, value_id, done))

    def _reply(self, window, value_id, future):
        try:
            envelope = future.result()
        except Exception as error:      # the pool was shut down under the call
            _logger.warning("a bridge call ended without a result", exc_info=error)
            envelope = {"ok": False, "error": {"code": "internal", "message": "The app is closing."}}
        script = "window.pywebview._returnValuesCallbacks[%s][%s](%s)" % (
            json.dumps("call"), json.dumps(value_id), json.dumps({"value": json.dumps(envelope)}))
        try:
            window.evaluate_js(script)
        except Exception as error:      # the window closed before the answer
            _logger.warning("a bridge answer could not be delivered", exc_info=error)


def install_guard(dispatcher):
    """Install the guard for this process and return the Bridge. Call before the window is created."""
    import webview.util as wv_util
    from webview.platforms import edgechromium

    bridge = Bridge(dispatcher)
    if _state["original_js_bridge_call"] is None:
        _state["original_js_bridge_call"] = wv_util.js_bridge_call
    _state["bridge"] = bridge

    def guarded_js_bridge_call(window, func_name, param, value_id):
        _state["bridge"].on_dispatch(window, func_name, param, value_id)

    def guarded_on_script_notify(self, _sender, args):
        try:
            raw = args.get_WebMessageAsJson()
            source = str(args.Source) if args.Source is not None else None   # the posting page's URL
        except Exception:               # nothing readable: dropped (no logging on the UI thread)
            return
        _state["bridge"].on_message(self.pywebview_window, raw, source)

    guarded_js_bridge_call.is_guard = True
    guarded_on_script_notify.is_guard = True
    wv_util.js_bridge_call = guarded_js_bridge_call
    edgechromium.js_bridge_call = guarded_js_bridge_call
    edgechromium.EdgeChrome.on_script_notify = guarded_on_script_notify
    return bridge


def guard_installed():
    """True when every pywebview route to Python goes through the guard."""
    import webview.util as wv_util
    from webview.platforms import edgechromium
    return all(getattr(f, "is_guard", False) for f in (
        wv_util.js_bridge_call, edgechromium.js_bridge_call, edgechromium.EdgeChrome.on_script_notify))


def pywebview_version():
    from importlib.metadata import version
    return version("pywebview")
