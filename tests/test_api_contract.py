"""Contract tests for the built actions (plan 3E): shapes, permission refusals, session and session_epoch checks,
and repeat-request behaviour. Each test name starts test_contract_<area>_<action> (static rule 4).
"""
import json
import logging
import threading
import time
import uuid

import pytest

from modules.api import shapes
from modules.api.dispatcher import Dispatcher
from modules.api.registry import default_registry
from tests.authz_world import PASSWORD, world  # noqa: F401  (fixture)

REGISTRY = default_registry()


def rid():
    return uuid.uuid4().hex


@pytest.fixture
def api(world):
    dispatcher = Dispatcher(world.master, REGISTRY)
    yield dispatcher
    dispatcher.shutdown()


def ok(envelope, action):
    assert envelope["ok"] is True, envelope
    assert shapes.output_matches(REGISTRY.get(action).output, envelope["data"]), envelope
    return envelope["data"]


def refused(envelope, code):
    assert envelope["ok"] is False and set(envelope) == {"ok", "error"}, envelope
    assert set(envelope["error"]) == {"code", "message"} and envelope["error"]["code"] == code, envelope
    assert envelope["error"]["message"]
    return envelope["error"]["message"]


def sign_in(api, username, password=PASSWORD):
    return api.call("session.signin", {"username": username, "password": password}, rid())


def bump_epoch(world, user_id):
    from tests.authz_world import _Conn
    with _Conn(world.master) as c:
        c.execute("UPDATE app_user SET session_epoch = session_epoch + 1 WHERE user_id = ?", (user_id,))


def logins(world, user_id):
    return world.master_rows("SELECT * FROM auth_event WHERE event_type = 'Login' AND user_id = ?", (user_id,))


# --- session.signin -------------------------------------------------------------------------------------------------

def test_contract_session_signin_shapes(world, api):
    ann = world.user("ann")
    data = ok(sign_in(api, "ann"), "session.signin")
    assert data == {"user_id": ann, "username": "ann", "first_name": "F", "is_master": False,
                    "must_change_password": False, "backup_codes_prompt": False}
    session, company = api.holder.snapshot()
    assert session.user_id == ann and company is None


def test_contract_session_signin_wrong_password_is_refused_and_signs_nobody_in(world, api):
    world.user("ann")
    assert refused(sign_in(api, "ann", "wrong password!!"), "authentication_failed") == \
        "Invalid username or password"
    assert api.holder.snapshot() == (None, None)


def test_contract_session_signin_inactive_user_gets_the_same_refusal(world, api):
    world.user("ann", active=False)
    assert refused(sign_in(api, "ann"), "authentication_failed") == "Invalid username or password"


@pytest.mark.parametrize("params", [{"username": "ann"}, {"username": "ann", "password": PASSWORD, "x": 1},
                                    {"username": 5, "password": PASSWORD}, {"username": " ", "password": PASSWORD},
                                    ["ann", PASSWORD], "ann"])
def test_contract_session_signin_bad_input_is_bad_request(world, api, params):
    world.user("ann")
    refused(api.call("session.signin", params, rid()), "bad_request")
    assert logins(world, 1) == []


def test_contract_session_signin_needs_a_request_id(world, api):
    world.user("ann")
    refused(api.call("session.signin", {"username": "ann", "password": PASSWORD}), "bad_request")
    refused(api.call("session.signin", {"username": "ann", "password": PASSWORD}, "short"), "bad_request")


def test_contract_session_signin_repeat_returns_the_first_result_and_signs_in_once(world, api):
    ann = world.user("ann")
    request = rid()
    first = api.call("session.signin", {"username": "ann", "password": PASSWORD}, request)
    again = api.call("session.signin", {"username": "ann", "password": PASSWORD}, request)
    assert first == again and first["ok"] is True
    assert len(logins(world, ann)) == 1


def test_contract_session_signin_repeat_with_other_input_is_refused(world, api):
    world.user("ann")
    world.user("bob")
    request = rid()
    ok(api.call("session.signin", {"username": "ann", "password": PASSWORD}, request), "session.signin")
    refused(api.call("session.signin", {"username": "bob", "password": PASSWORD}, request), "request_reused")
    assert api.holder.snapshot()[0].username == "ann"


def test_contract_session_signin_password_is_never_kept_or_logged(world, api, caplog):
    world.user("ann")
    caplog.set_level(logging.DEBUG)
    sign_in(api, "ann", "a secret typed password")
    sign_in(api, "ann")
    kept = json.dumps([[p.fingerprint, p.result] for p in api._requests.values()])
    assert "secret typed" not in kept and PASSWORD not in kept
    assert "secret typed" not in caplog.text and PASSWORD not in caplog.text


def test_contract_session_signin_repeats_while_running_never_sign_in_twice(world, api):
    ann = world.user("ann")
    request = rid()
    params = {"username": "ann", "password": PASSWORD}
    futures = [api.submit("session.signin", params, request) for _ in range(6)]
    results = [f.result(30) for f in futures]
    firsts = [r for r in results if r["ok"]]
    # a repeat that arrives while the first is still running is told so at once (it never holds a worker)
    assert all(r == firsts[0] for r in firsts) and len(firsts) >= 1
    assert all(r["error"]["code"] == "in_progress" for r in results if not r["ok"])
    assert len(logins(world, ann)) == 1
    assert api.call("session.signin", params, request) == firsts[0]


def test_contract_session_signin_repeat_with_another_password_is_refused(world, api):
    world.user("ann")
    request = rid()
    ok(api.call("session.signin", {"username": "ann", "password": PASSWORD}, request), "session.signin")
    refused(api.call("session.signin", {"username": "ann", "password": "a guessed password"}, request),
            "request_reused")


@pytest.mark.parametrize("change", ["reset", "deactivated"])
def test_contract_session_signin_works_after_the_old_session_was_reset_or_deactivated(world, api, change):
    ann = world.user("ann")
    world.user("bob")
    sign_in(api, "ann")
    if change == "reset":
        from tests.authz_world import _Conn
        with _Conn(world.master) as c:
            c.execute("UPDATE app_user SET must_change_password = 1 WHERE user_id = ?", (ann,))
    else:
        world.set_user_active(ann, False)
    assert ok(sign_in(api, "bob"), "session.signin")["username"] == "bob"
    assert api.holder.snapshot()[0].username == "bob"


def test_contract_session_signin_ends_the_previous_persons_company(world, api):
    world.user("ann")
    world.user("bob")
    sign_in(api, "ann")
    api.holder.open_company(world.ctx(1, "PARENT"))
    sign_in(api, "bob")
    session, company = api.holder.snapshot()
    assert session.username == "bob" and company is None


# --- session.capabilities -------------------------------------------------------------------------------------------

def capabilities(api, page="index.html"):
    return api.call("session.capabilities", {"page": page})


def test_contract_session_capabilities_signed_out(world, api):
    data = ok(capabilities(api), "session.capabilities")
    assert data == {"page": "index.html", "signed_in": False,
                    "allowed_actions": ["session.capabilities", "session.signin", "task.cancel"], "live_areas": []}


def test_contract_session_capabilities_signed_in_adds_company_list(world, api):
    world.user("ann")
    sign_in(api, "ann")
    data = ok(capabilities(api), "session.capabilities")
    assert data["signed_in"] is True
    assert data["allowed_actions"] == ["company.list", "session.capabilities", "session.signin", "task.cancel"]


def test_contract_session_capabilities_lists_only_built_actions(world, api):
    world.user("ann", master=True)
    sign_in(api, "ann")
    data = ok(capabilities(api, "login.html"), "session.capabilities")
    assert data["allowed_actions"] == ["session.signin"]          # session.recover_master is not built yet
    data = ok(capabilities(api, "bills.html"), "session.capabilities")
    assert data["allowed_actions"] == []                          # 3.5: nothing built


def test_contract_session_capabilities_unknown_page_is_not_found(world, api):
    refused(capabilities(api, "no-such-page.html"), "not_found")
    refused(api.call("session.capabilities", {}), "bad_request")


def test_contract_session_capabilities_while_a_reset_password_must_be_changed(world, api):
    world.user("ann")
    from tests.authz_world import _Conn
    with _Conn(world.master) as c:
        c.execute("UPDATE app_user SET must_change_password = 1 WHERE username = 'ann'")
    sign_in(api, "ann")
    data = ok(capabilities(api), "session.capabilities")
    assert data["signed_in"] is True and "company.list" not in data["allowed_actions"]
    refused(api.call("company.list", {}), "password_change_required")


def test_contract_session_capabilities_checks_the_epoch_and_signs_out(world, api):
    ann = world.user("ann")
    sign_in(api, "ann")
    bump_epoch(world, ann)                       # the password was changed in another window
    data = ok(capabilities(api), "session.capabilities")
    assert data["signed_in"] is False and "company.list" not in data["allowed_actions"]
    assert api.holder.snapshot() == (None, None)


def test_contract_session_capabilities_repeat_reads_again(world, api):
    world.user("ann")
    request = rid()
    first = api.call("session.capabilities", {"page": "index.html"}, request)
    sign_in(api, "ann")
    again = api.call("session.capabilities", {"page": "index.html"}, request)
    assert first["data"]["signed_in"] is False and again["data"]["signed_in"] is True   # a read is never replayed


# --- company.list ---------------------------------------------------------------------------------------------------

def archive(world, company):
    from tests.authz_world import _Conn
    with _Conn(world.master) as c:
        c.execute("UPDATE company_registry SET is_archived = 1 WHERE company_id = ?", (world.company_id(company),))


def codes(envelope):
    return [c["company_code"] for c in ok(envelope, "company.list")["companies"]]


def test_contract_company_list_shapes_for_the_master(world, api):
    world.user("boss", master=True)
    sign_in(api, "boss")
    data = ok(api.call("company.list", {}), "company.list")
    assert data["companies"] == [
        {"company_id": world.company_id("CHILD"), "company_code": "CHILD", "legal_name": "CHILD",
         "parent_company_id": world.company_id("PARENT")},
        {"company_id": world.company_id("OTHER"), "company_code": "OTHER", "legal_name": "OTHER",
         "parent_company_id": None},
        {"company_id": world.company_id("PARENT"), "company_code": "PARENT", "legal_name": "PARENT",
         "parent_company_id": None}]


def test_contract_company_list_hides_archived_companies(world, api):
    world.user("boss", master=True)
    archive(world, "OTHER")
    sign_in(api, "boss")
    assert codes(api.call("company.list", {})) == ["CHILD", "PARENT"]


def test_contract_company_list_shows_only_granted_companies(world, api):
    ann = world.user("ann")
    world.grant(ann, "PARENT", "Admin")
    sign_in(api, "ann")
    assert codes(api.call("company.list", {})) == ["CHILD", "PARENT"]     # the subsidiary inherits the grant


def test_contract_company_list_with_no_grant_is_empty(world, api):
    world.user("ann")
    sign_in(api, "ann")
    assert codes(api.call("company.list", {})) == []


def test_contract_company_list_needs_sign_in(world, api):
    refused(api.call("company.list", {}), "not_signed_in")


def test_contract_company_list_refuses_an_ended_session(world, api):
    ann = world.user("ann")
    sign_in(api, "ann")
    bump_epoch(world, ann)
    refused(api.call("company.list", {}), "session_ended")
    assert api.holder.snapshot() == (None, None)
    refused(api.call("company.list", {}), "not_signed_in")


def test_contract_company_list_refuses_a_deactivated_person(world, api):
    ann = world.user("ann")
    sign_in(api, "ann")
    world.set_user_active(ann, False)
    refused(api.call("company.list", {}), "permission_denied")


def test_contract_company_list_rejects_input(world, api):
    world.user("ann")
    sign_in(api, "ann")
    refused(api.call("company.list", {"include_archived": True}), "bad_request")


def test_contract_company_list_repeat_reads_again(world, api):
    world.user("boss", master=True)
    sign_in(api, "boss")
    request = rid()
    assert codes(api.call("company.list", {}, request)) == ["CHILD", "OTHER", "PARENT"]
    archive(world, "OTHER")
    assert codes(api.call("company.list", {}, request)) == ["CHILD", "PARENT"]


# --- task.cancel ----------------------------------------------------------------------------------------------------

def test_contract_task_cancel_shapes(world, api):
    assert ok(api.call("task.cancel", {"task_id": rid()}), "task.cancel") == {"cancelled": False}
    refused(api.call("task.cancel", {}), "bad_request")


def test_contract_task_cancel_stops_a_running_long_call(world):
    from modules.api.registry import Action, build
    steps = []

    def long_handler(call, params):
        for step in range(200):
            if call.cancelled:
                return {"status": "cancelled", "steps": step}
            call.progress(step, 200)
            steps.append(step)
            time.sleep(0.01)
        return {"status": "done", "steps": 200}

    from modules.api.actions import TASK_CANCEL
    registry = build([], [TASK_CANCEL, Action(name="test.long", service="test", permission="-", sub_phase="3.1",
                                              writes=False, scope="none", long=True, input={},
                                              output={"status": "str", "steps": "int"}, handler=long_handler)], {})
    dispatcher = Dispatcher(world.master, registry, max_concurrent=1)
    events = []
    dispatcher.events.set_sink(events.append)
    try:
        task = rid()
        running = dispatcher.submit("test.long", {}, task)
        while len(steps) < 3:
            time.sleep(0.005)
        # the pool is full (one worker, busy): cancel still runs at once on the control worker
        assert dispatcher.submit("task.cancel", {"task_id": task}).result(5)["data"] == {"cancelled": True}
        result = running.result(10)["data"]
        assert result["status"] == "cancelled" and result["steps"] < 200
        assert events and all(e["type"] == "progress" and e["task_id"] == task for e in events)
    finally:
        dispatcher.shutdown()


def test_contract_task_cancel_long_call_needs_a_task_id(world):
    from modules.api.registry import Action, build
    registry = build([], [Action(name="test.long", service="test", permission="-", sub_phase="3.1", writes=False,
                                 scope="none", long=True, input={}, output={}, handler=lambda c, p: {})], {})
    dispatcher = Dispatcher(world.master, registry)
    try:
        refused(dispatcher.call("test.long", {}), "bad_request")
        assert dispatcher.call("test.long", {}, rid()) == {"ok": True, "data": {}}
    finally:
        dispatcher.shutdown()


def test_every_built_action_is_one_of_the_3_1_b_set():
    assert sorted(a.name for a in REGISTRY.built()) == ["company.list", "session.capabilities", "session.signin",
                                                        "task.cancel"]


def test_threads_are_released(world, api):
    world.user("ann")
    before = threading.active_count()
    for _ in range(3):
        api.submit("session.capabilities", {"page": "index.html"}).result(10)
    assert threading.active_count() <= before + api.max_concurrent
