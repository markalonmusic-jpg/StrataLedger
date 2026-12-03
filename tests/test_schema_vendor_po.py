"""Schema slice "AI and vendor enablers", part 3 (Areas 3 and 9): W-9 vendor columns, the 1099 threshold, and unit
prices to 4 decimals on bill lines, PO lines and receipts (owner 2026-12-01: wire at 0.3850 a foot; 2026-12-02 00:10:
the 1099 threshold is a setting). Unit prices are integer hundredths of a cent; amounts stay whole cents.
"""
import sqlite3

import pytest

import modules.database as database
from tests.ledger_helpers import make_contact, rejects
from tests.test_schema_replan import ALL, columns, cost_code, insert, insert_sql, missing_audit

AT = "2026-04-01T09:00:00+00:00"
CLASSES = ["Individual or sole proprietor", "C corporation", "S corporation", "Partnership", "Trust or estate", "LLC",
           "Other"]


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


# --- W-9 vendor columns and the 1099 threshold -------------------------------------------------------------------

def test_a_vendor_holds_its_w9_fields(conn):
    assert {"tax_classification", "is_1099", "legal_name", "remit_to_address", "contact_name"} <= set(columns(conn, "contact"))
    vendor = make_contact(conn, "Sunbelt Panel Supply")
    assert conn.execute("SELECT is_1099, tax_classification FROM contact WHERE contact_id = ?",
                        (vendor,)).fetchone()[:] == (0, None)
    assert not rejects(conn, "UPDATE contact SET tax_classification = 'Partnership', is_1099 = 1, legal_name = ?, "
                             "remit_to_address = ?, contact_name = ? WHERE contact_id = ?",
                       ("Sunbelt Panel Supply LP", "PO Box 12, Mesa AZ 85201", "Dana Ruiz", vendor))


@pytest.mark.parametrize("value", CLASSES)
def test_the_seven_w9_tax_classifications_are_accepted(conn, value):
    assert not rejects(conn, "UPDATE contact SET tax_classification = ? WHERE contact_id = ?",
                       (value, make_contact(conn)))


@pytest.mark.parametrize("value", ["Corp", "LLC/LLP", "Sole proprietor", "partnership"])
def test_other_tax_classifications_are_refused(conn, value):
    assert rejects(conn, "UPDATE contact SET tax_classification = ? WHERE contact_id = ?", (value, make_contact(conn)))


def test_the_1099_flag_is_yes_or_no(conn):
    assert rejects(conn, "UPDATE contact SET is_1099 = 2 WHERE contact_id = ?", (make_contact(conn),))
    assert rejects(conn, "UPDATE contact SET is_1099 = NULL WHERE contact_id = ?", (make_contact(conn, "B"),))


def test_the_contact_audit_names_the_new_columns(conn):
    assert missing_audit(conn, {"contact": ALL}) == []


def test_the_1099_threshold_is_kept_by_tax_year(conn):
    """Owner 12/02 07:15: one row per tax year (payments made in that year), seeded 2025 $600 and 2026 $2,000."""
    rows = conn.execute("SELECT tax_year, threshold_cents FROM form_1099_threshold ORDER BY tax_year").fetchall()
    assert [r[:] for r in rows] == [(2025, 60000), (2026, 200000)]
    assert "form_1099_threshold_cents" not in set(columns(conn, "company_settings"))
    assert not rejects(conn, *insert_sql("form_1099_threshold", tax_year=2027, threshold_cents=200000))
    assert rejects(conn, *insert_sql("form_1099_threshold", tax_year=2027, threshold_cents=250000))  # one row a year
    for column, value in (("threshold_cents", -1), ("threshold_cents", 600.5), ("threshold_cents", "six hundred"),
                          ("threshold_cents", None), ("tax_year", 1999), ("tax_year", 2026.5), ("tax_year", "FY26")):
        row = {"tax_year": 2030, "threshold_cents": 60000, column: value}
        assert rejects(conn, *insert_sql("form_1099_threshold", **row)), (column, value)
    assert conn.execute("SELECT COUNT(*) FROM form_1099_threshold WHERE tax_year = 2031").fetchone()[0] == 0  # missing
    assert missing_audit(conn, {"form_1099_threshold": ALL}) == []


# --- bill lines: unit price to 4 decimals --------------------------------------------------------------------------

def test_a_bill_line_price_has_four_decimals(conn):
    names = set(columns(conn, "invoice_line"))
    assert "unit_price_hundredth_cents" in names and "unit_price_cents" not in names
    line_id = insert(conn, "invoice_line", quantity=1000, unit_price_hundredth_cents=3850)  # wire at $0.3850 a foot
    assert conn.execute("SELECT unit_price_hundredth_cents FROM invoice_line WHERE line_id = ?",
                        (line_id,)).fetchone()[0] == 3850
    for value in (38.5, -1):
        assert rejects(conn, *insert_sql("invoice_line", quantity=1, unit_price_hundredth_cents=value)), value


def draft_with_lines(conn, subtotal, *lines):
    contact = make_contact(conn, "Sunbelt")
    invoice = conn.execute("INSERT INTO invoice (invoice_type, ledger_side, contact_id, invoice_number, issue_date, "
                           "due_date, subtotal_cents, total_cents) VALUES ('Bill', 'Purchase', ?, 'B-1', '2026-03-01', "
                           "'2026-03-31', ?, ?) RETURNING invoice_id", (contact, subtotal, subtotal)).fetchone()[0]
    for quantity, price in lines:
        insert(conn, "invoice_line", invoice_id=invoice, quantity=quantity, unit_price_hundredth_cents=price)
    return invoice


@pytest.mark.parametrize("subtotal, ok", [(116, True), (115, False), (11550, False)])
def test_a_bill_subtotal_is_whole_cents_rounded_from_the_lines(conn, subtotal, ok):
    invoice = draft_with_lines(conn, subtotal, (3, 3850))  # 3 ft x $0.3850 = $1.155, rounded to $1.16
    error = refusal(conn, "UPDATE invoice SET status = 'Sent' WHERE invoice_id = ?", (invoice,))
    assert (error is None or "subtotal_cents" not in error) if ok else "subtotal_cents" in error


def test_a_thousand_feet_of_wire_at_0_3850_is_385_dollars(conn):
    invoice = draft_with_lines(conn, 38500, (1000, 3850))
    error = refusal(conn, "UPDATE invoice SET status = 'Sent' WHERE invoice_id = ?", (invoice,))
    assert error is None or "subtotal_cents" not in error


# --- Area 9: units, material codes, purchase orders, receipts ------------------------------------------------------

def test_the_ten_shipped_units_come_in_order_with_kw(conn):
    codes = [r[0] for r in conn.execute("SELECT code FROM unit_of_measure WHERE is_shipped = 1 ORDER BY sort_order")]
    assert codes == ["ea", "ft", "kW", "hr", "ls", "box", "cnt", "day", "sf", "kit"]


@pytest.mark.parametrize("code", ["KW", " ft ", "", "   ", "a" * 11])
def test_a_unit_code_is_short_and_unique_ignoring_case(conn, code):
    assert rejects(conn, *insert_sql("unit_of_measure", code=code))


def test_a_unit_and_a_material_code_are_never_deleted(conn):
    unit = insert(conn, "unit_of_measure", code="roll")
    assert refusal(conn, "DELETE FROM unit_of_measure WHERE unit_id = ?", (unit,)) == \
        "A unit is never deleted; make it inactive"
    material = material_code(conn)
    assert refusal(conn, "DELETE FROM material_code WHERE material_id = ?", (material,)) == \
        "A material code is never deleted; make it inactive"
    assert not rejects(conn, "UPDATE unit_of_measure SET is_active = 0 WHERE unit_id = ?", (unit,))


def unit(conn, code="ft"):
    return conn.execute("SELECT unit_id FROM unit_of_measure WHERE code = ?", (code,)).fetchone()[0]


def material_code(conn, code="MAT-105", **values):
    row = {"code": code, "description": "Racking rail kit, 14 ft", "unit_id": unit(conn, "kit"),
           "cost_code_id": cost_code(conn, f"03-{conn.execute('SELECT COUNT(*) FROM cost_code').fetchone()[0]:03d}"),
           "default_unit_cost_cents": 30000}
    row.update(values)
    return insert(conn, "material_code", **row)


@pytest.mark.parametrize("values", [{"code": "MAT-12"}, {"code": "M-105"}, {"code": "MAT-10a"}, {"description": " "},
                                    {"unit_id": None}, {"cost_code_id": None}, {"default_unit_cost_cents": 300.5}])
def test_a_material_code_needs_its_fields(conn, values):
    with pytest.raises(sqlite3.IntegrityError):
        material_code(conn, **values)


def test_an_item_sku_is_unique_when_set(conn):
    material_code(conn, "MAT-105", item_sku="PNL-440")
    with pytest.raises(sqlite3.IntegrityError):
        material_code(conn, "MAT-106", item_sku="PNL-440")
    material_code(conn, "MAT-107")
    material_code(conn, "MAT-108")  # two codes with no SKU


def po(conn, **values):
    row = {"po_number": "1042", "po_type": "Materials", "vendor_id": make_contact(conn, "Sunbelt")}
    row.update(values)
    return insert_sql("purchase_order", **row)


@pytest.mark.parametrize("values", [{"po_type": "Purchase"}, {"status": "Open"}, {"vendor_id": None},
                                    {"retainage_pct": 10.0}, {"sent_method": "Email"},
                                    {"status": "Closed"}, {"status": "Closed", "closed_at": AT},
                                    {"status": "Closed", "closed_at": AT, "close_reason_code": "Other",
                                     "close_reason_text": "short"}, {"origin": "Rule"}])
def test_a_purchase_order_refuses_bad_headers(conn, values):
    assert rejects(conn, *po(conn, **values))


def test_a_purchase_order_takes_good_headers(conn):
    assert not rejects(conn, *po(conn))
    assert not rejects(conn, *po(conn, po_number="SC-014", po_type="Subcontract", retainage_pct=10.0))
    assert not rejects(conn, *po(conn, po_number="1043", status="Sent", sent_method="Email", sent_at=AT, sent_by=1))
    assert not rejects(conn, *po(conn, po_number="1044", status="Closed", closed_at=AT, close_reason_code="Other",
                                 close_reason_text="Job cancelled by the owner"))


def po_line(conn, po_id, **values):
    next_code = f"MAT-{200 + conn.execute('SELECT COUNT(*) FROM material_code').fetchone()[0]}"
    row = {"po_id": po_id, "line_no": 1, "line_type": "Item", "material_id": material_code(conn, next_code), "quantity": 1000,
           "unit_id": unit(conn), "unit_cost_hundredth_cents": 3850, "amount_cents": 38500,
           "cost_code_id": cost_code(conn, f"26-{conn.execute('SELECT COUNT(*) FROM cost_code').fetchone()[0]:03d}"),
           "match_type": "Three-way"}
    row.update(values)
    return insert_sql("purchase_order_line", **row)


def test_a_po_line_unit_cost_has_four_decimals(conn):
    po_id = conn.execute(*po(conn)).lastrowid
    line_id = conn.execute(*po_line(conn, po_id)).lastrowid  # 1,000 ft of wire at $0.3850 = $385.00
    assert conn.execute("SELECT unit_cost_hundredth_cents, amount_cents FROM purchase_order_line WHERE po_line_id = ?",
                        (line_id,)).fetchone()[:] == (3850, 38500)
    assert "unit_cost_cents" not in set(columns(conn, "purchase_order_line"))


@pytest.mark.parametrize("values", [{"unit_cost_hundredth_cents": 38.5}, {"unit_cost_hundredth_cents": -1},
                                    {"amount_cents": 385.5}, {"material_id": None}, {"cost_code_id": None},
                                    {"match_type": "One-way"}, {"line_type": "Freight"}, {"line_no": 0}])
def test_a_po_line_refuses_bad_values(conn, values):
    po_id = conn.execute(*po(conn)).lastrowid
    assert rejects(conn, *po_line(conn, po_id, **values))


def test_a_subcontract_line_has_no_material_code(conn):
    po_id = conn.execute(*po(conn, po_number="SC-014", po_type="Subcontract")).lastrowid
    assert not rejects(conn, *po_line(conn, po_id, line_type="Subcontract work", material_id=None,
                                      match_type="Two-way", scheduled_value_cents=2400000))
    assert rejects(conn, *po_line(conn, po_id, line_no=2, line_type="Subcontract work", match_type="Two-way"))


def test_a_line_number_is_used_once_per_po(conn):
    po_id = conn.execute(*po(conn)).lastrowid
    conn.execute(*po_line(conn, po_id))
    assert rejects(conn, *po_line(conn, po_id))


def receipt(conn, po_id, **values):
    row = {"po_id": po_id, "kind": "Warehouse", "received_on": "2026-03-20", "receipt_no": "GR-1"}
    row.update(values)
    return insert_sql("goods_receipt", **row)


def test_a_receipt_line_carries_the_po_unit_cost_to_four_decimals(conn):
    po_id = conn.execute(*po(conn)).lastrowid
    po_line_id = conn.execute(*po_line(conn, po_id)).lastrowid
    receipt_id = conn.execute(*receipt(conn, po_id)).lastrowid
    line_id = insert(conn, "goods_receipt_line", receipt_id=receipt_id, po_line_id=po_line_id, quantity=250,
                     unit_cost_hundredth_cents=3850, amount_cents=9625)  # 250 ft at $0.3850 = $96.25
    assert conn.execute("SELECT unit_cost_hundredth_cents, amount_cents FROM goods_receipt_line "
                        "WHERE receipt_line_id = ?", (line_id,)).fetchone()[:] == (3850, 9625)
    for column, value in (("unit_cost_hundredth_cents", 38.5), ("amount_cents", 96.25), ("quantity", 0)):
        row = {"receipt_id": receipt_id, "po_line_id": po_line_id, "quantity": 1, "unit_cost_hundredth_cents": 1,
               "amount_cents": 1, column: value}
        assert rejects(conn, *insert_sql("goods_receipt_line", **row)), column


def test_a_job_site_receipt_names_its_job_and_a_receipt_posts_once(conn):
    po_id = conn.execute(*po(conn)).lastrowid
    assert rejects(conn, *receipt(conn, po_id, kind="Job site"))
    assert rejects(conn, *receipt(conn, po_id, kind="Truck"))
    assert rejects(conn, *receipt(conn, po_id, status="Draft"))
    conn.execute(*receipt(conn, po_id, operation_id="op-1"))
    assert rejects(conn, *receipt(conn, po_id, receipt_no="GR-2", operation_id="op-1"))  # a retry is one receipt


NEW_TABLES = {"unit_of_measure": ALL, "material_code": ALL, "purchase_order": ALL, "purchase_order_line": ALL,
              "goods_receipt": ALL, "goods_receipt_line": ALL}


def test_every_new_table_is_audited(conn):
    assert missing_audit(conn, NEW_TABLES) == []
