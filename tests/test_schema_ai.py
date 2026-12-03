"""Schema slice "AI and vendor enablers", part 1 (Areas 18 and 20): AI settings, usage, prices, agent runs and
suggestions, the merchant store, the Capture inbox tables, and origin and agent run id on the audit log.

Owner rules: 2026-12-01 01:05 (Capture inbox, AI settings, merchant look-up), 20:40 (auto-post control, usage log,
price table, agent tables), 21:30. Column names are planning proposals unless an owner rule names them.
"""
import json
import sqlite3

import pytest

import modules.database as database
from modules.services.context import ServiceContext
from modules.services.tx import write_transaction
from tests.ledger_helpers import rejects
from tests.test_schema_ai_guards import next_transaction
from tests.test_schema_replan import ALL, insert, insert_sql, missing_audit

AT = "2026-04-01T09:00:00+00:00"


@pytest.fixture
def conn(fresh_company):
    connection = database.get_connection(fresh_company)
    yield connection
    connection.close()


def refusal(conn, sql, params=()):
    try:
        conn.execute(sql, params)
    except sqlite3.IntegrityError as error:
        return str(error)
    return None


# --- AI settings ---------------------------------------------------------------------------------------------------

def test_ai_settings_start_off_with_the_owner_defaults(conn):
    row = dict(conn.execute("SELECT * FROM ai_setting").fetchone())
    assert row["id"] == 1 and conn.execute("SELECT COUNT(*) FROM ai_setting").fetchone()[0] == 1
    assert (row["enabled"], row["merchant_lookup_on"], row["read_company_records"], row["block_post_while_amber"],
            row["assistant_auto_post"]) == (0, 0, 0, 0, 0)  # every switch and control starts off
    assert row["assistant_auto_post_limit_cents"] == 50000  # $500.00 per entry (owner 20:40)
    assert row["monthly_cap_cents"] == 2500 and row["per_person_cap_cents"] is None  # the per-person cap is optional


@pytest.mark.parametrize("column, value", [
    ("monthly_cap_cents", -1), ("monthly_cap_cents", 25.5), ("per_person_cap_cents", -1),
    ("per_person_cap_cents", 10.5), ("assistant_auto_post_limit_cents", -1), ("assistant_auto_post_limit_cents", 0.5),
    ("merchant_lookup_on", 2), ("read_company_records", 2), ("block_post_while_amber", 2), ("assistant_auto_post", 2),
    ("enabled", 2), ("model_tier", "Cheapest"), ("who_may_use", "Nobody"), ("warning_acknowledged_by", 1),
])
def test_ai_settings_refuse_bad_values(conn, column, value):
    assert rejects(conn, f"UPDATE ai_setting SET {column} = ? WHERE id = 1", (value,))


def test_ai_settings_take_good_values(conn):
    assert not rejects(conn, "UPDATE ai_setting SET per_person_cap_cents = 500, assistant_auto_post = 1, "
                             "assistant_auto_post_limit_cents = 25000, warning_acknowledged_by = 1, "
                             "warning_acknowledged_at = ? WHERE id = 1", (AT,))
    assert rejects(conn, *insert_sql("ai_setting", id=2))  # one row per company


def test_removal_terms_are_unique_ignoring_case(conn):
    insert(conn, "ai_removal_term", term="Project Falcon", added_by=1, added_at=AT)
    assert rejects(conn, *insert_sql("ai_removal_term", term="project falcon", added_by=1, added_at=AT))
    assert rejects(conn, *insert_sql("ai_removal_term", term="   ", added_by=1, added_at=AT))


# --- usage, prices, runs, suggestions, merchants -------------------------------------------------------------------

def usage(**values):
    row = {"used_at": AT, "usage_month": "2026-03", "user_id": 1, "provider": "Google", "model": "gemini-2.5-flash",
           "input_tokens": 1200, "output_tokens": 340, "cost_millicents": 113}
    row.update(values)
    return insert_sql("ai_usage", **row)


def test_usage_is_logged_in_integer_millicents_by_local_month(conn):
    usage_id = conn.execute(*usage()).lastrowid
    assert conn.execute("SELECT cost_millicents, usage_month FROM ai_usage WHERE usage_id = ?",
                        (usage_id,)).fetchone()[:] == (113, "2026-03")
    for column, value in (("cost_millicents", 1.5), ("cost_millicents", -1), ("input_tokens", -1),
                          ("output_tokens", 2.5), ("usage_month", "2026-13"), ("usage_month", "2026-3"),
                          ("usage_month", "March"), ("model", None), ("provider", None)):
        assert rejects(conn, *usage(**{column: value})), column


def test_usage_rows_are_never_changed_or_deleted(conn):
    usage_id = conn.execute(*usage()).lastrowid
    assert refusal(conn, "UPDATE ai_usage SET cost_millicents = 0 WHERE usage_id = ?", (usage_id,)) == \
        "AI usage rows are never changed"
    assert refusal(conn, "DELETE FROM ai_usage WHERE usage_id = ?", (usage_id,)) == "AI usage rows are never deleted"


def test_one_price_row_per_model_in_millicents(conn):
    insert(conn, "ai_model_price", provider="Google", model="gemini-2.5-flash", input_millicents_per_million=30000,
           output_millicents_per_million=250000, as_of="2026-12-01")
    assert rejects(conn, *insert_sql("ai_model_price", provider="Google", model="gemini-2.5-flash",
                                     input_millicents_per_million=1, output_millicents_per_million=1, as_of="2026-12-02"))
    for column, value in (("input_millicents_per_million", 0.5), ("output_millicents_per_million", -1),
                          ("as_of", "12/01/2026")):
        row = {"provider": "Google", "model": "other", "input_millicents_per_million": 1,
               "output_millicents_per_million": 1, "as_of": "2026-12-01", column: value}
        assert rejects(conn, *insert_sql("ai_model_price", **row)), column


def run(conn, status="Running", finished_at=None):
    return insert(conn, "agent_run", user_id=1, kind="Read document", started_at=AT, status=status,
                  finished_at=finished_at)


def test_an_agent_run_is_finished_exactly_when_it_has_a_finish_time(conn):
    run_id = run(conn)
    assert rejects(conn, "UPDATE agent_run SET status = 'Finished' WHERE run_id = ?", (run_id,))
    assert not rejects(conn, "UPDATE agent_run SET status = 'Finished', finished_at = ? WHERE run_id = ?", (AT, run_id))
    assert rejects(conn, *insert_sql("agent_run", user_id=1, kind="Chat", started_at=AT, finished_at=AT))
    assert rejects(conn, *insert_sql("agent_run", user_id=1, kind=" ", started_at=AT))


def test_a_suggestion_belongs_to_a_run_and_stores_no_confidence(conn):
    run_id = run(conn)
    names = [r[1] for r in conn.execute("PRAGMA table_info(agent_suggestion)")]
    assert not any("confidence" in n for n in names)  # owner 01:05: no confidence columns
    suggestion = insert(conn, "agent_suggestion", run_id=run_id, record_type="Bill", rationale="Matches PO 4471")
    assert rejects(conn, *insert_sql("agent_suggestion", run_id=999, record_type="Bill"))
    assert rejects(conn, "UPDATE agent_suggestion SET status = 'Accepted' WHERE suggestion_id = ?", (suggestion,))
    assert not rejects(conn, "UPDATE agent_suggestion SET status = 'Accepted', decided_by = 1, decided_at = ? "
                             "WHERE suggestion_id = ?", (AT, suggestion))


def test_a_merchant_is_stored_once(conn):
    insert(conn, "merchant_lookup", merchant_name="SHELL OIL 5521", summary="Fuel station", looked_up_at=AT)
    assert rejects(conn, *insert_sql("merchant_lookup", merchant_name="shell oil 5521", looked_up_at=AT))


# --- Capture inbox -------------------------------------------------------------------------------------------------

def address(conn):
    return insert(conn, "capture_address", address="ap@example.com", item_type="Vendor bill")


def email(address_id, **values):
    row = {"source": "Email", "address_id": address_id, "provider_message_id": "m-1", "from_address": "a@b.com",
           "received_at": AT, "status": "Needs review"}
    row.update(values)
    return insert_sql("capture_message", **row)


def upload(**values):
    row = {"source": "Upload", "uploaded_by_user_id": 3, "content_fingerprint": "f" * 64, "received_at": AT,
           "status": "Draft ready"}
    row.update(values)
    return insert_sql("capture_message", **row)


def test_the_tray_takes_email_upload_and_chat(conn):
    address_id = address(conn)
    assert not rejects(conn, *email(address_id))
    assert not rejects(conn, *upload())
    assert not rejects(conn, *upload(source="Chat", content_fingerprint="e" * 64))
    assert rejects(conn, *upload(source="Fax", content_fingerprint="d" * 64))


@pytest.mark.parametrize("column", ["address_id", "provider_message_id", "from_address"])
def test_an_email_needs_its_email_columns(conn, column):
    sql, params = email(address(conn))
    row = dict(zip(["source", "address_id", "provider_message_id", "from_address", "received_at", "status"], params))
    row[column] = None
    assert rejects(conn, *insert_sql("capture_message", **row))


def test_an_email_names_no_uploader(conn):
    assert rejects(conn, *email(address(conn), uploaded_by_user_id=3))


@pytest.mark.parametrize("source", ["Upload", "Chat"])
@pytest.mark.parametrize("column", ["uploaded_by_user_id", "content_fingerprint"])
def test_an_upload_names_who_sent_it_and_its_fingerprint(conn, source, column):
    assert rejects(conn, *upload(source=source, **{column: None}))


def test_an_upload_without_email_columns_is_fine(conn):
    message = conn.execute(*upload()).lastrowid
    assert conn.execute("SELECT address_id, provider_message_id, from_address FROM capture_message "
                        "WHERE message_id = ?", (message,)).fetchone()[:] == (None, None, None)


def test_an_email_is_booked_once_per_address(conn):
    address_id = address(conn)
    conn.execute(*email(address_id))
    assert rejects(conn, *email(address_id))
    other = insert(conn, "capture_address", address="receiving@example.com", item_type="Delivery ticket")
    assert not rejects(conn, *email(other))  # the same mail to two addresses is two rows


@pytest.mark.parametrize("status", ["Discarded", "Purged"])
def test_a_discarded_upload_can_be_uploaded_again(conn, status):
    """Owner 12/02 07:15: the fingerprint is unique only among messages that are not Discarded (a purged message was
    discarded first), like the Area 12 duplicate-file rule."""
    first = conn.execute(*upload()).lastrowid
    conn.execute("UPDATE capture_message SET status = ?, discard_reason_code = 'Wrong company' WHERE message_id = ?",
                 (status, first))
    again = conn.execute(*upload(uploaded_by_user_id=4)).lastrowid
    assert rejects(conn, *upload(source="Chat", uploaded_by_user_id=5))  # but only once more while that one is live
    assert rejects(conn, "UPDATE capture_message SET status = 'Needs review' WHERE message_id = ?", (first,))
    assert again != first


def test_an_upload_is_booked_once_by_its_content(conn):
    conn.execute(*upload())
    assert rejects(conn, *upload(source="Chat", uploaded_by_user_id=4))  # the same file again, from chat
    address_id = address(conn)
    assert not rejects(conn, *email(address_id, content_fingerprint="f" * 64))  # an email is flagged, not refused


def test_a_discard_needs_a_reason(conn):
    message = conn.execute(*upload()).lastrowid
    assert rejects(conn, "UPDATE capture_message SET status = 'Discarded' WHERE message_id = ?", (message,))
    assert rejects(conn, "UPDATE capture_message SET status = 'Discarded', discard_reason_code = 'Other', "
                         "discard_reason_text = 'short' WHERE message_id = ?", (message,))
    assert not rejects(conn, "UPDATE capture_message SET status = 'Discarded', discard_reason_code = 'Other', "
                             "discard_reason_text = 'Sent to the wrong company' WHERE message_id = ?", (message,))


def test_a_capture_message_status_is_one_of_the_tray_states(conn):
    assert rejects(conn, *upload(status="Done"))


def draft(message_id, **values):
    row = {"message_id": message_id, "target_type": "Vendor bill", "origin": "Person"}
    row.update(values)
    return insert_sql("capture_draft", **row)


def test_an_agent_draft_names_its_run(conn):
    message = conn.execute(*upload()).lastrowid
    assert rejects(conn, *draft(message, origin="Agent"))
    assert not rejects(conn, *draft(message, origin="Agent", run_id=run(conn)))
    assert not rejects(conn, *draft(message))  # a person's draft needs no run


def test_a_w9_draft_targets_a_new_vendor(conn):
    message = conn.execute(*upload(item_type="W-9")).lastrowid
    assert not rejects(conn, *draft(message, target_type="Vendor"))
    assert rejects(conn, *draft(message, target_type="Customer"))


def test_a_draft_is_confirmed_by_someone_at_a_time(conn):
    message = conn.execute(*upload()).lastrowid
    draft_id = conn.execute(*draft(message)).lastrowid
    assert rejects(conn, "UPDATE capture_draft SET confirmed_by = 1 WHERE draft_id = ?", (draft_id,))
    assert not rejects(conn, "UPDATE capture_draft SET confirmed_by = 1, confirmed_at = ? WHERE draft_id = ?",
                       (AT, draft_id))
    assert rejects(conn, *draft(message, fields_json="not json"))


# --- audit: every new table, the sender redacted, origin and run id -----------------------------------------------

NEW_TABLES = {"ai_setting": ALL, "ai_removal_term": ALL, "agent_run": ALL, "agent_suggestion": ALL,
              "ai_usage": ("insert",), "ai_model_price": ALL, "merchant_lookup": ALL, "capture_address": ALL,
              "capture_message": ALL, "capture_draft": ALL}


def test_every_new_table_is_audited(conn):
    assert missing_audit(conn, NEW_TABLES) == []


def test_the_sender_address_leaves_no_copy_in_the_audit_log(conn):
    message = conn.execute(*email(address(conn))).lastrowid
    conn.execute("UPDATE capture_message SET status = 'Reviewed' WHERE message_id = ?", (message,))
    rows = conn.execute("SELECT old_value, new_value FROM audit_log WHERE table_name = 'capture_message' "
                        "AND record_id = ?", (message,)).fetchall()
    assert len(rows) == 2 and all("a@b.com" not in (r[0] or "") + (r[1] or "") for r in rows)
    assert json.loads(rows[0][1])["from_address"] == "(removed)"


@pytest.mark.parametrize("column, value", [("origin", "Robot"), ("origin", "Rule")])
def test_the_audit_context_takes_only_service_origins(conn, column, value):
    assert rejects(conn, f"UPDATE audit_context SET {column} = ? WHERE id = 1", (value,))


def test_audit_rows_copy_the_origin_and_run_id_from_the_context(conn):
    conn.execute("UPDATE audit_context SET user_id = 7, origin = 'Agent', agent_run_id = 42 WHERE id = 1")
    # tables the Agent writer may write (owner 14:40: deny by default elsewhere)
    insert(conn, "agent_run", user_id=7, kind="capture", started_at=AT)
    insert(conn, "merchant_lookup", merchant_name="Home Depot", looked_up_at=AT)
    rows = conn.execute("SELECT table_name, origin, agent_run_id, user_id FROM audit_log ORDER BY log_id").fetchall()
    assert [r[:] for r in rows] == [("agent_run", "Agent", 42, 7), ("merchant_lookup", "Agent", 42, 7)]


def test_every_audit_trigger_copies_origin_and_run_id(conn):
    triggers = conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'trigger' "
                            "AND sql LIKE '%INSERT INTO audit_log%'").fetchall()
    assert len(triggers) > 170
    assert [name for name, sql in triggers
            if "terminal_id, origin, agent_run_id)" not in sql or "ctx.origin, ctx.agent_run_id" not in sql] == []


def context(path, origin="Agent", run_id=None, company=True):
    return ServiceContext(user_id=5, company_id=1, origin=origin, agent_run_id=run_id,
                          company_db_path=path if company else "elsewhere.db", master_db_path="master.db")


def test_a_write_transaction_stamps_origin_and_run_id_then_clears_them(fresh_company):
    with write_transaction(fresh_company, context(fresh_company, "Agent", 42)) as connection:
        connection.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
    with write_transaction(fresh_company, context(fresh_company, "Human")) as connection:
        connection.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Lowes', ?)", (AT,))
    check = database.get_connection(fresh_company)
    try:
        rows = check.execute("SELECT user_id, origin, agent_run_id FROM audit_log WHERE table_name = "
                             "'merchant_lookup' ORDER BY log_id").fetchall()
        assert [r[:] for r in rows] == [(5, "Agent", 42), (5, "Human", None)]
        assert check.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == (None, None)
    finally:
        check.close()


def test_the_company_file_is_found_whatever_its_spelling(fresh_company):
    import os
    spelled = os.path.relpath(fresh_company).upper() if os.name == "nt" else os.path.relpath(fresh_company)
    with write_transaction(fresh_company, context(spelled, "Agent", 42)) as connection:
        connection.execute("INSERT INTO merchant_lookup (merchant_name, looked_up_at) VALUES ('Home Depot', ?)", (AT,))
    check = database.get_connection(fresh_company)
    try:
        assert check.execute("SELECT origin, agent_run_id FROM audit_log").fetchone()[:] == ("Agent", 42)
    finally:
        check.close()


def test_a_write_to_another_file_does_not_stamp_the_origin(fresh_company):
    with write_transaction(fresh_company, context(fresh_company, "Agent", 42, company=False)) as connection:
        connection.execute("INSERT INTO account (code, name, type_id) VALUES ('1000', 'Cash', 1)")
    check = database.get_connection(fresh_company)
    try:
        assert check.execute("SELECT origin, agent_run_id FROM audit_log").fetchone()[:] == (None, None)
    finally:
        check.close()


def test_a_master_only_actor_still_writes_with_no_origin(fresh_company):
    """auth and backup codes pass a small actor with only user_id and now (no company path, no origin)."""
    from types import SimpleNamespace
    with write_transaction(fresh_company, SimpleNamespace(user_id=5, now=AT)) as connection:
        connection.execute("INSERT INTO account (code, name, type_id) VALUES ('1000', 'Cash', 1)")
    check = database.get_connection(fresh_company)
    try:
        assert check.execute("SELECT user_id, origin, agent_run_id FROM audit_log").fetchone()[:] == (5, None, None)
    finally:
        check.close()


# --- an 'Agent' row names its run (owner 12/02 07:15) ---------------------------------------------------------------

def test_the_audit_context_never_holds_an_agent_without_a_run(conn):
    assert rejects(conn, "UPDATE audit_context SET origin = 'Agent', agent_run_id = NULL WHERE id = 1")
    assert not rejects(conn, "UPDATE audit_context SET origin = 'Agent', agent_run_id = 7 WHERE id = 1")
    assert not rejects(conn, "UPDATE audit_context SET origin = NULL WHERE id = 1")   # tx.py's clear keeps the run (G4)
    next_transaction(conn, "UPDATE audit_context SET origin = 'Human', agent_run_id = NULL WHERE id = 1")
    assert conn.execute("SELECT origin, agent_run_id FROM audit_context").fetchone()[:] == ("Human", None)


def test_an_audit_row_never_holds_an_agent_without_a_run(conn):
    row = dict(table_name="account", record_id=1, action="Insert", origin="Agent")
    assert rejects(conn, *insert_sql("audit_log", **row))
    assert not rejects(conn, *insert_sql("audit_log", **{**row, "agent_run_id": 7}))
    assert not rejects(conn, *insert_sql("audit_log", **{**row, "origin": "Human"}))


def test_an_agent_write_without_a_run_is_refused_and_writes_nothing(fresh_company):
    from modules.services.errors import SaveFailedError
    with pytest.raises(SaveFailedError):
        with write_transaction(fresh_company, context(fresh_company, "Agent", None)) as connection:
            connection.execute("INSERT INTO account (code, name, type_id) VALUES ('1000', 'Cash', 1)")
    check = database.get_connection(fresh_company)
    try:
        assert check.execute("SELECT COUNT(*) FROM account").fetchone()[0] == 0
    finally:
        check.close()
