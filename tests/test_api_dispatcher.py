"""The dispatcher's own rules (plan 3A, 3F; spike notes section 4): call never raises and sends no traceback; the
1 MB payload limit; request ids; session_epoch on every call; the bounded pool and one writer at a time; the
company context; the registry rows; value types; files by id; and the HTTP test adapter on the same layer.
"""
import json
import logging
import re
import threading
import time
import urllib.request
import uuid
from decimal import Decimal

import pytest

from modules.api import files as files_module
from modules.api import registry as registry_module
from modules.api import shapes, values
from modules.api.dispatcher import MAX_CONCURRENT_CALLS, MAX_PAYLOAD_BYTES, Dispatcher
from modules.api.registry import Action, build
from modules.services.errors import ValidationError
from modules.api import errors
from tests.api_envelope import error_of, refused_as, result_of
from tests.authz_world import PASSWORD, world  # noqa: F401  (fixture)


def rid():
    return uuid.uuid4().hex


class Meter:
    """Counts how many handlers run at once, in all and among writers."""

    def __init__(self):
        self.lock = threading.Lock()
        self.now = self.most = self.writers = self.most_writers = 0
        self.writes_done = 0

    def enter(self, writing):
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
            if writing:
                self.writers += 1
                self.most_writers = max(self.most_writers, self.writers)

    def leave(self, writing):
        with self.lock:
            self.now -= 1
            if writing:
                self.writers -= 1
                self.writes_done += 1


def make(meter, *, hold=0.05):
    def slow(writing):
        def handler(call, params):
            meter.enter(writing)
            try:
                time.sleep(hold)
            finally:
                meter.leave(writing)
            return {"n": params.get("n", 0)}
        return handler

    def boom(call, params):
        raise RuntimeError(r"D:\vault\secret.db is broken")

    def echo(call, params):
        return {"cents": values.money(params["amount"]), "rate": values.tax_rate(params["rate"]),
                "price": values.unit_price(params["price"]), "qty": values.quantity(params["qty"])}

    def whoami(call, params):
        return {"user_id": call.session.user_id}

    def company(call, params):
        return {"company_id": call.context.company_id, "now": call.context.now}

    def choose(call, params):
        return {"file_id": call.files.choose_open([])}

    rows = [
        Action(name="test.read", service="t", permission="-", sub_phase="3.1", writes=False, scope="none",
               input={"n?": "int"}, output={"n": "int"}, handler=slow(False)),
        Action(name="test.write", service="t", permission="-", sub_phase="3.1", writes=True, scope="none",
               input={"n?": "int"}, output={"n": "int"}, handler=slow(True)),
        Action(name="test.boom", service="t", permission="-", sub_phase="3.1", writes=False, scope="none",
               input={}, output={}, handler=boom),
        Action(name="test.shape", service="t", permission="-", sub_phase="3.1", writes=False, scope="none",
               input={}, output={"n": "int"}, handler=lambda c, p: {"n": "1"}),
        Action(name="test.echo", service="t", permission="-", sub_phase="3.1", writes=False, scope="none",
               input={"amount": "money", "rate": "tax_rate", "price": "unit_price", "qty": "quantity",
                      "blob?": "str"},
               output={"cents": "money", "rate": "tax_rate", "price": "unit_price", "qty": "quantity"},
               handler=echo),
        Action(name="test.whoami", service="t", permission="signed_in", sub_phase="3.1", writes=False,
               scope="session", input={}, output={"user_id": "id"}, handler=whoami),
        Action(name="test.company", service="t", permission="period.view", sub_phase="3.1", writes=False,
               scope="company", input={}, output={"company_id": "id", "now": "str"}, handler=company),
        Action(name="test.choose", service="t", permission="-", sub_phase="3.1", writes=False, scope="none",
               input={}, output={"file_id": "str?"}, handler=choose),
        Action(name="test.later", service="t", permission="-", sub_phase="3.5", writes=False),
    ]
    from modules.api.actions import BUILT
    return build([], [*BUILT, *rows], {"index.html": "3.1"})


@pytest.fixture
def meter():
    return Meter()


@pytest.fixture
def api(world, meter):
    dispatcher = Dispatcher(world.master, make(meter))
    yield dispatcher
    dispatcher.shutdown()


# --- never raises, no traceback ---------------------------------------------------------------------------------

def test_an_exception_becomes_a_typed_internal_error_with_no_traceback(api, caplog):
    caplog.set_level(logging.ERROR)
    envelope = api.call("test.boom", {})
    assert refused_as(envelope, "internal")
    text = json.dumps(envelope)
    assert "Traceback" not in text and "secret.db" not in text and "RuntimeError" not in text and "stack" not in text
    assert "secret.db is broken" in caplog.text           # the details go to the log file only


def test_an_internal_error_has_a_ref_that_the_log_line_and_its_traceback_carry(api, caplog):
    caplog.set_level(logging.INFO)
    error = error_of(api.call("test.boom", {}))
    assert error["kind"] == "unavailable" and error["field"] is None and error["problems"] == []
    lines = [r for r in caplog.records if error["ref"] in r.getMessage()]
    assert len(lines) == 1 and lines[0].levelno == logging.ERROR and lines[0].exc_info is not None
    assert "code=internal" in lines[0].getMessage() and "test.boom" in lines[0].getMessage()
    assert error["ref"] not in error["message"] and "secret.db" not in json.dumps(error)


def test_two_refusals_get_different_refs(api):
    refs = {error_of(api.call("test.boom", {}))["ref"] for _ in range(20)}
    assert len(refs) > 1


def test_every_refusal_is_logged_with_its_ref_and_code_never_its_input(world, api, caplog):
    world.user("ann")
    caplog.set_level(logging.INFO)
    error = error_of(api.call("session.signin", {"username": "ann", "password": "typed secret 123"}, rid()))
    line = next(r.getMessage() for r in caplog.records if error["ref"] in r.getMessage())
    assert "code=authentication_failed" in line and "kind=validation" in line
    assert "typed secret" not in caplog.text and "ann" not in line


def test_the_contract_kinds_are_the_ones_reports_md_lists():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "docs" / "contracts" / "reports.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| `kind` |"))
    listed = re.findall(r"`(\w+)`", row.split("One of", 1)[1].split(".", 1)[0])
    assert tuple(listed) == errors.KINDS


def test_every_error_kind_the_dispatcher_can_return_is_one_the_contract_lists():
    assert set(errors.CODE_KINDS.values()) <= set(errors.KINDS)
    import inspect
    from modules.services import errors as service_errors
    classes = [c for _, c in inspect.getmembers(service_errors, inspect.isclass) if issubclass(c, Exception)
               and c.__module__ == service_errors.__name__]
    for cls in classes:                                   # every typed service error maps to a listed kind
        assert errors.CODE_KINDS[errors.service_code(_instance(cls))] in errors.KINDS, cls


def _instance(cls):
    from modules.services import errors as service_errors
    special = {service_errors.LoginThrottledError: (5,), service_errors.ConfirmationRequiredError: (["r"],),
               service_errors.DuplicateContactError: ("dup", []), service_errors.DeferredDenialError: ("no", None),
               service_errors.SaveFailedError: (), service_errors.RecoveryPausedError: (),
               service_errors.SessionEndedError: ()}
    return cls(*special.get(cls, ("a sentence",)))


@pytest.mark.parametrize("cls_name, kind", [
    ("ConfirmationRequiredError", "confirm_required"), ("ValidationError", "validation"),
    ("NotFoundError", "not_found"), ("PermissionDeniedError", "permission"), ("PeriodClosedError", "period_closed"),
    ("SaveFailedError", "save_failed"), ("KeyUnavailableError", "unavailable"), ("InstallationError", "unavailable"),
    ("SessionEndedError", "permission")])
def test_service_errors_map_to_the_contract_kinds(cls_name, kind):
    from modules.services import errors as service_errors
    envelope = errors.from_service_error(_instance(getattr(service_errors, cls_name)), "test.x")
    assert error_of(envelope)["kind"] == kind


def test_a_confirmation_needed_reaches_the_page_as_confirm_required(world):
    from modules.services.errors import ConfirmationRequiredError

    def needs_confirm(call, params):
        raise ConfirmationRequiredError(["ap_clerk"])
    registry = build([], [Action(name="test.confirm", service="t", permission="-", sub_phase="3.1", writes=False,
                                 scope="none", input={}, output={}, handler=needs_confirm)], {})
    dispatcher = Dispatcher(world.master, registry)
    try:
        error = error_of(dispatcher.call("test.confirm", {}))
        assert error["kind"] == "confirm_required" and error["message"] == "This removes: ap_clerk. Confirm to continue."
    finally:
        dispatcher.shutdown()


@pytest.mark.parametrize("params, field", [
    ({"rate": "1", "price": "1", "qty": "1"}, "amount"),                       # missing
    ({"amount": "1", "rate": "1", "price": "1", "qty": "1", "extra": 1}, "extra"),  # unknown
    ({"amount": "1", "rate": "1", "price": "1", "qty": "1", "blob": 5}, "blob"),   # wrong JSON type
])
def test_a_bad_request_names_the_field_at_fault(api, params, field):
    envelope = api.call("test.echo", params)
    assert refused_as(envelope, "bad_request") and envelope["error"]["field"] == field


def test_a_result_that_breaks_its_shape_is_an_internal_error(api):
    assert refused_as(api.call("test.shape", {}), "internal")


@pytest.mark.parametrize("name", [None, 5, "", "nodot", "Upper.case", "a.b.c", "test.read;", "__class__.x",
                                  "call.__globals__"])
def test_a_bad_action_name_is_a_bad_request(api, name):
    assert refused_as(api.call(name, {}), "bad_request")


def test_unknown_and_unbuilt_actions_are_refused(api):
    assert refused_as(api.call("test.nothing", {}), "unknown_action")
    assert refused_as(api.call("test.later", {}), "not_built")
    assert error_of(api.call("bill.post", {}, rid()))["kind"] in ("unavailable", "not_found")


def test_call_survives_anything(api, monkeypatch):
    monkeypatch.setattr(api, "_call", lambda *a: 1 / 0)
    assert refused_as(api.call("test.read", {}), "internal")


def test_params_that_are_not_json_are_a_bad_request(api):
    assert refused_as(api.call("test.read", {"n": float("nan")}), "bad_request")
    assert refused_as(api.call("test.read", {"n": object()}), "bad_request")


# --- the payload limit -------------------------------------------------------------------------------------------

def test_a_2_mb_payload_gets_the_typed_error(api):
    big = "x" * (2 * 1024 * 1024)
    envelope = api.call("test.echo", {"amount": "1.00", "rate": "5", "price": "1", "qty": "1", "blob": big})
    assert refused_as(envelope, "payload_too_large")


def test_a_payload_just_under_the_limit_runs(api):
    blob = "x" * (MAX_PAYLOAD_BYTES - 200)
    envelope = api.call("test.echo", {"amount": "1.00", "rate": "5", "price": "1", "qty": "1", "blob": blob})
    assert envelope["ok"] is True


def test_a_result_over_the_limit_gets_the_typed_error(world, meter):
    registry = build([], [Action(name="test.huge", service="t", permission="-", sub_phase="3.1", writes=False,
                                 scope="none", input={}, output={"s": "str"},
                                 handler=lambda c, p: {"s": "y" * (MAX_PAYLOAD_BYTES + 1)})], {})
    dispatcher = Dispatcher(world.master, registry)
    try:
        assert refused_as(dispatcher.call("test.huge", {}), "payload_too_large")
    finally:
        dispatcher.shutdown()


# --- request ids --------------------------------------------------------------------------------------------------

def test_a_repeated_write_runs_once(api, meter):
    request = rid()
    results = [f.result(10) for f in [api.submit("test.write", {"n": 7}, request) for _ in range(5)]]
    assert all(r == {"ok": True, "result": {"n": 7}, "warnings": []} or refused_as(r, "in_progress") for r in results)
    assert api.call("test.write", {"n": 7}, request) == {"ok": True, "result": {"n": 7}, "warnings": []}
    assert meter.writes_done == 1


def test_a_repeat_of_a_running_write_returns_at_once(api, meter):
    request = rid()
    first = api.submit("test.write", {"n": 3}, request)
    while meter.now == 0:
        time.sleep(0.001)
    assert refused_as(api.call("test.write", {"n": 3}, request), "in_progress")
    assert first.result(10) == {"ok": True, "result": {"n": 3}, "warnings": []}
    assert api.call("test.write", {"n": 3}, request) == {"ok": True, "result": {"n": 3}, "warnings": []}
    assert meter.writes_done == 1


def test_a_running_long_call_cannot_share_its_task_id(world):
    gate = threading.Event()
    registry = build([], [Action(name="test.long", service="t", permission="-", sub_phase="3.1", writes=False,
                                 scope="none", long=True, input={}, output={},
                                 handler=lambda c, p: (gate.wait(10), {})[1])], {})
    dispatcher = Dispatcher(world.master, registry)
    try:
        task = rid()
        first = dispatcher.submit("test.long", {}, task)
        while not dispatcher._tasks:
            time.sleep(0.001)
        assert refused_as(dispatcher.call("test.long", {}, task), "in_progress")
        assert dispatcher.cancel_task(task) is True                # still the first call's cancel
        gate.set()
        assert first.result(10)["ok"] is True
    finally:
        dispatcher.shutdown()


def test_the_request_log_forgets_finished_entries_past_a_running_one(api, monkeypatch):
    from modules.api import dispatcher as dispatcher_module
    monkeypatch.setattr(dispatcher_module, "REQUEST_LOG_SIZE", 3)
    stuck = dispatcher_module._Pending("f", None)
    api._requests["stuck"] = stuck                                 # a call that never finishes
    for n in range(10):
        api.call("test.write", {"n": n}, rid())
    assert "stuck" in api._requests and len(api._requests) <= 4


def test_a_new_request_id_writes_again(api, meter):
    api.call("test.write", {"n": 1}, rid())
    api.call("test.write", {"n": 1}, rid())
    assert meter.writes_done == 2


def test_a_write_needs_a_well_formed_request_id(api, meter):
    for bad in (None, "", "short", "has space in it!", "x" * 65, 12345678):
        assert refused_as(api.call("test.write", {}, bad), "bad_request")
    assert meter.writes_done == 0


def test_a_reused_id_for_other_input_is_refused(api, meter):
    request = rid()
    api.call("test.write", {"n": 1}, request)
    assert refused_as(api.call("test.write", {"n": 2}, request), "request_reused")
    assert meter.writes_done == 1


def test_a_repeat_from_another_person_is_refused(world, api, meter):
    world.user("ann")
    world.user("bob")
    registry = api.registry
    request = rid()
    api.call("session.signin", {"username": "ann", "password": PASSWORD}, rid())
    first = api.call("test.whoami", {}, request)
    assert first["ok"] is True
    # a signed-in writing action fingerprinted under ann is refused for bob
    w = Action(name="test.signed_write", service="t", permission="signed_in", sub_phase="3.1", writes=True,
               scope="session", input={}, output={"user_id": "id"},
               handler=lambda c, p: {"user_id": c.session.user_id})
    api.registry = build([], [*registry.actions.values(), w], {"index.html": "3.1"})
    assert api.call("test.signed_write", {}, request)["ok"] is True
    api.call("session.signin", {"username": "bob", "password": PASSWORD}, rid())
    assert refused_as(api.call("test.signed_write", {}, request), "request_reused")


# --- the session and session_epoch --------------------------------------------------------------------------------

def test_the_epoch_is_checked_on_a_call_whose_handler_never_reads_the_person(world, api):
    from tests.authz_world import _Conn
    ann = world.user("ann")
    api.call("session.signin", {"username": "ann", "password": PASSWORD}, rid())
    assert result_of(api.call("test.whoami", {})) == {"user_id": ann}
    with _Conn(world.master) as c:
        c.execute("UPDATE app_user SET session_epoch = session_epoch + 1 WHERE user_id = ?", (ann,))
    assert refused_as(api.call("test.whoami", {}), "session_ended")
    assert refused_as(api.call("test.whoami", {}), "not_signed_in")


def test_a_session_action_needs_sign_in(api):
    assert refused_as(api.call("test.whoami", {}), "not_signed_in")


def test_a_company_action_needs_an_open_company_and_gets_a_fresh_context(world, api):
    ann = world.user("ann")
    api.call("session.signin", {"username": "ann", "password": PASSWORD}, rid())
    assert refused_as(api.call("test.company", {}), "no_company_open")
    opened = world.ctx(ann, "PARENT")
    api.holder.open_company(opened)
    time.sleep(0.01)
    data = result_of(api.call("test.company", {}))
    assert data["company_id"] == world.company_id("PARENT") and data["now"] >= opened.now


# --- the pool and the writer lock ---------------------------------------------------------------------------------

def test_16_concurrent_calls_run_at_most_8_at_once(world):
    meter = Meter()
    dispatcher = Dispatcher(world.master, make(meter, hold=0.2))
    try:
        futures = [dispatcher.submit("test.read", {"n": i}, rid()) for i in range(16)]
        assert all(f.result(30)["ok"] for f in futures)
    finally:
        dispatcher.shutdown()
    assert meter.most == MAX_CONCURRENT_CALLS == 8


def test_16_concurrent_mixed_calls_have_one_writer_at_a_time(api, meter):
    futures = [api.submit("test.write" if i % 2 else "test.read", {"n": i}, rid()) for i in range(16)]
    assert all(f.result(30)["ok"] for f in futures)
    assert 1 < meter.most <= MAX_CONCURRENT_CALLS
    assert meter.most_writers == 1 and meter.writes_done == 8


def test_direct_calls_from_many_threads_are_bounded_too(api, meter):
    threads = [threading.Thread(target=api.call, args=("test.read", {}, rid())) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert meter.most <= MAX_CONCURRENT_CALLS


def test_the_pool_has_a_bounded_number_of_threads(api):
    for _ in range(40):
        api.submit("test.read", {}, rid())
    time.sleep(0.2)
    pool = [t for t in threading.enumerate() if t.name.startswith("api-call")]
    assert 0 < len(pool) <= MAX_CONCURRENT_CALLS


def test_writes_to_different_databases_do_not_wait_for_each_other(api, tmp_path):
    first, second = api._writer_lock(tmp_path / "a.db"), api._writer_lock(tmp_path / "b.db")
    assert first is not second and first is api._writer_lock(str(tmp_path / "a.db"))


# --- value types --------------------------------------------------------------------------------------------------

def test_value_types_round_trip(api):
    envelope = api.call("test.echo", {"amount": "(1,234.50)", "rate": "8.25%", "price": "12.3456", "qty": 2.5})
    assert envelope == {"ok": True, "result": {
        "cents": {"cents": -123450, "text": "-1,234.50"}, "rate": {"value": "8.25", "text": "8.25%"},
        "price": {"value": "12.3456", "text": "12.3456"}, "qty": {"value": "2.5", "text": "2.5"}}, "warnings": []}
    sent = envelope["result"]          # the page sends back what it got: the objects parse to the same values
    again = api.call("test.echo", {"amount": sent["cents"], "rate": sent["rate"], "price": sent["price"],
                                   "qty": sent["qty"]})
    assert again["result"] == envelope["result"]


@pytest.mark.parametrize("field, value", [("amount", "1.234"), ("amount", 12), ("amount", "abc"), ("amount", 1.5),
                                          ("price", "1.23456"), ("rate", "101"), ("rate", "-1"),
                                          ("qty", "1e5"), ("amount", "1,23.00"), ("amount", {"cents": 1.5})])
def test_bad_typed_values_are_validation_errors(api, field, value):
    params = {"amount": "1", "rate": "1", "price": "1", "qty": "1"} | {field: value}
    envelope = api.call("test.echo", params)
    assert refused_as(envelope, "validation")
    assert envelope["error"]["field"] == field              # the page marks the one input at fault


def test_money_text_and_unit_price_places():
    assert values.money(123456789) == {"cents": 123456789, "text": "1,234,567.89"}
    assert values.unit_price(Decimal("1234.5")) == {"value": "1234.5", "text": "1,234.5000"}
    assert values.parse_money("1,000") == 100000 and values.parse_money({"cents": 5, "text": "0.05"}) == 5
    with pytest.raises(ValidationError):
        values.parse_money("10000000000000.00")
    with pytest.raises(TypeError):
        values.money(1.5)


def test_shapes_refuse_unknown_types_and_secrets_never_go_out():
    with pytest.raises(ValueError):
        shapes.check_spec({"a": "float"})
    assert not shapes.output_matches({"p": "secret"}, {"p": "x"})
    assert not hasattr(shapes, "without_secrets")       # F6: removed, fingerprints are keyed hashes instead


# --- the registry ---------------------------------------------------------------------------------------------------

def test_the_registry_holds_the_page_map_rows():
    registry = registry_module.default_registry()
    # the map's 521 actions, plus session.capabilities and task.cancel (API-layer actions the map does not list)
    assert len(registry.actions) == 521 + 2
    assert sum(1 for a in registry.actions.values() if not a.built) == 521 - 2   # session.signin, company.list
    assert registry.page_sub_phases["companies.html"] == "3.1"
    assert registry.get("company.list").pages == ("companies.html", "index.html")
    assert registry.get("bill.post") is None or not registry.get("bill.post").built


def test_a_built_row_cannot_be_later_than_the_map():
    planned = [Action(name="a.b", service="s", permission="-", sub_phase="3.1", writes=False)]
    late = Action(name="a.b", service="s", permission="-", sub_phase="3.2", writes=False, scope="none", input={},
                  output={}, handler=lambda c, p: {})
    with pytest.raises(ValueError):
        build(planned, [late], {})


@pytest.mark.parametrize("row", [
    dict(permission="no.such.code"), dict(permission="period.view", scope="session"), dict(permission="-",
                                                                                         scope="session"),
    dict(sub_phase="3.99"), dict(input=None), dict(output={"x": "float"}), dict(name="nodot")])
def test_a_malformed_built_row_is_refused(row):
    base = dict(name="a.b", service="s", permission="-", sub_phase="3.1", writes=False, scope="none", input={},
                output={}, handler=lambda c, p: {})
    with pytest.raises(ValueError):
        build([], [Action(**(base | row))], {})


def _conversion_script():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "convert_page_map", Path(__file__).resolve().parent.parent / "scripts" / "convert_page_map.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def test_the_planned_rows_follow_the_conversion_script_tables():
    script = _conversion_script()
    from modules.api import planned_actions
    assert all(row[4] in script.SUB_PHASES for row in planned_actions.PLANNED)
    assert set(planned_actions.PAGES.values()) <= set(script.SUB_PHASES)
    assert script.writes("company.list") is False and script.writes("bill.post") is True


def test_the_planned_rows_match_the_conversion_script(tmp_path, capsys):
    """F6: regenerate planned_actions.py from the page map in a temp folder and compare byte for byte. The page map
    is a planning document outside the repo (STRATALEDGER_PAGE_MAP, else the planning folder in the home folder)."""
    import os
    from pathlib import Path
    page_map = Path(os.environ.get("STRATALEDGER_PAGE_MAP")
                    or Path.home() / "Strata_Teams" / "docs" / "phase3_page_action_map_2026-12-03.md")
    if not page_map.is_file():
        pytest.skip(f"the page map is not on this computer ({page_map.name}); set STRATALEDGER_PAGE_MAP")
    out = tmp_path / "planned_actions.py"
    assert _conversion_script().main([str(page_map), "--apply", "--out", str(out)]) == 0
    committed = Path(__file__).resolve().parent.parent / "modules" / "api" / "planned_actions.py"
    assert out.read_bytes() == committed.read_bytes()


def test_the_conversion_script_writes_only_where_it_is_told(tmp_path):
    script = _conversion_script()
    out = tmp_path / "x.py"
    script.write_rows(out, [("a.b", "-", "s", "exists", "3.1", ("index.html",), False)], {"index.html": "3.1"},
                      "map.md")
    assert bytes([13, 10]) not in out.read_bytes() and out.read_text(encoding="utf-8").startswith('"""GENERATED')


# --- files by id ----------------------------------------------------------------------------------------------------

class FakeDialogs:
    def __init__(self, path):
        self.path = path

    def choose_open(self, file_types):
        return self.path

    def choose_save(self, name, file_types):
        return self.path


def test_a_chosen_file_reaches_the_page_only_as_an_opaque_id(api, tmp_path):
    secret_path = tmp_path / "private folder" / "statement.csv"
    api.files.set_dialogs(FakeDialogs(str(secret_path)))
    envelope = api.call("test.choose", {})
    file_id = result_of(envelope)["file_id"]
    assert len(file_id) == 32 and str(tmp_path) not in json.dumps(envelope) and "statement" not in json.dumps(envelope)
    assert api.files.path(file_id) == str(secret_path)
    with pytest.raises(Exception):
        api.files.path(file_id, files_module.SAVE)
    api.files.forget_all()
    with pytest.raises(Exception):
        api.files.path(file_id)


def test_a_cancelled_dialog_gives_no_id(api):
    api.files.set_dialogs(FakeDialogs(None))
    assert api.call("test.choose", {}) == {"ok": True, "result": {"file_id": None}, "warnings": []}


def test_no_dialog_port_is_a_validation_error(api):
    assert refused_as(api.call("test.choose", {}), "validation")


# --- the HTTP test adapter on the same layer -------------------------------------------------------------------------

def post(url, body):
    request = urllib.request.Request(url + "/api/call", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def test_the_http_adapter_serves_the_same_api(world):
    from tests.api_http_adapter import TEST_PORTS, TestAdapter
    world.user("boss", master=True)
    with TestAdapter(world.master) as adapter:
        assert adapter.server.server_address[0] == "127.0.0.1" and adapter.server.server_address[1] in TEST_PORTS
        signed = post(adapter.url, {"action": "session.signin", "request_id": rid(),
                                    "params": {"username": "boss", "password": PASSWORD}})
        assert signed["ok"] is True
        listed = post(adapter.url, {"action": "company.list", "params": {}})
        assert [c["company_code"] for c in result_of(listed)["companies"]] == ["CHILD", "OTHER", "PARENT"]
        big = post(adapter.url, {"action": "session.capabilities", "params": {"page": "x" * (2 * 1024 * 1024)}})
        assert refused_as(big, "payload_too_large")
        with urllib.request.urlopen(adapter.url + "/index.html", timeout=10) as page:
            assert b"shared/api.js" in page.read()
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(adapter.url + "/../config.py", timeout=10)


def test_two_http_adapters_never_share_a_port(world):
    from tests.api_http_adapter import TestAdapter
    with TestAdapter(world.master) as first, TestAdapter(world.master) as second:
        assert first.server.server_address[1] != second.server.server_address[1]
