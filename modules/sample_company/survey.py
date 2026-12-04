"""Per record type: does a service on main build it? (yes / partly / no) and, for a "no", what it waits for.

The builder builds only the "yes" and "partly" types. Each later sub-phase moves rows from "no" to "yes"
(sample company spec section 6). A test keeps this table and the extracted record types in step.
"""

YES, PARTLY, NO = "yes", "partly", "no"

# record type (the data file's name) -> (status, what is built or what is missing, the service it waits for)
SURVEY = {
    "companies": (YES, "the three companies, WSB with WSB-AZ and WEQ under it (companies.create_company)", None),
    "people": (PARTLY, "users, roles and company access (users, role_templates). Sign-in is not switched off by a "
                       "flag: each user gets a random password nobody is told (no service makes a password-less user)",
                "a sign-in-off flag on app_user (schema replan 2.9)"),
    "ledger_people": (YES, "named by people", None),
    "accounts": (YES, "the chart, given to create_company as the chart CSV, with the six required system roles and "
                      "Opening balance equity added (builder_supplements.json)", None),
    "opening_balances": (NO, "", "typed opening balances with open items: the opening-balances service (3.4, 3.5, 3.6)"),
    "journal_entries": (PARTLY, "the manual entries (Manual, Adjustment, Depreciation, Loan: 9 of 32), posted by "
                                "the person named in the mockup", "invoice, bill, payment, deposit, import and void "
                                "entries wait for the invoices (3.6), bills (3.5), payments, bank import (3.7) and "
                                "payroll import (3.4) services"),
    "periods": (PARTLY, "the periods the mockup shows closed, closed through periods.close_period",
                "the Oct and Nov periods stay open as in the mockup"),
    "customers": (PARTLY, "name, email, phone and billing address; the code is assigned by the service",
                  "terms, credit limit, tax exemption, contacts, notes: the customer record service (3.3)"),
    "customer_invoices": (NO, "", "the invoice service (3.6)"),
    "vendors": (PARTLY, "the name; the code is assigned by the service",
                "terms, default account, 1099, insurance, pays-by (the bank-details checkbox): the vendor record "
                "service (3.3)"),
    "payment_terms": (NO, "", "the payment terms service (3.3)"),
    "jobs": (NO, "", "the minimal job record service (3.3); until then job codes ride on each line's reference"),
    "items": (NO, "", "the items and units service (3.3)"),
    "units": (NO, "", "the items and units service (3.3)"),
    "cost_codes": (NO, "", "the cost code service (3.3)"),
    "dimensions": (NO, "", "the dimensions service (3.3)"),
}
