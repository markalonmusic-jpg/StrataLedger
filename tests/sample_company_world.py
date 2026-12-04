"""Builds the sample companies into a temp folder for the tests (a Master and a session, then the builder)."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import date

import pytest

import config
import modules.database as database
from modules.sample_company import builder, data_files
from modules.services import accounts, auth, companies, keys, ledger
from tests.ledger_helpers import TEST_CHAIN_KEY

MASTER_USER = "samplemaster"
MASTER_PASSWORD = "a master passphrase for the tests"


class Built:
    def __init__(self, folder, as_of, result, master_session):
        self.folder, self.as_of, self.result, self.master_session = folder, as_of, result, master_session
        self.master_path = os.path.join(folder, "system_master.db")

    def company_path(self, mock_code):
        return os.path.join(self.folder, "Companies", self.result.companies[mock_code]["company_code"] + ".db")

    def rows(self, mock_code, sql, params=()):
        conn = sqlite3.connect(self.company_path(mock_code))
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()

    def master_rows(self, sql, params=()):
        conn = sqlite3.connect(self.master_path)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params)]
        finally:
            conn.close()


@contextmanager
def point_services_at(folder):
    patch = pytest.MonkeyPatch()
    patch.setattr(config, "DATA_DIR", str(folder))
    patch.setattr(config, "BASE_PROJECT_DIR", str(folder))
    patch.setattr(keys, "_provider", keys.FixedKeyProvider(TEST_CHAIN_KEY))
    try:
        yield
    finally:
        patch.undo()


def build_into(folder, as_of):
    """A fresh Master in `folder`, then the whole sample build as of `as_of`. Leaves the services pointed away again."""
    os.makedirs(os.path.join(folder, "Companies"), exist_ok=True)
    master_path = os.path.join(folder, "system_master.db")
    with point_services_at(folder):
        database.ensure_master_database(master_path)
        auth.create_first_master(master_path, MASTER_USER, MASTER_PASSWORD, "Sample", "Master", "m@sample.invalid")
        session = auth.login(master_path, MASTER_USER, MASTER_PASSWORD)
        result = builder.build(as_of, session)
    return Built(str(folder), as_of, result, session)


def extracted(name):
    return data_files.load(name)


def manual_entries():
    return [e for e in extracted("journal_entries") if e["source"] in builder.MANUAL_SOURCES]


def book_balances(built, mock_code, through):
    """Each account's balance (debits minus credits, cents) in the built books through `through` (ISO date), read only
    through the ledger and accounts services as the Master. Posted entries only."""
    with point_services_at(built.folder):
        ctx = companies.open_company(built.master_session, built.result.companies[mock_code]["company_id"])
        code_of = {a["account_id"]: a["code"] for a in accounts.list_accounts(ctx)}
        balance = {}
        for entry in ledger.list_entries(ctx, state="posted"):
            if entry["entry_date"] <= through:
                for line in ledger.get_entry(ctx, entry["entry_id"])["lines"]:
                    code = code_of[line["account_id"]]
                    balance[code] = balance.get(code, 0) + line["debit_cents"] - line["credit_cents"]
    return balance
