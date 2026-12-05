"""The desktop bridge guard (spike notes 2a, 2b; owner 12/05 01:45 item 1).

Raw messages go through pywebview's real message hook, `EdgeChrome.on_script_notify`, as WebView2 delivers them
(`args.get_WebMessageAsJson()` gives the posted `[name, params_json, id]`), with a stand-in window. Every bypass name
from the spike's table in 2a, and pywebview's own internal names, must be refused and logged; `call` and
`pywebviewAsyncCallback` must still work; nothing may touch the webview on the hook's thread (the spike's deadlock).
"""
import json
import logging
import re
import threading
import uuid
from pathlib import Path

import pytest

from modules.api.dispatcher import Dispatcher
from modules.api.registry import Action, build
from tests.api_envelope import error_of, refused_as, result_of
from tests.authz_world import world  # noqa: F401  (fixture)

import webview.util as wv_util     # pinned in requirements.txt: a missing pywebview fails here, never skips
from webview.platforms import edgechromium

from app.host import bridge as bridge_module

ROOT = Path(__file__).resolve().parent.parent
SECRET = "s3cret-token-from-the-spike"

# The spike's table in 2a, then pywebview's own names, which the product never uses.
SPIKE_BYPASS_NAMES = (
    "_session.token",
    'call.__globals__.get("SECRET_TOKEN")',
    'call.__func__.__globals__.get("SECRET_TOKEN")',
    "__class__.__base__.__subclasses__",
    '__getattribute__("__doc__")',
    "pywebviewStateUpdate",
)
PYWEBVIEW_INTERNAL_NAMES = ("_pywebviewAlert", "console", "pywebviewMoveWindow", "pywebviewEventHandler",
                            "pywebviewStateDelete", "call.__globals__", "call.__call__", "exposed_call", "dispatcher")


APP_PAGE = "https://app.melara.invalid/index.html"


class FakeArgs:
    """What WebView2 hands the hook: the posted JSON and the URL of the page that posted it."""

    def __init__(self, raw, source=APP_PAGE):
        self.raw = raw
        self.Source = source

    def get_WebMessageAsJson(self):
        return self.raw


class FakeWindow:
    """Stands in for pywebview's Window. Like the real one, evaluate_js waits for the UI thread, so a call made on
    the hook's (UI) thread would deadlock: here it fails the test instead."""

    def __init__(self, ui_thread):
        self.ui_thread = ui_thread
        self.scripts = []
        self.answered = threading.Event()
        self._callbacks = {}
        self.state = type("State", (), {})()

    def evaluate_js(self, script):
        assert threading.get_ident() != self.ui_thread, "a webview call on the UI thread deadlocks (spike 2b)"
        self.scripts.append(script)
        self.answered.set()

    run_js = evaluate_js

    def move(self, *_args):
        raise AssertionError("pywebviewMoveWindow reached the window")


class FakeChrome:
    def __init__(self, window):
        self.pywebview_window = window


@pytest.fixture
def guarded(world, monkeypatch):
    """The guard installed on a dispatcher, with pywebview's originals restored after the test."""
    monkeypatch.setattr(wv_util, "js_bridge_call", wv_util.js_bridge_call)
    monkeypatch.setattr(edgechromium, "js_bridge_call", edgechromium.js_bridge_call)
    monkeypatch.setattr(edgechromium.EdgeChrome, "on_script_notify", edgechromium.EdgeChrome.on_script_notify)
    monkeypatch.setattr(edgechromium.EdgeChrome, "on_new_window_request",
                        edgechromium.EdgeChrome.on_new_window_request)
    monkeypatch.setattr(bridge_module, "SECRET_TOKEN", SECRET, raising=False)

    def boom(call, params):
        raise RuntimeError("Traceback-worthy failure in C:\\private\\file.db")
    from modules.api.actions import BUILT
    registry = build([], [*BUILT, Action(name="test.boom", service="t", permission="-", sub_phase="3.1",
                                         writes=False, scope="none", input={}, output={}, handler=boom)],
                     {"index.html": "3.1"})
    dispatcher = Dispatcher(world.master, registry)
    bridge = bridge_module.install_guard(dispatcher)
    # Fail at once without the guard: pywebview's own hook would show a modal box for _pywebviewAlert and hang
    assert bridge_module.guard_installed(), "the bridge guard is not installed"
    window = FakeWindow(threading.get_ident())
    yield bridge, window, FakeChrome(window)
    dispatcher.shutdown()


def post(chrome, name, params, value_id="17", source=APP_PAGE):
    """What `chrome.webview.postMessage([name, JSON.stringify(params), id])` delivers to the hook."""
    edgechromium.EdgeChrome.on_script_notify(chrome, None, FakeArgs(json.dumps([name, json.dumps(params),
                                                                                value_id]), source))


def drain(bridge):
    bridge.intake.submit(lambda: None).result(10)


def answer(window, timeout=10):
    assert window.answered.wait(timeout), "the window got no answer"
    script = window.scripts[-1]
    match = re.fullmatch(r'window\.pywebview\._returnValuesCallbacks\["call"\]\["17"\]\((.*)\)', script, re.S)
    assert match, script
    return json.loads(json.loads(match.group(1))["value"])


def test_pywebview_is_the_pinned_version():
    assert bridge_module.pywebview_version() == bridge_module.PYWEBVIEW_VERSION == "6.2.1"
    pins = [line.split("#")[0].strip() for line in (ROOT / "requirements.txt").read_text().splitlines()]
    assert "pywebview==6.2.1" in pins


def test_the_guard_is_installed(guarded):
    assert bridge_module.guard_installed()


def test_without_the_guard_nothing_says_installed(monkeypatch):
    monkeypatch.setattr(wv_util, "js_bridge_call", lambda *a: None)
    assert not bridge_module.guard_installed()


@pytest.mark.parametrize("name", SPIKE_BYPASS_NAMES + PYWEBVIEW_INTERNAL_NAMES)
def test_every_bypass_name_is_refused_and_logged(guarded, caplog, name):
    bridge, window, chrome = guarded
    caplog.set_level(logging.WARNING)
    before = bridge.refused
    post(chrome, name, ["x"] if name != "pywebviewStateUpdate" else {"key": "k", "value": "v"})
    drain(bridge)
    assert bridge.refused == before + 1
    assert window.scripts == []                                   # nothing ran, nothing came back
    assert not hasattr(window.state, "k")
    assert f"the bridge refused a message: name={name[:80]!r}" in caplog.text


@pytest.mark.parametrize("name", SPIKE_BYPASS_NAMES)
def test_the_dispatcher_route_refuses_too(guarded, caplog, name):
    bridge, window, _ = guarded
    caplog.set_level(logging.WARNING)
    edgechromium.js_bridge_call(window, name, ["x"], "17")
    wv_util.js_bridge_call(window, name, ["x"], "17")
    drain(bridge)
    assert bridge.refused == 2 and window.scripts == []


def test_a_file_drop_and_garbage_are_refused(guarded):
    bridge, window, chrome = guarded
    for raw in ('"FilesDropped"', "not json", json.dumps(["call", "{bad json", "17"]), json.dumps([1, 2]),
                "x" * (bridge_module.RAW_MESSAGE_LIMIT + 1)):
        edgechromium.EdgeChrome.on_script_notify(chrome, None, FakeArgs(raw))
    drain(bridge)
    assert bridge.refused == 5 and window.scripts == []


def test_a_refused_name_leaves_the_window_answering(guarded):
    bridge, window, chrome = guarded
    for name in SPIKE_BYPASS_NAMES:
        post(chrome, name, [])
    post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None])
    envelope = answer(window)
    assert result_of(envelope)["page"] == "index.html"
    assert SECRET not in "".join(window.scripts)


def test_the_hook_returns_before_any_work(guarded):
    bridge, window, chrome = guarded
    gate = threading.Event()
    bridge.intake.submit(gate.wait, 10)                           # the intake worker is busy
    post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None])   # returns at once regardless
    assert window.scripts == []
    gate.set()
    assert answer(window)["ok"] is True


def test_no_traceback_reaches_js(guarded):
    bridge, window, chrome = guarded
    post(chrome, "call", ["test.boom", {}, None])
    envelope = answer(window)
    text = window.scripts[-1]
    assert refused_as(envelope, "internal") and envelope["error"]["field"] is None
    assert "Traceback" not in text and "stack" not in text and "private" not in text and "isError" not in text


def test_a_2_mb_call_gets_the_typed_error(guarded):
    bridge, window, chrome = guarded
    post(chrome, "call", ["session.capabilities", {"page": "x" * (2 * 1024 * 1024)}, None])
    assert refused_as(answer(window), "payload_too_large")


def test_a_bad_reply_id_is_refused_not_pasted_into_script(guarded):
    bridge, window, chrome = guarded
    post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None], value_id='"]);alert(1);//')
    drain(bridge)
    assert bridge.refused == 1 and window.scripts == []


def test_the_answer_is_json_encoded_not_pasted(guarded):
    bridge, window, chrome = guarded
    post(chrome, "call", ["session.capabilities", {"page": "</script>\"');alert(1);//"}, None])
    envelope = answer(window)
    assert error_of(envelope)["kind"] == "not_found"
    assert "');alert(1)" not in window.scripts[-1].replace("\\'", "")


def test_the_async_callback_still_works(guarded):
    bridge, window, chrome = guarded
    got = []
    window._callbacks["9"] = got.append
    # pywebview's page script sends the resolved value as JSON text inside the params JSON
    post(chrome, "pywebviewAsyncCallback", json.dumps({"answer": 42}), value_id="9")
    drain(bridge)
    assert got == [{"answer": 42}] and bridge.refused == 0


def test_the_exposed_function_is_plain_and_named_call(guarded):
    bridge, _, _ = guarded
    exposed = bridge.exposed_call()
    assert exposed.__name__ == "call"
    assert exposed("session.capabilities", {"page": "index.html"})["ok"] is True


def test_the_host_never_passes_a_js_api_object():
    source = (ROOT / "app" / "host" / "window.py").read_text(encoding="utf-8")
    assert "js_api" not in source and "window.expose(bridge.exposed_call())" in source
    assert "install_guard(dispatcher)" in source.split("create_window")[0]   # the guard is installed first


def test_message_ids_cannot_collide_across_calls(guarded):
    bridge, window, chrome = guarded
    ids = {uuid.uuid4().hex[:8] for _ in range(5)}
    for value_id in ids:
        post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None], value_id=value_id)
    deadline = threading.Event()
    for _ in range(200):
        if len(window.scripts) == len(ids):
            break
        deadline.wait(0.05)
    assert {re.search(r'\["call"\]\["(\w+)"\]', s).group(1) for s in window.scripts} == ids


@pytest.mark.parametrize("source", ["https://example.com/", "https://app.melara.invalid.evil.com/x.html",
                                    "http://app.melara.invalid/index.html", "about:blank", "", None,
                                    "file:///C:/x/index.html"])
def test_a_call_from_any_other_page_is_refused(guarded, caplog, source):
    bridge, window, chrome = guarded
    caplog.set_level(logging.WARNING)
    post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None], source=source)
    drain(bridge)
    assert bridge.refused == 1 and window.scripts == []
    assert "the bridge refused a message from another page" in caplog.text


def test_navigation_away_from_the_app_is_cancelled():
    assert bridge_module.allowed_navigation("https://app.melara.invalid/pages/x.html")
    for uri in ("https://example.com/", "http://app.melara.invalid/", "https://app.melara.invalid.evil.com/",
                "file:///C:/Windows/win.ini", "javascript:alert(1)"):
        assert not bridge_module.allowed_navigation(uri), uri


# --- F2: an oversized message still gets an answer -----------------------------------------------------------------

def test_a_3_mb_message_gets_payload_too_large(guarded):
    bridge, window, chrome = guarded
    post(chrome, "call", ["session.capabilities", {"page": "x" * (3 * 1024 * 1024)}, None])
    envelope = answer(window)
    assert refused_as(envelope, "payload_too_large")
    assert len(window.scripts[-1]) < 2048                         # the answer, not the message, goes back


def test_an_oversized_message_with_no_readable_id_is_logged_and_dropped(guarded, caplog):
    bridge, window, chrome = guarded
    caplog.set_level(logging.WARNING)
    big = "y" * (bridge_module.RAW_MESSAGE_LIMIT + 10)
    for raw in (json.dumps(["call", big, '"]);alert(1);//']), big, json.dumps(["console", big, "17"])):
        edgechromium.EdgeChrome.on_script_notify(chrome, None, FakeArgs(raw))
    drain(bridge)
    assert window.scripts == [] and bridge.refused == 3
    assert "dropped an oversized message" in caplog.text and "yyyy" not in caplog.text


def test_the_window_answers_after_an_oversized_message(guarded):
    bridge, window, chrome = guarded
    post(chrome, "call", ["session.capabilities", {"page": "x" * (3 * 1024 * 1024)}, None], value_id="16")
    post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None])
    for _ in range(200):
        if len(window.scripts) == 2:
            break
        threading.Event().wait(0.05)
    assert result_of(answer(window))["page"] == "index.html"


# --- F6: a refused string body logs only its type and length ---------------------------------------------------------

def test_a_refused_string_message_logs_only_its_type_and_length(guarded, caplog):
    bridge, window, chrome = guarded
    caplog.set_level(logging.DEBUG)
    edgechromium.EdgeChrome.on_script_notify(chrome, None, FakeArgs(json.dumps("password=hunter2 secret text")))
    drain(bridge)
    assert bridge.refused == 1
    assert "hunter2" not in caplog.text and "password" not in caplog.text and "secret text" not in caplog.text
    assert "a str message, 28 characters" in caplog.text


# --- F1: window.open, target=_blank and other protocols never reach the OS ----------------------------------------

class FakeNewWindowArgs:
    """What WebView2 hands NewWindowRequested: window.open(url) or a target=_blank link."""

    def __init__(self, uri):
        self.uri = uri
        self.handled = None

    def get_Uri(self):
        return self.uri

    def set_Handled(self, value):
        self.handled = value


class FakeNavigationArgs:
    """What WebView2 hands NavigationStarting / FrameNavigationStarting: a link in the page, any protocol."""

    def __init__(self, uri):
        self.Uri = uri
        self.Cancel = False


@pytest.fixture
def no_os(monkeypatch):
    """Patch every way pywebview hands a URL to the operating system; record any use."""
    import os
    import webbrowser
    used = []
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: used.append(("webbrowser.open", a)))
    monkeypatch.setattr(webbrowser, "open_new", lambda *a, **k: used.append(("webbrowser.open_new", a)))
    monkeypatch.setattr(webbrowser, "open_new_tab", lambda *a, **k: used.append(("webbrowser.open_new_tab", a)))
    monkeypatch.setattr(os, "startfile", lambda *a, **k: used.append(("os.startfile", a)), raising=False)
    return used


class FakeChromeWithLoad(FakeChrome):
    def __init__(self, window):
        super().__init__(window)
        self.loaded = []

    def load_url(self, url):
        self.loaded.append(url)


@pytest.mark.parametrize("uri", ["https://example.com", "ms-settings:about", "https://example.com/blank-target",
                                 "mailto:a@example.com", "file:///C:/Windows/win.ini", "calculator:",
                                 "https://app.melara.invalid.evil.com/x.html"])
@pytest.mark.parametrize("setting", [True, False])
def test_a_new_window_request_is_refused_logged_and_never_reaches_the_os(guarded, no_os, caplog, monkeypatch, uri,
                                                                         setting):
    import webview
    monkeypatch.setitem(webview.settings, "OPEN_EXTERNAL_LINKS_IN_BROWSER", setting)  # refused either way
    bridge, window, _ = guarded
    chrome = FakeChromeWithLoad(window)
    caplog.set_level(logging.WARNING)
    args = FakeNewWindowArgs(uri)
    edgechromium.EdgeChrome.on_new_window_request(chrome, None, args)
    drain(bridge)
    assert args.handled is True and chrome.loaded == [] and no_os == []
    assert "the host refused a new window" in caplog.text
    post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None])
    assert result_of(answer(window))["page"] == "index.html"         # the window still answers


def test_a_new_window_for_an_app_page_opens_in_the_same_view(guarded, no_os):
    bridge, window, _ = guarded
    chrome = FakeChromeWithLoad(window)
    args = FakeNewWindowArgs("https://app.melara.invalid/index.html")
    edgechromium.EdgeChrome.on_new_window_request(chrome, None, args)
    assert args.handled is True and chrome.loaded == ["https://app.melara.invalid/index.html"] and no_os == []


@pytest.mark.parametrize("uri", ["ms-settings:about", "https://example.com/", "mailto:a@example.com",
                                 "javascript:alert(1)", "file:///C:/Windows/win.ini"])
def test_a_link_with_another_protocol_is_cancelled_and_logged(guarded, no_os, caplog, uri):
    bridge, window, chrome = guarded
    caplog.set_level(logging.WARNING)
    args = FakeNavigationArgs(uri)
    bridge_module.on_navigation_starting(None, args)
    drain(bridge)
    assert args.Cancel is True and no_os == []
    assert "the host refused a navigation" in caplog.text
    assert uri not in caplog.text                                  # scheme and host only, never the whole address
    post(chrome, "call", ["session.capabilities", {"page": "index.html"}, None])
    assert result_of(answer(window))["page"] == "index.html"


def test_a_link_inside_the_app_is_not_cancelled(guarded):
    args = FakeNavigationArgs("https://app.melara.invalid/index.html")
    bridge_module.on_navigation_starting(None, args)
    assert args.Cancel is False


def test_the_host_turns_external_links_off_and_installs_the_guard_first(guarded, monkeypatch, world):
    import webview
    from app.host import window as host
    monkeypatch.setitem(webview.settings, "OPEN_EXTERNAL_LINKS_IN_BROWSER", True)
    monkeypatch.setitem(webview.settings, "ALLOW_FILE_URLS", True)

    class Events:
        def __init__(self):
            self.closed = self

        def __iadd__(self, handler):
            return self

    class Created:
        events = Events()

        def expose(self, func):
            self.exposed = func

        def run_js(self, script):
            pass

    monkeypatch.setattr(webview, "create_window", lambda *a, **k: Created())
    win, dispatcher = host.create(world.master)
    try:
        assert webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] is False
        assert webview.settings["ALLOW_FILE_URLS"] is False
        assert bridge_module.guard_installed() and win.exposed.__name__ == "call"
    finally:
        dispatcher.shutdown()


def test_pythonnet_and_clr_loader_are_pinned_to_the_installed_versions():
    from importlib.metadata import version
    pins = [line.split("#")[0].strip() for line in (ROOT / "requirements.txt").read_text().splitlines()]
    assert f"pythonnet=={version('pythonnet')}" in pins and f"clr_loader=={version('clr_loader')}" in pins
