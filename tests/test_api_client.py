"""The page-side client, app/web/shared/api.js, in Chromium over the test-only HTTP adapter (plan 3E).

F2: every call settles: a call with no answer ends with the typed timeout error after 30 s; a long call whose
progress keeps arriving is not timed out and can still be cancelled. F4: a caller-supplied request id makes a
repeated writing call return the first result. The reply and error shape is the contract's (owner 12/05 12:25).
Timers run on Playwright's fake clock, so the 30 s waits take no real time.
"""
import threading
import time

import pytest
from playwright import sync_api      # pinned in requirements-dev.txt: missing fails here, never skips

from modules.api.actions import BUILT
from modules.api.dispatcher import Dispatcher
from modules.api.registry import Action, build
from tests.api_http_adapter import TestAdapter
from tests.authz_world import PASSWORD, world  # noqa: F401  (fixture)

TIMEOUT_MS = 30_000


class Gates:
    def __init__(self):
        self.release = threading.Event()
        self.started = threading.Event()


@pytest.fixture
def page(world):
    gates = Gates()

    def never(call, params):              # no answer until the test ends
        gates.started.set()
        gates.release.wait(60)
        return {}

    def slow(call, params):               # a long call: runs until released or cancelled
        gates.started.set()
        while not gates.release.wait(0.02):
            if call.cancelled:
                return {"stopped": True}
        return {"stopped": False}

    registry = build([], [*BUILT,
                          Action(name="test.never", service="t", permission="-", sub_phase="3.1", writes=False,
                                 scope="none", input={}, output={}, handler=never),
                          Action(name="test.slow", service="t", permission="-", sub_phase="3.1", writes=False,
                                 scope="none", long=True, input={}, output={"stopped": "bool"}, handler=slow)],
                     {"index.html": "3.1"})
    dispatcher = Dispatcher(world.master, registry)
    with TestAdapter(world.master, dispatcher=dispatcher) as adapter:
        with sync_api.sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                tab = browser.new_page()
                tab.clock.install()
                tab.goto(adapter.url + "/index.html")
                wait_for(tab, "document.body.dataset.ready === '1'")
                tab.gates = gates
                yield tab
            finally:
                gates.release.set()
                browser.close()


def wait_for(tab, expression, seconds=20):
    """Poll from Python (the page's own timers are on the fake clock)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if tab.evaluate(expression):
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {expression}")


SETTLE = """([name, params, options]) => {
  window.__out = undefined;
  window.__p = [];
  api.call(name, params, options).then(r => { window.__out = {ok: true, result: r}; },
                                       e => { window.__out = {ok: false, name: e.name, kind: e.kind,
                                              message: e.message, field: e.field, problems: e.problems,
                                              ref: e.ref, isError: e instanceof api.ApiError}; });
}"""


def run(tab, name, params=None, options=None):
    tab.evaluate(SETTLE, [name, params or {}, options or {}])


def test_a_call_with_no_answer_settles_with_the_typed_timeout_error(page):
    run(page, "test.never")
    assert page.gates.started.wait(10)
    page.clock.run_for(TIMEOUT_MS - 1000)
    assert page.evaluate("window.__out") is None                  # not yet
    page.clock.run_for(2000)
    wait_for(page, "window.__out !== undefined")
    out = page.evaluate("window.__out")
    assert out["ok"] is False and out["isError"] and out["name"] == "ApiError"
    assert out["kind"] == "unavailable" and out["message"].startswith("The app did not answer in time")
    assert out["field"] is None and out["problems"] == []


def test_a_late_answer_after_the_timeout_is_ignored(page):
    run(page, "test.never")
    assert page.gates.started.wait(10)
    page.clock.run_for(TIMEOUT_MS + 1000)
    wait_for(page, "window.__out !== undefined")
    page.gates.release.set()                                      # the answer arrives after all
    time.sleep(0.5)
    assert page.evaluate("window.__out.kind") == "unavailable"


START = """() => {
  window.__out = undefined;
  window.__p = [];
  window.__t = api.start("test.slow", {}, p => window.__p.push(p));
  window.__t.result.then(r => { window.__out = {ok: true, result: r}; },
                         e => { window.__out = {ok: false, kind: e.kind, message: e.message}; });
  return window.__t.taskId;
}"""


def progress(tab, done):
    tab.evaluate("(d) => window.__apiEvent({type: 'progress', task_id: window.__t.taskId, done: d, total: 9, "
                 "text: 'step'})", done)


def test_a_long_call_with_steady_progress_is_not_timed_out(page):
    page.evaluate(START)
    assert page.gates.started.wait(10)
    for step in range(5):                                         # 100 s in all, progress every 20 s
        progress(page, step)
        page.clock.run_for(20_000)
        assert page.evaluate("window.__out") is None, step
    assert page.evaluate("window.__p.length") == 5
    page.gates.release.set()
    wait_for(page, "window.__out !== undefined")
    assert page.evaluate("window.__out") == {"ok": True, "result": {"stopped": False}}


def test_a_long_call_whose_progress_stops_times_out(page):
    page.evaluate(START)
    assert page.gates.started.wait(10)
    progress(page, 1)
    page.clock.run_for(TIMEOUT_MS + 1000)
    wait_for(page, "window.__out !== undefined")
    assert page.evaluate("window.__out.kind") == "unavailable"


def test_a_long_call_can_still_be_cancelled(page):
    page.evaluate(START)
    assert page.gates.started.wait(10)
    progress(page, 1)
    page.evaluate("window.__c = undefined; window.__t.cancel().then(r => { window.__c = r; })")
    wait_for(page, "window.__c !== undefined")
    assert page.evaluate("window.__c") == {"cancelled": True}
    wait_for(page, "window.__out !== undefined")
    assert page.evaluate("window.__out") == {"ok": True, "result": {"stopped": True}}


def test_a_refusal_reaches_the_page_in_the_contract_shape(page):
    run(page, "session.capabilities", {"page": 5})
    wait_for(page, "window.__out !== undefined")
    out = page.evaluate("window.__out")
    assert out["ok"] is False and out["isError"] and out["kind"] == "validation" and out["field"] == "page"
    assert out["ref"].startswith("E-") and out["problems"] == []


# --- F4: a caller-supplied request id -------------------------------------------------------------------------------

def logins(world, user_id):
    return world.master_rows("SELECT * FROM auth_event WHERE event_type = 'Login' AND user_id = ?", (user_id,))


def test_a_repeat_with_the_same_request_id_returns_the_first_result(world, page):
    ann = world.user("ann")
    params = {"username": "ann", "password": PASSWORD}
    options = {"requestId": "form-submission-0001"}
    run(page, "session.signin", params, options)
    wait_for(page, "window.__out !== undefined")
    first = page.evaluate("window.__out")
    run(page, "session.signin", params, options)                  # a double click on the same form
    wait_for(page, "window.__out !== undefined")
    assert page.evaluate("window.__out") == first and first["ok"] is True
    assert len(logins(world, ann)) == 1


def test_a_new_request_id_runs_again(world, page):
    ann = world.user("ann")
    params = {"username": "ann", "password": PASSWORD}
    for request_id in ("form-submission-0001", "form-submission-0002"):
        run(page, "session.signin", params, {"requestId": request_id})
        wait_for(page, "window.__out !== undefined")
    assert len(logins(world, ann)) == 2


def test_the_same_request_id_for_other_input_is_refused(world, page):
    world.user("ann")
    run(page, "session.signin", {"username": "ann", "password": PASSWORD}, {"requestId": "form-submission-0001"})
    wait_for(page, "window.__out !== undefined")
    run(page, "session.signin", {"username": "ann", "password": "another one"}, {"requestId": "form-submission-0001"})
    wait_for(page, "window.__out !== undefined")
    assert page.evaluate("window.__out.kind") == "validation"
