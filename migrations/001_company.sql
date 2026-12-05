-- StrataLedger company baseline schema, version 1.
--
-- One baseline instead of a migration chain: nothing is released and no real
-- data exists. Until the first release, schema changes edit this file directly
-- and development databases are rebuilt from it with
-- scripts/create_fresh_databases.py (CLAUDE.md section 5). At the first
-- release this file is frozen; later changes are numbered 002 and up.
--
-- Generated from the migration chain that preceded it, kept in
-- archive/migrations_chain_v5/ (git tag schema-chain-v5). The reasons behind
-- the controls are in docs/controls_audit.md. The runner records a SHA-256 of
-- this file in each database and refuses to open a file built from different
-- text (modules/database.py).


-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------

CREATE TABLE account_type (

    type_id INTEGER PRIMARY KEY,

    name TEXT CHECK (name IN ('Asset', 'Liability', 'Equity', 'Revenue', 'Expense')),

    normal_balance TEXT CHECK (normal_balance IN ('D', 'C'))

);

CREATE TABLE cost_code (

    cost_code_id     INTEGER PRIMARY KEY AUTOINCREMENT,

    code             TEXT NOT NULL UNIQUE, -- e.g., "03-300" (Concrete), "06-100" (Carpentry)

    name             TEXT NOT NULL, 

    cost_type_label  TEXT NOT NULL, -- "Cement", "Lumber", "SaaS User Licensing"

    account_id       INTEGER, -- Parent General Ledger Account cross-reference link

    -- RP5: three levels (1 Division, 2 Code, 3 Sub-code). Level 1 has no parent; a deeper code's parent is one
    -- level up (trigger cost_code_parent_level_*). Postings go to active leaf codes (a service check).
    parent_id        INTEGER REFERENCES cost_code(cost_code_id),
    level            INTEGER NOT NULL DEFAULT 1 CHECK (level IN (1, 2, 3)),
    is_active        INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    CHECK ((level = 1) = (parent_id IS NULL))
);

CREATE TABLE dimension_type (

    dimension_type_id   INTEGER PRIMARY KEY AUTOINCREMENT,

    name                TEXT NOT NULL UNIQUE, -- e.g., "Profit Center"

    description         TEXT,

    created_at          DATETIME DEFAULT CURRENT_TIMESTAMP

);

CREATE TABLE dimension_value (
    dimension_value_id INTEGER PRIMARY KEY AUTOINCREMENT,
    dimension_type_id INTEGER NOT NULL REFERENCES dimension_type(dimension_type_id) ON DELETE CASCADE,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    parent_value_id INTEGER DEFAULT NULL,
    is_active INTEGER DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (parent_value_id) REFERENCES dimension_value(dimension_value_id) ON DELETE SET NULL,
    UNIQUE (dimension_value_id, dimension_type_id)
);

CREATE TABLE file_attachment (

    file_id          INTEGER PRIMARY KEY AUTOINCREMENT,

    file_name        TEXT NOT NULL,

    file_path        TEXT NOT NULL, -- Stored localized directory reference strings

    file_size_kb     INTEGER,

    target_type      TEXT CHECK (target_type IN ('Project_Evidence', 'Change_Evidence', 'Invoice_Source')),

    target_record_id INTEGER NOT NULL, 

    uploaded_at      DATETIME DEFAULT CURRENT_TIMESTAMP

);

CREATE TABLE import_mapping (

    mapping_id INTEGER PRIMARY KEY AUTOINCREMENT,

    source_id INTEGER REFERENCES import_source(source_id),

    external_kind TEXT CHECK (external_kind IN ('Category', 'Department', 'Job/Project', 'Employee', 'Vendor')),

    external_value TEXT,

    account_id INTEGER REFERENCES account(account_id),

    project_id INTEGER,

    cost_code_id INTEGER,

    contact_id INTEGER REFERENCES contact(contact_id)

);

CREATE TABLE import_source (

    source_id INTEGER PRIMARY KEY AUTOINCREMENT,

    name TEXT CHECK (name IN ('Gusto', 'Rippling', 'Ramp', 'Manual Upload')),

    source_type TEXT CHECK (source_type IN ('Payroll', 'Spend'))

);

CREATE TABLE invoice_line_dimension (
    line_id INTEGER NOT NULL REFERENCES invoice_line(line_id) ON DELETE CASCADE,
    dimension_type_id INTEGER NOT NULL,
    dimension_value_id INTEGER NOT NULL,
    PRIMARY KEY (line_id, dimension_type_id),
    FOREIGN KEY (dimension_value_id, dimension_type_id)
        REFERENCES dimension_value(dimension_value_id, dimension_type_id)
        ON DELETE RESTRICT
);

CREATE TABLE tax_rate (

    tax_rate_id INTEGER PRIMARY KEY AUTOINCREMENT,

    name TEXT NOT NULL,

    rate REAL NOT NULL,

    tax_account_id INTEGER REFERENCES account(account_id)

);

CREATE TABLE "audit_log" (

    log_id INTEGER PRIMARY KEY AUTOINCREMENT,

    logged_at DATETIME DEFAULT CURRENT_TIMESTAMP,

    user_id INTEGER,

    table_name TEXT NOT NULL,

    record_id INTEGER NOT NULL,

    action TEXT CHECK (action IN ('Insert', 'Update', 'Delete', 'Post', 'Approve', 'Void')),

    old_value TEXT,

    new_value TEXT,

    software_version_tag TEXT,

    terminal_id TEXT,

    -- Replan: why a change was made (filled through audit_context by a later step; H4).
    reason TEXT,
    -- "AI and vendor enablers" (Area 18 section 1.2; owner 01:05): who wrote it, copied from audit_context.
    origin TEXT CHECK (origin IS NULL OR origin IN ('Human', 'Agent', 'Import', 'System')),
    agent_run_id INTEGER,
    -- Owner 12/02 07:15: a row with origin 'Agent' carries its agent run id.
    CHECK (origin IS NOT 'Agent' OR agent_run_id IS NOT NULL)
);

CREATE TABLE "change_order_line" (

	co_line_id INTEGER PRIMARY KEY AUTOINCREMENT,

	co_id INTEGER REFERENCES change_order(co_id),

	cost_code_id INTEGER REFERENCES cost_code(cost_code_id),

	sov_line_id INTEGER REFERENCES contract_line(sov_line_id),

	description TEXT,

	revenue_change_cents INTEGER,

	cost_change_cents INTEGER,
    CHECK (revenue_change_cents IS NULL OR typeof(revenue_change_cents) = 'integer'),
    CHECK (cost_change_cents IS NULL OR typeof(cost_change_cents) = 'integer')
);

CREATE TABLE "contract_line" (

	sov_line_id INTEGER PRIMARY KEY AUTOINCREMENT,

	contract_id INTEGER REFERENCES contract(contract_id),

	line_number TEXT,

	description TEXT,

	cost_code_id INTEGER REFERENCES cost_code(cost_code_id),

	scheduled_value_cents INTEGER,

	sort_order INTEGER,

	change_order_id INTEGER,
    CHECK (scheduled_value_cents IS NULL OR typeof(scheduled_value_cents) = 'integer')
);

CREATE TABLE "estimate" (

    estimate_id           INTEGER PRIMARY KEY AUTOINCREMENT,

    estimate_number       TEXT NOT NULL UNIQUE, -- e.g., "EST-2026-001"

    name                  TEXT NOT NULL,

    contact_id            INTEGER NOT NULL REFERENCES contact(contact_id),

    assigned_pm_id        INTEGER, 

    total_cost_cents      INTEGER DEFAULT 0,

    total_price_cents     INTEGER DEFAULT 0,

    status                TEXT CHECK (status IN ('Draft', 'Submitted', 'Approved', 'Won', 'Lost')) DEFAULT 'Draft',

    created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
    CHECK (total_cost_cents IS NULL OR typeof(total_cost_cents) = 'integer'),
    CHECK (total_price_cents IS NULL OR typeof(total_price_cents) = 'integer')
);

CREATE TABLE "estimate_line" (

    line_id                       INTEGER PRIMARY KEY AUTOINCREMENT,

    estimate_id                   INTEGER NOT NULL REFERENCES estimate(estimate_id) ON DELETE CASCADE,

    cost_code_id                  INTEGER NOT NULL REFERENCES cost_code(cost_code_id),

    quantity                      REAL NOT NULL CHECK (quantity > 0),

    unit_of_measure               TEXT NOT NULL, -- "Bags", "Board Feet", etc.

    estimated_unit_cost_cents     INTEGER NOT NULL, 

    estimated_extended_cost_cents INTEGER NOT NULL, 

    price_to_customer_cents       INTEGER NOT NULL,
    CHECK (typeof(estimated_unit_cost_cents) = 'integer'),
    CHECK (typeof(estimated_extended_cost_cents) = 'integer'),
    CHECK (typeof(price_to_customer_cents) = 'integer')
);

CREATE TABLE "project" (

    project_id            INTEGER PRIMARY KEY AUTOINCREMENT,

    project_number        TEXT NOT NULL UNIQUE, -- e.g., "PRJ-2026-104"

    name                  TEXT NOT NULL,

    contact_id            INTEGER NOT NULL REFERENCES contact(contact_id),

    source_estimate_id    INTEGER REFERENCES estimate(estimate_id),

    assigned_pm_id        INTEGER NOT NULL, 

    original_budget_cents INTEGER DEFAULT 0,

    revised_budget_cents  INTEGER DEFAULT 0, -- Forked dynamically via change logs

    status                TEXT CHECK (status IN ('Mobilization', 'In Progress', 'Suspended', 'Completed', 'Closed Out')) DEFAULT 'Mobilization',

    created_at            DATETIME DEFAULT CURRENT_TIMESTAMP,
    -- RP4: the job's service type and current stage (replace the planned pipeline_stage).
    service_type_id       INTEGER REFERENCES service_type(service_type_id),
    service_stage_id      INTEGER REFERENCES service_stage(stage_id),
    CHECK (original_budget_cents IS NULL OR typeof(original_budget_cents) = 'integer'),
    CHECK (revised_budget_cents IS NULL OR typeof(revised_budget_cents) = 'integer')
);

CREATE TABLE "project_budget" (

	budget_id INTEGER PRIMARY KEY AUTOINCREMENT,

	project_id INTEGER REFERENCES project(project_id),

	cost_code_id INTEGER REFERENCES cost_code(cost_code_id),

	estimate_line_id INTEGER REFERENCES estimate_line(line_id),

	co_line_id INTEGER REFERENCES change_order_line(co_line_id),

	budget_cents INTEGER NOT NULL,
    CHECK (typeof(budget_cents) = 'integer')
);

CREATE TABLE "staged_line" (

    stage_line_id INTEGER PRIMARY KEY AUTOINCREMENT,

    stage_id INTEGER REFERENCES staged_transaction(stage_id),

    account_id INTEGER REFERENCES account(account_id),

    project_id INTEGER,

    cost_code_id INTEGER,

    amount_cents INTEGER,

    memo TEXT,
    -- G3 (owner 2026-12-02 17:58): 'Agent' marks a row the assistant made; only the Agent writer sets it.
    origin TEXT NOT NULL DEFAULT 'Human' CHECK (origin IN ('Human', 'Agent', 'Import', 'System')),
    CHECK (amount_cents IS NULL OR typeof(amount_cents) = 'integer')
);

CREATE TABLE "payment_allocation" (
    allocation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    payment_id INTEGER REFERENCES payment(payment_id),
    invoice_id INTEGER REFERENCES invoice(invoice_id),
    deferral_id INTEGER,
    amount_applied_cents INTEGER NOT NULL,
    -- Step 7 (B4, B6, CB1, RP11): the date applied (cash basis and the closed-period check use it), the credit memo
    -- applied as the source instead of a payment, who applied it, and the one-time release when the source is voided.
    applied_date TEXT NOT NULL CHECK (applied_date IS date(applied_date)),
    credit_memo_id INTEGER REFERENCES invoice(invoice_id),
    created_by INTEGER,
    created_at TEXT,
    released_at TEXT,
    released_by INTEGER,
    release_reason TEXT,
    -- R58: the zero-net application entry posted when this allocation applied an already-posted payment or credit
    -- memo; a release posts its opposite. NULL for an allocation made while the source was a draft.
    application_entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    CHECK (typeof(amount_applied_cents) = 'integer'),
    CONSTRAINT allocation_amount_positive CHECK (amount_applied_cents > 0),
    -- 2.5: an allocation names exactly one document, an invoice or a deferral.
    CONSTRAINT allocation_one_target CHECK ((invoice_id IS NULL) <> (deferral_id IS NULL)),
    -- Step 7: exactly one source, a payment or a credit memo.
    CONSTRAINT allocation_one_source CHECK ((payment_id IS NULL) <> (credit_memo_id IS NULL)),
    CONSTRAINT allocation_release_complete CHECK (
        (released_at IS NULL) = (released_by IS NULL) AND (released_at IS NULL) = (release_reason IS NULL))
);

-- Who is writing. One row; the service layer sets it inside each write
-- transaction (modules/services/tx.py) and clears it before commit. The audit
-- triggers read it, so every audit row names the user. The row cannot be
-- deleted, so audit rows are always written.

CREATE TABLE audit_context (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    user_id INTEGER,
    terminal_id TEXT,
    software_version_tag TEXT,
    set_at DATETIME,
    -- Set by tx.py for a write to the company file (H4); the audit triggers copy them.
    origin TEXT CHECK (origin IS NULL OR origin IN ('Human', 'Agent', 'Import', 'System')),
    agent_run_id INTEGER,
    -- Owner 12/02 07:15: a row with origin 'Agent' carries its agent run id.
    CHECK (origin IS NOT 'Agent' OR agent_run_id IS NOT NULL)
);

CREATE TABLE invoice_series (
    series_id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_type TEXT NOT NULL CHECK (document_type IN ('Invoice', 'Credit Memo')),
    prefix TEXT NOT NULL,
    last_number INTEGER NOT NULL DEFAULT 0 CHECK (typeof(last_number) = 'integer' AND last_number >= 0),
    registered_from INTEGER CHECK (registered_from IS NULL OR registered_from > 0),
    registered_to INTEGER,
    authority_ref TEXT,
    valid_until TEXT CHECK (valid_until IS date(valid_until)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    CHECK ((registered_from IS NULL) = (registered_to IS NULL)),
    CHECK (registered_from IS NULL OR registered_from <= registered_to),
    CHECK (registered_to IS NULL OR last_number <= registered_to),
    CHECK (registered_from IS NULL OR last_number >= registered_from - 1)
);

CREATE TABLE entry_number_sequence (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_number INTEGER NOT NULL DEFAULT 0 CHECK (typeof(last_number) = 'integer' AND last_number >= 0)
);

CREATE TABLE company_addon (
    addon_key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    enabled_at DATETIME,
    enabled_by INTEGER,
    addon_version TEXT
);

-- HA6: each applied add-on migration file's SHA-256 (line endings ignored), checked like the baseline's hash.
CREATE TABLE addon_schema_version (
    addon_key TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    PRIMARY KEY (addon_key, version)
);

CREATE TABLE "fiscal_period" (
    period_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    start_date TEXT NOT NULL CHECK (start_date IS date(start_date)),
    end_date TEXT NOT NULL CHECK (end_date IS date(end_date)),
    is_closed INTEGER NOT NULL DEFAULT 0 CHECK (is_closed IN (0, 1)),
    closed_at DATETIME,
    closed_by INTEGER,
    -- 2.4b: the fiscal year, the period number (1-12 months, 13 audit and 14 tax adjustments, A1, S4)
    fiscal_year_id INTEGER REFERENCES fiscal_year(year_id),
    period_number INTEGER CHECK (period_number IS NULL OR period_number BETWEEN 1 AND 14),
    is_adjustment_period INTEGER NOT NULL DEFAULT 0 CHECK (is_adjustment_period IN (0, 1)),
    -- Area 13 (rule g4): the close and reopen buttons send the version they saw.
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (start_date <= end_date),
    CHECK ((is_adjustment_period = 1) = (COALESCE(period_number, 0) >= 13)),
    UNIQUE (fiscal_year_id, period_number)
);

-- 2.4b: fiscal years, named by the calendar year they end in (S2: Jul 2026 - Jun 2027 = FY2027).
-- Year-end locks the year; there are no closing entries (B1).
CREATE TABLE fiscal_year (
    year_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE CHECK (name GLOB 'FY[0-9][0-9][0-9][0-9]'),
    start_date TEXT NOT NULL UNIQUE CHECK (start_date IS date(start_date)),
    end_date TEXT NOT NULL UNIQUE CHECK (end_date IS date(end_date)),
    is_year_closed INTEGER NOT NULL DEFAULT 0 CHECK (is_year_closed IN (0, 1)),
    closed_at TEXT,
    closed_by INTEGER,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (start_date < end_date),
    CHECK (is_year_closed = 0 OR (closed_at IS NOT NULL AND closed_by IS NOT NULL))
);

-- Every close and reopen of a period or a year (L7). Append-only.
CREATE TABLE period_status_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_id INTEGER REFERENCES fiscal_period(period_id),
    year_id INTEGER REFERENCES fiscal_year(year_id),
    action TEXT NOT NULL CHECK (action IN ('Close', 'Reopen', 'Year close', 'Year reopen', 'Special cutoff')),
    via TEXT NOT NULL CHECK (via IN ('Period close', 'Books closed through', 'Year close', 'Year reopen', 'Special cutoff')),
    reason TEXT,
    user_id INTEGER NOT NULL,
    acted_at TEXT NOT NULL,
    -- Area 13 (owner 2:05 AM, close audit): a Special cutoff closes through an exact date inside a month. The event
    -- is linked to the period that contains the date. The reason id points at the Reasons list (kind
    -- 'Special cutoff', area 18); its label is stored as it read at the time. The list's table is not in the
    -- baseline yet, so cutoff_reason_id has no foreign key until area 18 lands.
    cutoff_date TEXT CHECK (cutoff_date IS date(cutoff_date)),
    cutoff_reason_id INTEGER,
    cutoff_reason_label TEXT,
    cutoff_note TEXT,
    CHECK (period_id IS NOT NULL OR year_id IS NOT NULL),
    CHECK (action NOT IN ('Reopen', 'Year reopen') OR (reason IS NOT NULL AND length(trim(reason)) > 0)),
    CHECK ((action = 'Special cutoff') = (via = 'Special cutoff')),
    CHECK (action <> 'Special cutoff' OR (period_id IS NOT NULL AND cutoff_date IS NOT NULL
        AND cutoff_reason_id IS NOT NULL AND length(trim(COALESCE(cutoff_reason_label, ''))) > 0
        AND length(trim(COALESCE(cutoff_note, ''))) > 0)),
    CHECK (action = 'Special cutoff' OR (cutoff_date IS NULL AND cutoff_reason_id IS NULL
        AND cutoff_reason_label IS NULL AND cutoff_note IS NULL))
);

-- Area 13 (section 1.3): the areas a period can be locked by, one seeded row each. A new area is a seed row, not a
-- CHECK edit. Which document or action belongs to which area is a service registry (period_locks.py), not a column.
CREATE TABLE lock_area (
    area_code TEXT PRIMARY KEY CHECK (length(trim(area_code)) > 0),
    label TEXT NOT NULL UNIQUE CHECK (length(trim(label)) > 0),
    sort_order INTEGER NOT NULL
);

INSERT INTO lock_area (area_code, label, sort_order) VALUES
    ('billing', 'Billing', 1),
    ('invoices_credit_memos', 'Invoices and credit memos', 2),
    ('payments_received', 'Payments received', 3),
    ('bills_vendor_credits', 'Bills and vendor credits', 4),
    ('bill_payments', 'Bill payments', 5),
    ('payroll', 'Payroll', 6),
    ('inventory_receipts', 'Inventory and receipts', 7),
    ('fixed_assets_depreciation', 'Fixed assets and depreciation', 8),
    ('loans', 'Loans', 9),
    ('journal_entries', 'Journal entries', 10),
    ('bank_and_card', 'Bank and card', 11);

-- Area 13 (section 2.4): the steps of the close checklist. The six seeded steps are system steps.
CREATE TABLE close_step (
    step_code TEXT PRIMARY KEY CHECK (length(trim(step_code)) > 0),
    name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0),
    sort_order INTEGER NOT NULL,
    is_system INTEGER NOT NULL CHECK (is_system IN (0, 1)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

INSERT INTO close_step (step_code, name, sort_order, is_system) VALUES
    ('costs', 'Costs', 1, 1),
    ('pm_estimates', 'PM estimates to complete', 2, 1),
    ('wip', 'WIP', 3, 1),
    ('reconciliations', 'Reconciliations', 4, 1),
    ('review', 'Review', 5, 1),
    ('close', 'Close', 6, 1);

-- Period-close checks (L2): each is a warning by default and can be made a hard block in Controls.
-- Area 13: the system-check registry. The code list grows only with built checks (clearing_open_items ships now;
-- period_balance_tie_out ships with ledger_period_balance). Others are added with their service.
CREATE TABLE period_close_check (
    check_code TEXT PRIMARY KEY CHECK (check_code IN ('draft_entries', 'earlier_period_open', 'pending_approvals', 'control_overrides', 'ledger_integrity', 'clearing_open_items', 'period_balance_tie_out')),
    mode TEXT NOT NULL DEFAULT 'warn' CHECK (mode IN ('warn', 'block')),
    step_code TEXT NOT NULL REFERENCES close_step(step_code),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

-- Area 13 (section 2.4): the company's checklist template, copied to each period at its start.
CREATE TABLE close_task_template (
    template_task_id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('System', 'Custom')),
    check_code TEXT REFERENCES period_close_check(check_code),
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
    step_code TEXT NOT NULL REFERENCES close_step(step_code),
    owner_user_id INTEGER,
    owner_role_code TEXT REFERENCES role(role_code),
    due_type TEXT CHECK (due_type IS NULL OR due_type IN ('business_day', 'fixed_day')),
    due_n INTEGER,
    how_to TEXT CHECK (how_to IS NULL OR length(how_to) <= 4000),
    needs_attachment INTEGER NOT NULL DEFAULT 0 CHECK (needs_attachment IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((kind = 'System') = (check_code IS NOT NULL)),
    CHECK (owner_user_id IS NULL OR owner_role_code IS NULL),
    CHECK ((due_type IS NULL) = (due_n IS NULL)),
    CHECK (due_type IS NULL OR (due_type = 'business_day' AND due_n BETWEEN 1 AND 23)
           OR (due_type = 'fixed_day' AND due_n BETWEEN 1 AND 31)),
    CHECK (needs_attachment = 0 OR kind = 'Custom')
);

CREATE UNIQUE INDEX close_task_template_check_unique ON close_task_template (check_code) WHERE check_code IS NOT NULL;

-- Edges of the template graph. Built-in edges cannot be removed and cycles are refused, both by the service (Q12 B).
CREATE TABLE close_task_template_dependency (
    task_id INTEGER NOT NULL REFERENCES close_task_template(template_task_id),
    depends_on_task_id INTEGER NOT NULL REFERENCES close_task_template(template_task_id),
    is_builtin INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0, 1)),
    PRIMARY KEY (task_id, depends_on_task_id),
    CHECK (task_id <> depends_on_task_id)
);

CREATE TABLE "journal_entry" (
    entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_date TEXT NOT NULL CHECK (entry_date IS date(entry_date)),
    period_id INTEGER NOT NULL REFERENCES fiscal_period(period_id),
    reference TEXT,
    description TEXT,
    source TEXT CHECK (source IN ('Manual', 'Invoice', 'Bill', 'Payment', 'Adjustment', 'Payroll', 'Import', 'Deferral', 'Completion', 'Conversion', 'Deposit', 'Transfer', 'Reconciliation adjustment')),
    is_posted INTEGER NOT NULL DEFAULT 0 CHECK (is_posted IN (0, 1)),
    is_void INTEGER NOT NULL DEFAULT 0 CHECK (is_void IN (0, 1)),
    reverses_entry_id INTEGER REFERENCES journal_entry(entry_id),
    created_by INTEGER,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    reversal_reason TEXT CHECK (reversal_reason IN ('Void', 'Accrual reversal', 'Correction')),
    entry_number INTEGER UNIQUE CHECK (entry_number IS NULL OR entry_number > 0),
    posted_by INTEGER,
    posted_at DATETIME,
    approved_by INTEGER,
    approved_at DATETIME,
    -- Area 12 (owner 2026-12-01 01:05): 'Rule' is an entry a bank rule posted by itself (rules-based posting).
    origin TEXT NOT NULL DEFAULT 'Human' CHECK (origin IN ('Human', 'Agent', 'Import', 'System', 'Rule')),
    -- Area 13 (owner 2026-12-01 01:20): the area a period lock is checked against. Set by the service that
    -- makes the entry (a reversal copies its original's); a post with no area is refused.
    lock_area_code TEXT REFERENCES lock_area(area_code),
    -- 2.5 (L5): the date the system posts this entry's Accrual reversal; never on a reversal itself.
    auto_reverse_date TEXT CHECK (auto_reverse_date IS date(auto_reverse_date) AND auto_reverse_date > entry_date),
    -- 2.5: why a Void or Correction was posted (reversal_reason is only the category).
    reversal_note TEXT,
    -- 2.5 step 1b: the tamper-evident chain (docs/audit_readiness_design.md section 2). Set only when posting,
    -- computed by the service; the schema checks shape and locks it, never the HMAC or the previous link.
    chain_version INTEGER CHECK (chain_version IS NULL OR chain_version = 1),
    chain_key_id INTEGER REFERENCES ledger_chain_key(key_id),
    chain_prev_hash TEXT CHECK (chain_prev_hash IS NULL OR (length(chain_prev_hash) = 64 AND chain_prev_hash NOT GLOB '*[^0-9a-f]*')),
    chain_hash TEXT CHECK (chain_hash IS NULL OR (length(chain_hash) = 64 AND chain_hash NOT GLOB '*[^0-9a-f]*')),
    CHECK (is_posted = 1 OR (chain_version IS NULL AND chain_key_id IS NULL AND chain_prev_hash IS NULL
                             AND chain_hash IS NULL)),
    CHECK (is_posted = 0 OR (chain_version IS NOT NULL AND chain_key_id IS NOT NULL AND chain_prev_hash IS NOT NULL
                             AND chain_hash IS NOT NULL)),
    CHECK ((reverses_entry_id IS NULL) = (reversal_reason IS NULL)),
    CHECK (auto_reverse_date IS NULL OR reverses_entry_id IS NULL),
    CHECK (reversal_note IS NULL OR reverses_entry_id IS NOT NULL),
    CHECK (reversal_reason IS NULL OR reversal_reason = 'Accrual reversal'
           OR length(trim(COALESCE(reversal_note, ''))) > 0),
    CHECK (is_posted = 1 OR entry_number IS NULL),
    CHECK ((approved_by IS NULL) = (approved_at IS NULL))
);

CREATE TABLE "journal_line" (
    line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER NOT NULL REFERENCES journal_entry(entry_id),
    account_id INTEGER NOT NULL REFERENCES account(account_id),
    debit_cents INTEGER DEFAULT 0 CHECK (debit_cents >= 0),
    credit_cents INTEGER DEFAULT 0 CHECK (credit_cents >= 0),
    memo TEXT,
    contact_id INTEGER REFERENCES contact(contact_id),
    project_id INTEGER REFERENCES project(project_id),
    cost_code_id INTEGER REFERENCES cost_code(cost_code_id),
    deferral_id INTEGER REFERENCES deferral(deferral_id),
    batch_id INTEGER REFERENCES import_batch(batch_id),
    is_retainage_line INTEGER DEFAULT 0 CHECK (is_retainage_line IN (0, 1)),
    external_ref TEXT,
    -- 2.5 (A5): a manual line to a controlled account, allowed by allow_manual_control_je and flagged for close review.
    is_control_override INTEGER NOT NULL DEFAULT 0 CHECK (is_control_override IN (0, 1)),
    -- 2.5 (L8): the one-cent balancing line of an imported or converted entry.
    is_rounding_adjustment INTEGER NOT NULL DEFAULT 0 CHECK (is_rounding_adjustment IN (0, 1)),
    -- RP2: the entity the line belongs to (NULL = the file's own company) and its clearing group. Both are set
    -- at save or post time, frozen after posting (journal_line_lock_update_posted) and sealed by the chain.
    entity_id INTEGER REFERENCES company_entity(entity_id),
    clearing_id INTEGER,
    CHECK (debit_cents = 0 OR credit_cents = 0),
    CHECK (debit_cents IS NULL OR typeof(debit_cents) = 'integer'),
    CHECK (credit_cents IS NULL OR typeof(credit_cents) = 'integer')
);

-- 2.5 step 1b: chain keys. The key itself never lives in this file; only its fingerprint
-- (HMAC of a fixed label under the key, hex). One active key; a key is retired once and kept forever, because
-- the entries it sealed must stay verifiable.
CREATE TABLE ledger_chain_key (
    key_id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE CHECK (length(fingerprint) = 64 AND fingerprint NOT GLOB '*[^0-9a-f]*'),
    created_at TEXT NOT NULL,
    created_by INTEGER,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    retired_at TEXT,
    retire_reason TEXT CHECK (retire_reason IN ('Rotation', 'Key lost', 'Compromised')),
    CHECK ((is_active = 1) = (retired_at IS NULL)),
    CHECK ((retired_at IS NULL) = (retire_reason IS NULL))
);

-- 2.5 step 1b: checkpoints of the chain head (verification results, close, export, backup, restore, rotation).
-- Append-only; `mac` is an HMAC over the row so a forged "verified through N" marker is detected.
-- Step 1d (KS12): a 'Key lost' checkpoint, result 'Unverified', starts a new key epoch. It records the last entry
-- sealed with the lost key (through_entry_number, its stored hash as is), is signed by the new key (key_id) and
-- names the key retired as lost (ref_type 'ledger_chain_key', ref_id). Entries up to it cannot be verified.
CREATE TABLE ledger_checkpoint (
    checkpoint_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    created_by INTEGER,
    kind TEXT NOT NULL CHECK (kind IN ('Verify', 'Period close', 'Year close', 'Report export', 'Backup', 'Restore',
                                       'Key rotation', 'Manual', 'Key lost')),
    scope TEXT CHECK (scope IN ('Incremental', 'Full')),
    result TEXT NOT NULL CHECK (result IN ('OK', 'Broken', 'Unverified')),
    through_entry_number INTEGER NOT NULL
        CHECK (typeof(through_entry_number) = 'integer' AND through_entry_number >= 0),
    chain_hash TEXT CHECK (chain_hash IS NULL OR (length(chain_hash) = 64 AND chain_hash NOT GLOB '*[^0-9a-f]*')),
    first_broken_entry_number INTEGER,
    key_id INTEGER REFERENCES ledger_chain_key(key_id),
    ref_type TEXT,
    ref_id INTEGER,
    mac TEXT NOT NULL CHECK (length(mac) = 64 AND mac NOT GLOB '*[^0-9a-f]*'),
    CHECK ((kind = 'Verify') = (scope IS NOT NULL)),
    CHECK ((result = 'Broken') = (first_broken_entry_number IS NOT NULL)),
    CHECK ((through_entry_number = 0) = (chain_hash IS NULL)),
    CHECK ((kind = 'Key lost') = (result = 'Unverified')),
    CHECK (kind <> 'Key lost' OR (key_id IS NOT NULL AND ref_type IS NOT NULL AND ref_type = 'ledger_chain_key'
                                  AND ref_id IS NOT NULL))
);

CREATE TABLE journal_line_dimension (
    line_id INTEGER NOT NULL REFERENCES journal_line(line_id) ON DELETE CASCADE,
    dimension_type_id INTEGER NOT NULL,
    dimension_value_id INTEGER NOT NULL,
    PRIMARY KEY (line_id, dimension_type_id),
    FOREIGN KEY (dimension_value_id, dimension_type_id)
        REFERENCES dimension_value(dimension_value_id, dimension_type_id)
        ON DELETE RESTRICT
);

CREATE TABLE "account" (
    account_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    type_id INTEGER NOT NULL REFERENCES account_type(type_id),
    parent_id INTEGER REFERENCES account(account_id),
    is_postable INTEGER DEFAULT 1 CHECK (is_postable IN (0, 1)),
    is_active INTEGER DEFAULT 1 CHECK (is_active IN (0, 1)),
    is_deferral_account INTEGER DEFAULT 0 CHECK (is_deferral_account IN (0, 1)),
    control_type TEXT CHECK (control_type IN (
        'AR', 'AP', 'Retainage receivable', 'Retainage payable', 'Sales tax payable', 'Use tax payable',
        'Undeposited funds', 'GRNI', 'Inventory', 'Fixed assets', 'Loans',
        'Deferral', 'Over/under billing', 'Employee advance', 'Employee material advance')),
    -- 2.4: A3 (D or C; a contra account differs from its type) and 1.5 (tax-strategy accounts)
    subtype TEXT,
    normal_balance TEXT CHECK (normal_balance IS NULL OR normal_balance IN ('D', 'C')),
    is_tax_strategy_only INTEGER NOT NULL DEFAULT 0 CHECK (is_tax_strategy_only IN (0, 1)),
    -- RP2: the account keeps open items by clearing group (AR, AP, GRNI, clearing accounts).
    track_clearing_id INTEGER NOT NULL DEFAULT 0 CHECK (track_clearing_id IN (0, 1))
);

CREATE TABLE "invoice" (
    invoice_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_type TEXT NOT NULL CHECK (invoice_type IN ('Invoice', 'Bill', 'Credit Memo')),
    contact_id INTEGER REFERENCES contact(contact_id),
    project_id INTEGER REFERENCES project(project_id),
    subscription_id INTEGER REFERENCES subscription(subscription_id),
    invoice_number TEXT,
    issue_date TEXT NOT NULL CHECK (issue_date IS date(issue_date)),
    due_date TEXT NOT NULL CHECK (due_date IS date(due_date)),
    terms TEXT CHECK (terms IN ('Due on Receipt', 'Net 15', 'Net 30', 'Net 60')) DEFAULT 'Net 30',
    status TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN ('Draft', 'Sent', 'Paid', 'Void', 'Covered by advance', 'In pay run')),
    currency TEXT,
    exchange_rate REAL DEFAULT 1.0 CHECK (exchange_rate IS NULL OR exchange_rate = 1.0),
    subtotal_cents INTEGER DEFAULT 0,
    vatable_sales_cents INTEGER DEFAULT 0,
    vat_exempt_sales_cents INTEGER DEFAULT 0,
    zero_rated_sales_cents INTEGER DEFAULT 0,
    tax_cents INTEGER DEFAULT 0,
    cwt_rate REAL DEFAULT 0.0,
    cwt_amount_cents INTEGER DEFAULT 0,
    total_cents INTEGER DEFAULT 0,
    retainage_cents INTEGER DEFAULT 0,
    is_eis_transmitted INTEGER DEFAULT 0 CHECK (is_eis_transmitted IN (0, 1)),
    entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    batch_id INTEGER REFERENCES import_batch(batch_id),
    external_ref TEXT,
    ledger_side TEXT NOT NULL CHECK (ledger_side IN ('Sales', 'Purchase')),
    series_id INTEGER REFERENCES invoice_series(series_id),
    sequence_number INTEGER CHECK (sequence_number IS NULL OR sequence_number > 0),
    -- Decision 1.3: a bill's or vendor credit's internal voucher number (VCH-...), from voucher_sequence.
    voucher_number TEXT CHECK (voucher_number IS NULL OR (ledger_side = 'Purchase' AND voucher_number GLOB 'VCH-*')),
    -- Editable posted documents (docs/design.md section 4): the revision and the document it supersedes.
    revision_no INTEGER NOT NULL DEFAULT 1 CHECK (typeof(revision_no) = 'integer' AND revision_no >= 1),
    supersedes_id INTEGER REFERENCES invoice(invoice_id),
    sent_at TEXT,
    sent_to TEXT,
    void_reason TEXT,
    memo TEXT,
    is_opening INTEGER NOT NULL DEFAULT 0 CHECK (is_opening IN (0, 1)),
    payment_term_id INTEGER REFERENCES payment_term(term_id),
    UNIQUE (invoice_type, contact_id, invoice_number),
    UNIQUE (series_id, sequence_number),
    CHECK ((invoice_type = 'Invoice' AND ledger_side = 'Sales')
        OR (invoice_type = 'Bill' AND ledger_side = 'Purchase')
        OR invoice_type = 'Credit Memo'),
    CHECK (status <> 'Draft' OR sequence_number IS NULL),
    CHECK (ledger_side = 'Sales' OR (series_id IS NULL AND sequence_number IS NULL)),
    CHECK (subtotal_cents IS NULL OR typeof(subtotal_cents) = 'integer'),
    CHECK (vatable_sales_cents IS NULL OR typeof(vatable_sales_cents) = 'integer'),
    CHECK (vat_exempt_sales_cents IS NULL OR typeof(vat_exempt_sales_cents) = 'integer'),
    CHECK (zero_rated_sales_cents IS NULL OR typeof(zero_rated_sales_cents) = 'integer'),
    CHECK (tax_cents IS NULL OR typeof(tax_cents) = 'integer'),
    CHECK (cwt_amount_cents IS NULL OR typeof(cwt_amount_cents) = 'integer'),
    CHECK (total_cents IS NULL OR typeof(total_cents) = 'integer'),
    CHECK (retainage_cents IS NULL OR typeof(retainage_cents) = 'integer'),
    CONSTRAINT invoice_amounts_positive CHECK (
        subtotal_cents >= 0 AND vatable_sales_cents >= 0 AND vat_exempt_sales_cents >= 0
        AND zero_rated_sales_cents >= 0 AND tax_cents >= 0 AND cwt_amount_cents >= 0
        AND total_cents >= 0 AND retainage_cents >= 0
    )
);

CREATE TABLE "invoice_line" (
    line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER REFERENCES invoice(invoice_id) ON DELETE CASCADE,
    description TEXT,
    quantity REAL DEFAULT 1.0,
    -- Part 3 (owner 2026-12-01): to 4 decimals, in integer hundredths of a cent ($0.3850 = 3850).
    unit_price_hundredth_cents INTEGER DEFAULT 0,
    account_id INTEGER REFERENCES account(account_id),
    tax_rate_id INTEGER REFERENCES tax_rate(tax_rate_id),
    service_start_date TEXT CHECK (service_start_date IS date(service_start_date)),
    service_end_date TEXT CHECK (service_end_date IS date(service_end_date)),
    is_retainage_line INTEGER DEFAULT 0 CHECK (is_retainage_line IN (0, 1)),
    cost_code_id INTEGER REFERENCES cost_code(cost_code_id),
    department_tag TEXT DEFAULT NULL,
    sort_order INTEGER DEFAULT 0,
    CHECK (unit_price_hundredth_cents IS NULL OR typeof(unit_price_hundredth_cents) = 'integer'),
    CONSTRAINT invoice_line_amounts_positive CHECK (unit_price_hundredth_cents >= 0 AND quantity >= 0)
);

CREATE TABLE "payment" (
    payment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    direction TEXT CHECK (direction IN ('Received', 'Made')),
    contact_id INTEGER REFERENCES contact(contact_id),
    payment_date TEXT NOT NULL CHECK (payment_date IS date(payment_date)),
    amount_cents INTEGER NOT NULL,
    currency TEXT,
    exchange_rate REAL DEFAULT 1.0 CHECK (exchange_rate IS NULL OR exchange_rate = 1.0),
    method TEXT CHECK (method IN ('Cash', 'Check', 'Bank Transfer', 'GCash', 'Maya')),
    bank_account_id INTEGER REFERENCES account(account_id),
    entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    CHECK (typeof(amount_cents) = 'integer'),
    CONSTRAINT payment_amount_positive CHECK (amount_cents > 0)
);

CREATE TABLE "deferral_schedule_line" (
    schedule_id INTEGER PRIMARY KEY AUTOINCREMENT,
    deferral_id INTEGER REFERENCES deferral(deferral_id),
    period_id INTEGER REFERENCES fiscal_period(period_id),
    amort_date TEXT NOT NULL CHECK (amort_date IS date(amort_date)),
    amount_cents INTEGER NOT NULL,
    status TEXT CHECK (status IN ('Scheduled', 'Posted', 'Skipped')),
    entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    UNIQUE (deferral_id, period_id),
    CHECK (typeof(amount_cents) = 'integer')
);

CREATE TABLE "poc_snapshot" (
    poc_id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES project(project_id),
    period_id INTEGER REFERENCES fiscal_period(period_id),
    as_of_date TEXT NOT NULL CHECK (as_of_date IS date(as_of_date)),
    cost_to_date_cents INTEGER NOT NULL,
    excluded_cost_cents INTEGER NOT NULL,
    est_cost_to_complete_cents INTEGER NOT NULL,
    revised_contract_cents INTEGER NOT NULL,
    pct_complete REAL NOT NULL,
    earned_revenue_to_date_cents INTEGER NOT NULL,
    revenue_this_period_cents INTEGER NOT NULL,
    billed_to_date_cents INTEGER NOT NULL,
    over_under_billing_cents INTEGER NOT NULL,
    est_gross_profit_cents INTEGER NOT NULL,
    entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    UNIQUE (project_id, period_id),
    CHECK (typeof(cost_to_date_cents) = 'integer'),
    CHECK (typeof(excluded_cost_cents) = 'integer'),
    CHECK (typeof(est_cost_to_complete_cents) = 'integer'),
    CHECK (typeof(revised_contract_cents) = 'integer'),
    CHECK (typeof(earned_revenue_to_date_cents) = 'integer'),
    CHECK (typeof(revenue_this_period_cents) = 'integer'),
    CHECK (typeof(billed_to_date_cents) = 'integer'),
    CHECK (typeof(over_under_billing_cents) = 'integer'),
    CHECK (typeof(est_gross_profit_cents) = 'integer')
);

-- Area 12 section 3.3: a reconciliation has a state (the old is_complete is gone), a beginning balance and an
-- append-only event history (bank_reconciliation_event). One open reconciliation per account.
CREATE TABLE "bank_reconciliation" (
    recon_id INTEGER PRIMARY KEY AUTOINCREMENT,
    bank_account_id INTEGER NOT NULL REFERENCES bank_account(bank_account_id),
    beginning_balance_cents INTEGER NOT NULL CHECK (typeof(beginning_balance_cents) = 'integer'),
    statement_date TEXT NOT NULL CHECK (statement_date IS date(statement_date)),
    statement_balance_cents INTEGER NOT NULL CHECK (typeof(statement_balance_cents) = 'integer'),
    state TEXT NOT NULL DEFAULT 'In progress'
        CHECK (state IN ('In progress', 'Finished', 'Changed after finish', 'Reopened', 'Undone')),
    finished_by INTEGER,
    finished_at TEXT,
    changed_difference_cents INTEGER CHECK (changed_difference_cents IS NULL OR typeof(changed_difference_cents) = 'integer'),
    adjustment_entry_id INTEGER REFERENCES journal_entry(entry_id),
    statement_storage_key TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((finished_by IS NULL) = (finished_at IS NULL)),
    CHECK (state NOT IN ('Finished', 'Changed after finish') OR finished_at IS NOT NULL)
);

CREATE UNIQUE INDEX bank_reconciliation_one_open ON bank_reconciliation (bank_account_id) WHERE state = 'In progress';
CREATE UNIQUE INDEX bank_reconciliation_account_date ON bank_reconciliation (bank_account_id, statement_date)
    WHERE state <> 'Undone';

-- Area 12 section 3.3: history for the report, History and "changes since". Insert-only.
CREATE TABLE bank_reconciliation_event (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    recon_id INTEGER NOT NULL REFERENCES bank_reconciliation(recon_id),
    event TEXT NOT NULL CHECK (event IN ('Started', 'Finished', 'Changed', 'Reopened', 'Undone', 'Adjustment posted')),
    difference_cents INTEGER CHECK (difference_cents IS NULL OR typeof(difference_cents) = 'integer'),
    reason TEXT CHECK (reason IS NULL OR length(trim(reason)) BETWEEN 1 AND 1000),
    user_id INTEGER NOT NULL,
    acted_at TEXT NOT NULL,
    period_status_history_id INTEGER REFERENCES period_status_history(history_id),
    -- A history link never replaces the reason (owner 2026-12-01 13:50).
    CHECK (event NOT IN ('Changed', 'Reopened', 'Undone') OR reason IS NOT NULL)
);

CREATE TRIGGER bank_reconciliation_event_no_update
BEFORE UPDATE ON bank_reconciliation_event
BEGIN SELECT RAISE(ABORT, 'A reconciliation event is never changed'); END;
CREATE TRIGGER bank_reconciliation_event_no_delete
BEFORE DELETE ON bank_reconciliation_event
BEGIN SELECT RAISE(ABORT, 'A reconciliation event is never deleted'); END;

-- Area 12 section 3.3 (Q1 A): the bank's cleared state of a bank or card journal line, kept apart from
-- journal_line.clearing_id (open AR/AP items). Posted-line check and the one-live-match rule are service rules.
CREATE TABLE bank_line_clearing (
    journal_line_id INTEGER PRIMARY KEY REFERENCES journal_line(line_id),
    state TEXT NOT NULL CHECK (state IN ('Not cleared', 'Cleared', 'Reconciled')),
    cleared_date TEXT CHECK (cleared_date IS date(cleared_date)),
    cleared_via TEXT CHECK (cleared_via IS NULL OR cleared_via IN ('Feed match', 'Tick')),
    recon_id INTEGER REFERENCES bank_reconciliation(recon_id),
    changed_by INTEGER NOT NULL,
    changed_at TEXT NOT NULL,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((state = 'Not cleared') = (cleared_date IS NULL)),
    CHECK ((state = 'Reconciled') = (recon_id IS NOT NULL) OR state = 'Cleared')
);

CREATE INDEX idx_bank_line_clearing_recon_id ON bank_line_clearing (recon_id);
CREATE INDEX idx_bank_line_clearing_state ON bank_line_clearing (state);

CREATE TABLE "company_settings" (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    company_name TEXT NOT NULL,
    fiscal_year_start TEXT NOT NULL,
    base_currency TEXT NOT NULL DEFAULT 'USD',
    tax_id TEXT,
    branch_code TEXT DEFAULT '00000',
    tax_type TEXT,
    cas_permit_number TEXT,
    next_invoice_number INTEGER DEFAULT 1000,
    contract_revenue_acct_id INTEGER,
    contract_cost_acct_id INTEGER,
    underbilled_acct_id INTEGER,
    overbilled_acct_id INTEGER,
    payroll_clearing_acct_id INTEGER,
    manual_entry_approval INTEGER NOT NULL DEFAULT 0 CHECK (manual_entry_approval IN (0, 1)),
    manual_entry_approval_threshold_cents INTEGER CHECK (
        manual_entry_approval_threshold_cents IS NULL
        OR (typeof(manual_entry_approval_threshold_cents) = 'integer' AND manual_entry_approval_threshold_cents >= 0))
, require_separate_approver INTEGER NOT NULL DEFAULT 0
    CHECK (require_separate_approver IN (0, 1)),
    -- 2.4: setup facts, controls and the system account pointers (A6)
    country TEXT CHECK (country IS NULL OR country IN ('US', 'PH')),
    timezone TEXT,
    date_format TEXT NOT NULL DEFAULT 'MM/DD/YYYY' CHECK (date_format IN ('MM/DD/YYYY', 'DD/MM/YYYY', 'YYYY-MM-DD')),
    warn_future_days INTEGER NOT NULL DEFAULT 30 CHECK (warn_future_days >= 0),
    warn_past_days INTEGER NOT NULL DEFAULT 90 CHECK (warn_past_days >= 0),
    books_closed_through TEXT CHECK (books_closed_through IS date(books_closed_through)),
    allow_manual_control_je INTEGER NOT NULL DEFAULT 1 CHECK (allow_manual_control_je IN (0, 1)),
    adjustment_periods_enabled INTEGER NOT NULL DEFAULT 0 CHECK (adjustment_periods_enabled IN (0, 1)),
    first_fiscal_year INTEGER CHECK (first_fiscal_year IS NULL OR first_fiscal_year BETWEEN 1900 AND 2200),
    ar_acct_id INTEGER REFERENCES account(account_id),
    ap_acct_id INTEGER REFERENCES account(account_id),
    sales_tax_payable_acct_id INTEGER REFERENCES account(account_id),
    default_bank_acct_id INTEGER REFERENCES account(account_id),
    retained_earnings_acct_id INTEGER REFERENCES account(account_id),
    opening_balance_equity_acct_id INTEGER REFERENCES account(account_id),
    undeposited_funds_acct_id INTEGER REFERENCES account(account_id),
    retainage_receivable_acct_id INTEGER REFERENCES account(account_id),
    retainage_payable_acct_id INTEGER REFERENCES account(account_id),
    employee_advances_acct_id INTEGER REFERENCES account(account_id),
    prepaid_expenses_acct_id INTEGER REFERENCES account(account_id),
    grni_acct_id INTEGER REFERENCES account(account_id),
    credit_card_clearing_acct_id INTEGER REFERENCES account(account_id),
    use_tax_payable_acct_id INTEGER REFERENCES account(account_id),
    unearned_revenue_acct_id INTEGER REFERENCES account(account_id),
    customer_deposits_acct_id INTEGER REFERENCES account(account_id),
    equipment_recovery_acct_id INTEGER REFERENCES account(account_id),
    inventory_adjustments_acct_id INTEGER REFERENCES account(account_id),
    bank_charges_acct_id INTEGER REFERENCES account(account_id),
    interest_income_acct_id INTEGER REFERENCES account(account_id),
    gain_loss_disposal_acct_id INTEGER REFERENCES account(account_id),
    interest_expense_acct_id INTEGER REFERENCES account(account_id),
    rounding_variance_acct_id INTEGER REFERENCES account(account_id),
    -- Control (docs/design.md section 9): OFF lets a posted document be edited by reverse-and-repost.
    lock_documents_after_posting INTEGER NOT NULL DEFAULT 0 CHECK (lock_documents_after_posting IN (0, 1)),
    -- Area 13 (control, OFF): a close task waits for the tasks it depends on.
    tasks_wait_for_dependencies INTEGER NOT NULL DEFAULT 0 CHECK (tasks_wait_for_dependencies IN (0, 1)),
    -- Area 13: the business day the close should finish, and the work week (Monday first) the due dates use.
    close_target_bd INTEGER CHECK (close_target_bd IS NULL OR close_target_bd BETWEEN 1 AND 23),
    work_week TEXT NOT NULL DEFAULT '1111100' CHECK (length(work_week) = 7 AND work_week NOT GLOB '*[^01]*'),
    -- Area 12 (control, OFF; owner 2026-12-01 01:05): bank and card lines that match exactly, or that the company's
    -- own bank rules fully code, may post by themselves, per account, up to the account's limit.
    rules_based_posting INTEGER NOT NULL DEFAULT 0 CHECK (rules_based_posting IN (0, 1)),
    -- Area 12 (Q9 A): the optional suggested offset of a Reconciliation adjustment.
    reconciliation_discrepancies_acct_id INTEGER REFERENCES account(account_id));

CREATE TABLE "change_order" (
	co_id INTEGER PRIMARY KEY AUTOINCREMENT,
	project_id INTEGER REFERENCES project(project_id),
	contract_id INTEGER REFERENCES contract(contract_id),
	co_number TEXT NOT NULL,
	description TEXT,
	status TEXT CHECK (status IN ('Draft', 'Submitted', 'Approved', 'Rejected', 'Void')),
	submitted_date TEXT,
	approved_date TEXT,
	effective_date TEXT,
	approved_by_name TEXT,
	approval_ref TEXT,
	days_added INTEGER
    -- 004: ISO dates and 0/1 flags
    , CHECK (submitted_date IS date(submitted_date))
    , CHECK (approved_date IS date(approved_date))
    , CHECK (effective_date IS date(effective_date))
);

CREATE TABLE "contact" (
    contact_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name                 TEXT NOT NULL, 
    bir_registered_name  TEXT, 
    entity_type          TEXT CHECK (entity_type IN ('Individual/Single member LLC', 'Corp', 'LLC/LLP')),
    is_customer          INTEGER DEFAULT 0, 
    is_vendor            INTEGER DEFAULT 0, 
    is_employee          INTEGER DEFAULT 0,
    email                TEXT,
    phone                TEXT,
    address              TEXT,
    tax_id               TEXT, -- Maps to EIN / TIN structures
    is_active            INTEGER DEFAULT 1
, mailing_street TEXT, mailing_city TEXT, mailing_state TEXT, mailing_zip TEXT
    -- 2.6: codes are assigned only by the contacts service (customer_number / vendor_number)
    , customer_code TEXT, vendor_code TEXT
    -- Replan (2026-11-16): customer type and names, tax exemption, bank payee id (RP1: no routing or account
    -- numbers are ever stored), memo and payment terms.
    , customer_type TEXT CHECK (customer_type IS NULL OR customer_type IN ('Individual', 'Business'))
    , first_name TEXT, last_name TEXT
    , tax_exempt_status TEXT NOT NULL DEFAULT 'Taxable' CHECK (tax_exempt_status IN ('Taxable', 'Exempt'))
    , exemption_reason TEXT, exemption_cert_no TEXT
    , exemption_expires_at TEXT CHECK (exemption_expires_at IS date(exemption_expires_at))
    , bank_details_on_file INTEGER NOT NULL DEFAULT 0 CHECK (bank_details_on_file IN (0, 1))
    , bank_payee_id TEXT
    , memo TEXT
    , payment_term_id INTEGER REFERENCES payment_term(term_id)
    -- "AI and vendor enablers" part 3 (Area 3; owner 2026-12-01): the W-9 fields of a New vendor. The seven W-9 tax
    -- classifications (entity_type stays the legal form); is_1099 is Area 3's flag, suggested from the classification
    -- and always marked "Check this" (a service rule); legal_name is the 1099 and remittance name.
    , tax_classification TEXT CHECK (tax_classification IS NULL OR tax_classification IN ('Individual or sole proprietor', 'C corporation', 'S corporation', 'Partnership', 'Trust or estate', 'LLC', 'Other'))
    , is_1099 INTEGER NOT NULL DEFAULT 0 CHECK (is_1099 IN (0, 1))
    , legal_name TEXT
    , remit_to_address TEXT
    , contact_name TEXT
    -- 004: ISO dates and 0/1 flags
    , CHECK (is_customer IN (0, 1))
    , CHECK (is_vendor IN (0, 1))
    , CHECK (is_employee IN (0, 1))
    , CHECK (is_active IN (0, 1))
    , CHECK (is_customer = 0 OR customer_code IS NOT NULL)
    , CHECK (is_vendor = 0 OR vendor_code IS NOT NULL)
    , CHECK (tax_exempt_status = 'Exempt'
             OR (exemption_reason IS NULL AND exemption_cert_no IS NULL AND exemption_expires_at IS NULL))
);

CREATE UNIQUE INDEX idx_contact_customer_code ON contact (customer_code) WHERE customer_code IS NOT NULL;
CREATE UNIQUE INDEX idx_contact_vendor_code ON contact (vendor_code) WHERE vendor_code IS NOT NULL;

-- The sequence tables are the only source of code numbers (never MAX+1). AUTOINCREMENT
-- keeps a number from ever being issued twice, even if a row is removed.
CREATE TABLE customer_number (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER NOT NULL UNIQUE REFERENCES contact(contact_id)
);

CREATE TABLE vendor_number (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER NOT NULL UNIQUE REFERENCES contact(contact_id)
);

CREATE TRIGGER trg_contact_code_immutable
BEFORE UPDATE OF customer_code, vendor_code ON contact
WHEN (OLD.customer_code IS NOT NULL AND NEW.customer_code IS NOT OLD.customer_code)
  OR (OLD.vendor_code IS NOT NULL AND NEW.vendor_code IS NOT OLD.vendor_code)
BEGIN
    SELECT RAISE(ABORT, 'A customer or vendor code cannot be changed once it is set');
END;

CREATE TRIGGER trg_contact_with_code_no_delete
BEFORE DELETE ON contact
WHEN OLD.customer_code IS NOT NULL OR OLD.vendor_code IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'A contact with a customer or vendor code cannot be deleted; make it inactive instead');
END;

CREATE TABLE "contract" (
	contract_id INTEGER PRIMARY KEY AUTOINCREMENT,
	project_id INTEGER REFERENCES project(project_id),
	contact_id INTEGER REFERENCES contact(contact_id),
	contract_number TEXT NOT NULL UNIQUE,
	contract_type TEXT CHECK (contract_type IN ('Fixed price', 'Cost-plus', 'Time and materials', 'Unit price')),
	contract_date TEXT,
	start_date TEXT,
	completion_date TEXT,
	original_amount_cents INTEGER,
	retainage_pct REAL,
	payment_terms TEXT,
	status TEXT CHECK (status IN ('Draft', 'Executed', 'Complete', 'Terminated')),
	document_ref TEXT,
	notes TEXT,
    CHECK (original_amount_cents IS NULL OR typeof(original_amount_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (contract_date IS date(contract_date))
    , CHECK (start_date IS date(start_date))
    , CHECK (completion_date IS date(completion_date))
);

CREATE TABLE "deferral" (
	deferral_id INTEGER PRIMARY KEY AUTOINCREMENT,
	kind TEXT CHECK (kind IN ('Expense', 'Revenue')),
	advance_type TEXT CHECK (advance_type IN ('Billed in advance', 'Paid in advance')),
	description TEXT,
	contact_id INTEGER REFERENCES contact(contact_id),
	invoice_id INTEGER REFERENCES invoice(invoice_id),
	invoice_line_id INTEGER REFERENCES invoice_line(line_id),
	payment_id INTEGER REFERENCES payment(payment_id),
	original_amount_cents INTEGER NOT NULL,
	start_date TEXT NOT NULL,
	end_date TEXT NOT NULL,
	method TEXT CHECK (method IN ('Straight-line', 'Manual')),
	proration TEXT CHECK (proration IN ('Full month', 'Half month', 'Daily')),
	deferral_account_id INTEGER REFERENCES account(account_id),
	recognition_account_id INTEGER REFERENCES account(account_id),
	project_id INTEGER,
	cost_code_id INTEGER,
	supersedes_id INTEGER REFERENCES deferral(deferral_id),
	status TEXT CHECK (status IN ('Draft', 'Active', 'Fully amortized', 'Cancelled')),
	cancelled_date TEXT,
	memo TEXT,
    CHECK (typeof(original_amount_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (start_date IS date(start_date))
    , CHECK (end_date IS date(end_date))
    , CHECK (cancelled_date IS date(cancelled_date))
);

CREATE TABLE "import_batch" (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER REFERENCES import_source(source_id),
    batch_type TEXT CHECK (batch_type IN ('Payroll run', 'Card transactions', 'Bills', 'Reimbursements', 'Labor Accrual', 'Bank statement')),
    batch_nature TEXT CHECK (batch_nature IN ('Actual', 'Accrual', 'Reversal')) DEFAULT 'Actual',
    reverses_batch_id INTEGER REFERENCES import_batch(batch_id),
    file_name TEXT,
    period_start TEXT,
    period_end TEXT,
    imported_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    total_cents INTEGER,
    status TEXT CHECK (status IN ('Imported', 'In review', 'Approved', 'Posted', 'Voided')),
    entry_id INTEGER REFERENCES journal_entry(entry_id),
    -- G3 (owner 2026-12-02 17:58): 'Agent' marks a row the assistant made; only the Agent writer sets it.
    origin TEXT NOT NULL DEFAULT 'Human' CHECK (origin IN ('Human', 'Agent', 'Import', 'System')),
    -- Area 12 section 1.3: a bank statement file kept through storage.py (H3), its hash (the same file twice adds
    -- nothing twice) and its line count. bank_account_id is the account the file was imported into.
    bank_account_id INTEGER REFERENCES bank_account(bank_account_id),
    file_sha256 TEXT CHECK (file_sha256 IS NULL OR (length(file_sha256) = 64 AND file_sha256 NOT GLOB '*[^0-9a-f]*')),
    storage_key TEXT,
    line_count INTEGER CHECK (line_count IS NULL OR (typeof(line_count) = 'integer' AND line_count >= 0)),
    -- Area 12 amendment (owner 2026-12-01 01:05): a CSV, OFX or QFX statement dropped anywhere goes to the statement
    -- import, with no AI call. file_origin says where the file came from.
    file_format TEXT CHECK (file_format IS NULL OR file_format IN ('CSV', 'OFX', 'QFX', 'QBO', 'PDF')),
    file_origin TEXT CHECK (file_origin IS NULL OR file_origin IN ('Import screen', 'Dropped file')),
    -- Area 12 amendment (owner 2026-12-01 16:35): a PDF statement is read by the assistant and kept only if it ties
    -- out: the beginning balance plus the total of every line equals the ending balance to the penny.
    statement_beginning_balance_cents INTEGER CHECK (statement_beginning_balance_cents IS NULL
        OR typeof(statement_beginning_balance_cents) = 'integer'),
    statement_lines_total_cents INTEGER CHECK (statement_lines_total_cents IS NULL
        OR typeof(statement_lines_total_cents) = 'integer'),
    statement_ending_balance_cents INTEGER CHECK (statement_ending_balance_cents IS NULL
        OR typeof(statement_ending_balance_cents) = 'integer'),
    -- Only a bank statement can be a PDF batch (owner 2026-12-01 21:45).
    CHECK (file_format IS NOT 'PDF' OR batch_type IS 'Bank statement'),
    CHECK (file_format IS NOT 'PDF' OR (statement_beginning_balance_cents IS NOT NULL
        AND statement_lines_total_cents IS NOT NULL AND statement_ending_balance_cents IS NOT NULL
        AND statement_beginning_balance_cents + statement_lines_total_cents = statement_ending_balance_cents)),
    CHECK (batch_type IS NOT 'Bank statement' OR (bank_account_id IS NOT NULL AND file_sha256 IS NOT NULL
        AND file_format IS NOT NULL AND file_origin IS NOT NULL)),
    CHECK (total_cents IS NULL OR typeof(total_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (period_start IS date(period_start))
    , CHECK (period_end IS date(period_end))
);

CREATE TABLE "progress_billing_application" (
	pay_app_id INTEGER PRIMARY KEY AUTOINCREMENT,
	contract_id INTEGER REFERENCES contract(contract_id),
	invoice_id INTEGER REFERENCES invoice(invoice_id),
	application_number INTEGER NOT NULL,
	period_to_date TEXT NOT NULL,
	work_completed_cents INTEGER NOT NULL,
	stored_materials_cents INTEGER NOT NULL,
	total_earned_cents INTEGER NOT NULL,
	less_retainage_cents INTEGER NOT NULL,
	net_earned_cents INTEGER NOT NULL,
	less_previous_applied INTEGER NOT NULL,
	amount_due_cents INTEGER NOT NULL,
	status TEXT CHECK (status IN ('Draft', 'Submitted', 'Approved', 'Paid')),
    CHECK (typeof(work_completed_cents) = 'integer'),
    CHECK (typeof(stored_materials_cents) = 'integer'),
    CHECK (typeof(total_earned_cents) = 'integer'),
    CHECK (typeof(less_retainage_cents) = 'integer'),
    CHECK (typeof(net_earned_cents) = 'integer'),
    CHECK (typeof(less_previous_applied) = 'integer'),
    CHECK (typeof(amount_due_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (period_to_date IS date(period_to_date))
);

CREATE TABLE "saas_subscription" (
    subscription_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id              INTEGER NOT NULL UNIQUE REFERENCES contact(contact_id) ON DELETE CASCADE,
    plan_tier_name          TEXT NOT NULL, 
    base_mrr_cents          INTEGER DEFAULT 0 CHECK (base_mrr_cents >= 0), 
    seat_quantity           INTEGER DEFAULT 1,
    per_seat_cost_cents     INTEGER DEFAULT 0,
    next_billing_cycle_date TEXT NOT NULL, 
    status                  TEXT CHECK (status IN ('Trial', 'Active', 'Past_Due', 'Contracted', 'Churned')) DEFAULT 'Trial',
    CHECK (base_mrr_cents IS NULL OR typeof(base_mrr_cents) = 'integer'),
    CHECK (per_seat_cost_cents IS NULL OR typeof(per_seat_cost_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (next_billing_cycle_date IS date(next_billing_cycle_date))
);

CREATE TABLE "saas_usage_telemetry" (
    telemetry_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id  INTEGER NOT NULL REFERENCES saas_subscription(subscription_id) ON DELETE CASCADE,
    metric_type      TEXT CHECK (metric_type IN ('API_Calls', 'Storage_GB', 'AI_Tokens_Consumed')),
    units_used       INTEGER NOT NULL CHECK (units_used > 0),
    logged_at_date   TEXT NOT NULL
    -- 004: ISO dates and 0/1 flags
    , CHECK (logged_at_date IS date(logged_at_date))
);

CREATE TABLE "staged_transaction" (
    stage_id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER REFERENCES import_batch(batch_id),
    external_ref TEXT,
    related_external_ref TEXT,
    txn_type TEXT CHECK (txn_type IN ('Card purchase', 'Bill', 'Bill payment', 'Reimbursement', 'Statement payment', 'Refund', 'Labor Accrual Adjustment')),
    entry_nature TEXT CHECK (entry_nature IN ('Actual', 'Accrual', 'Reversal')) DEFAULT 'Actual',
    reverses_stage_id INTEGER REFERENCES staged_transaction(stage_id),
    txn_date TEXT,
    vendor_name TEXT,
    description TEXT,
    amount_cents INTEGER,
    contact_id INTEGER REFERENCES contact(contact_id),
    matched_invoice_id INTEGER REFERENCES invoice(invoice_id),
    status TEXT CHECK (status IN ('New', 'Coded', 'Matched', 'Approved', 'Posted', 'Rejected')),
    approved_by INTEGER,
    approved_at DATETIME,
    invoice_id INTEGER REFERENCES invoice(invoice_id),
    payment_id INTEGER REFERENCES payment(payment_id),
    entry_id INTEGER REFERENCES journal_entry(entry_id),
    -- G3 (owner 2026-12-02 17:58): 'Agent' marks a row the assistant made; only the Agent writer sets it.
    origin TEXT NOT NULL DEFAULT 'Human' CHECK (origin IN ('Human', 'Agent', 'Import', 'System')),
    CHECK (amount_cents IS NULL OR typeof(amount_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (txn_date IS date(txn_date))
);

CREATE TABLE "subscription" (
    subscription_id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER REFERENCES contact(contact_id),
    plan_name TEXT NOT NULL,
    mrr_cents INTEGER DEFAULT 0,
    arr_cents INTEGER DEFAULT 0,
    status TEXT CHECK (status IN ('Active', 'Paused', 'Churned')),
    start_date TEXT NOT NULL,
    end_date TEXT,
    CHECK (mrr_cents IS NULL OR typeof(mrr_cents) = 'integer'),
    CHECK (arr_cents IS NULL OR typeof(arr_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (start_date IS date(start_date))
    , CHECK (end_date IS date(end_date))
);

CREATE TABLE "time_entry" (
    time_entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER NOT NULL REFERENCES contact(contact_id),
    project_id INTEGER REFERENCES project(project_id),
    cost_code_id INTEGER REFERENCES cost_code(cost_code_id),
    work_date TEXT NOT NULL,
    hours REAL NOT NULL,
    wage_cents INTEGER NOT NULL,
    burden_cents INTEGER NOT NULL,
    source_batch_id INTEGER REFERENCES import_batch(batch_id),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    CHECK (typeof(wage_cents) = 'integer'),
    CHECK (typeof(burden_cents) = 'integer')
    -- 004: ISO dates and 0/1 flags
    , CHECK (work_date IS date(work_date))
);

CREATE TABLE permission (
    permission_code TEXT PRIMARY KEY,
    module TEXT NOT NULL,
    description TEXT NOT NULL,
    is_sensitive INTEGER NOT NULL CHECK (is_sensitive IN (0, 1))
);

CREATE TABLE role (
    role_code TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    is_system INTEGER NOT NULL CHECK (is_system IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    project_scope TEXT NOT NULL DEFAULT 'All' CHECK (project_scope IN ('All', 'Assigned')),
    created_at TEXT NOT NULL
);

CREATE TABLE role_permission (
    role_code TEXT NOT NULL REFERENCES role(role_code) ON DELETE CASCADE,
    permission_code TEXT NOT NULL REFERENCES permission(permission_code),
    PRIMARY KEY (role_code, permission_code)
);

CREATE TABLE approval_limit (
    role_code TEXT NOT NULL REFERENCES role(role_code) ON DELETE CASCADE,
    document_type TEXT NOT NULL CHECK (document_type IN ('Bill', 'Journal entry', 'Payment', 'Purchase order', 'Subcontract', 'Pay application', 'Import batch', 'Asset disposal', 'Estimate', 'Change order', 'Contract')),
    max_amount_cents INTEGER NOT NULL CHECK (typeof(max_amount_cents) = 'integer' AND max_amount_cents >= 0),
    PRIMARY KEY (role_code, document_type)
);

CREATE TABLE user_project_scope (
    user_id INTEGER NOT NULL,
    project_id INTEGER NOT NULL REFERENCES project(project_id),
    PRIMARY KEY (user_id, project_id)
);

CREATE TABLE access_event (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    user_id INTEGER,
    actor_type TEXT NOT NULL CHECK (actor_type IN ('Master', 'User', 'Agent')),
    event_type TEXT NOT NULL CHECK (event_type IN ('Denied', 'Open company')),
    permission_code TEXT,
    record_type TEXT,
    record_id INTEGER,
    origin TEXT
);

CREATE TABLE approval_policy (
    policy_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    document_type TEXT NOT NULL CHECK (document_type IN ('Bill', 'Journal entry', 'Payment', 'Purchase order', 'Subcontract', 'Pay application', 'Import batch', 'Asset disposal', 'Estimate', 'Change order', 'Contract')),
    min_amount_cents INTEGER NOT NULL DEFAULT 0
        CHECK (typeof(min_amount_cents) = 'integer' AND min_amount_cents >= 0),
    max_amount_cents INTEGER
        CHECK (max_amount_cents IS NULL
               OR (typeof(max_amount_cents) = 'integer' AND max_amount_cents >= min_amount_cents)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE approval_step (
    step_id INTEGER PRIMARY KEY AUTOINCREMENT,
    policy_id INTEGER NOT NULL REFERENCES approval_policy(policy_id) ON DELETE CASCADE,
    step_no INTEGER NOT NULL CHECK (step_no >= 1),
    role_code TEXT NOT NULL REFERENCES role(role_code),
    required_count INTEGER NOT NULL DEFAULT 1 CHECK (required_count >= 1),
    UNIQUE (policy_id, step_no, role_code)
);

CREATE TABLE approval_request (
    request_id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_type TEXT NOT NULL CHECK (document_type IN ('Bill', 'Journal entry', 'Payment', 'Purchase order', 'Subcontract', 'Pay application', 'Import batch', 'Asset disposal', 'Estimate', 'Change order', 'Contract')),
    record_type TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer'),
    policy_id INTEGER REFERENCES approval_policy(policy_id),
    created_by INTEGER NOT NULL,
    project_id INTEGER REFERENCES project(project_id),
    chain_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Pending', 'Approved', 'Rejected', 'Cancelled')),
    submitted_by INTEGER NOT NULL,
    submitted_at TEXT NOT NULL,
    completed_at TEXT,
    -- 2.5 step 4 (R15): SHA-256 of the document's canonical form when it was submitted (for a journal entry, the
    -- form ledger_chain seals). Posting refuses unless it still matches; a rejected entry is resubmitted only with
    -- a new digest. Required for journal entries; other documents add it when their services are built.
    document_digest TEXT CHECK (document_digest IS NULL
                                OR (length(document_digest) = 64 AND document_digest NOT GLOB '*[^0-9a-f]*')),
    -- G2 (owner 2026-12-02 17:58): the assistant changes a bank line a person imported only through that person's
    -- approval. Its request shows the old and the new values ({"old": {...}, "new": {...}}) and names its run; once
    -- approved, the service makes the change as that person (Human origin, their user id).
    change_json TEXT CHECK (change_json IS NULL OR (json_valid(change_json)
        AND json_type(change_json, '$.old') IS 'object' AND json_type(change_json, '$.new') IS 'object')),
    agent_run_id INTEGER,
    CHECK (record_type <> 'bank_statement_line' OR change_json IS NOT NULL),
    CHECK ((status = 'Pending') = (completed_at IS NULL)),
    CHECK (record_type <> 'journal_entry' OR document_digest IS NOT NULL)
);

CREATE TABLE approval_action (
    action_id INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id INTEGER NOT NULL REFERENCES approval_request(request_id),
    step_no INTEGER NOT NULL,
    role_code TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('Approve', 'Reject')),
    reason TEXT,
    self_approved INTEGER NOT NULL DEFAULT 0 CHECK (self_approved IN (0, 1)),
    acted_at TEXT NOT NULL,
    UNIQUE (request_id, user_id),
    CHECK (decision = 'Approve' OR (reason IS NOT NULL AND length(trim(reason)) > 0))
);


-- ---------------------------------------------------------------------------
-- Seed rows (inserted before the audit triggers exist, so they write no audit rows)
-- ---------------------------------------------------------------------------

INSERT INTO account_type (type_id, name, normal_balance) VALUES
    (1, 'Asset', 'D'),
    (2, 'Liability', 'C'),
    (3, 'Equity', 'C'),
    (4, 'Revenue', 'C'),
    (5, 'Expense', 'D');

INSERT INTO audit_context (id) VALUES (1);

-- G4 (owner 2026-12-02 17:58): the one test every assistant guard uses. The writer is the assistant while the
-- stamp says 'Agent', and still after a clear that left its run id: tx.py's clear empties the origin and the
-- person but keeps agent_run_id, so a NULL origin with a leftover run is still the assistant. Only the first change
-- on a new connection (the next transaction's stamp) moves the stamp off it (audit_context_agent_stamp_locked).
CREATE VIEW agent_writer AS
SELECT (origin IS 'Agent' OR (origin IS NULL AND agent_run_id IS NOT NULL)) AS active, agent_run_id
FROM audit_context WHERE id = 1;

INSERT INTO entry_number_sequence (id, last_number) VALUES (1, 0);

INSERT INTO permission (permission_code, module, description, is_sensitive) VALUES
    ('company.settings', 'Company', 'Change company settings', 0),
    ('company.users.manage', 'Company', 'Create users and assign roles and access', 0),
    ('user.reset_password', 'Company', 'Reset a user''s password and make their backup codes', 1),
    ('company.roles.manage', 'Company', 'Create and edit roles and approval limits', 0),
    ('company.backup', 'Company', 'Back up and export the company', 0),
    ('company.restore', 'Company', 'Restore the company from a backup', 1),
    ('company.create', 'Company', 'Create a subsidiary company', 0),
    ('addon.manage', 'Company', 'Turn add-ons on and off', 1),
    ('fields.manage', 'Company', 'Define custom fields', 1),
    ('period.close', 'Periods', 'Close a fiscal period', 0),
    ('period.reopen', 'Periods', 'Reopen a closed fiscal period (reason required)', 1),
    ('year.reopen', 'Periods', 'Reopen a period in a closed fiscal year (reason required)', 1),
    ('period.view', 'Periods', 'View fiscal periods', 0),
    ('period.lock', 'Periods', 'Lock a period ahead of its close', 1),
    ('bank.feed', 'Banking', 'Import statements, match, categorize, exclude and unmatch bank lines', 0),
    ('bank.reconcile', 'Banking', 'Reconcile a bank or card account', 0),
    ('bank.unreconcile', 'Banking', 'Undo the latest bank reconciliation (reason required)', 1),
    ('bank.rule_create', 'Banking', 'Create bank rules', 0),
    ('bank.import_edit', 'Banking', 'Edit or delete imported bank lines, and send items to the Capture inbox', 0),
    ('je.create', 'Ledger', 'Create journal entries', 0),
    ('je.post', 'Ledger', 'Post journal entries', 0),
    ('je.approve', 'Ledger', 'Approve journal entries', 1),
    ('je.reverse', 'Ledger', 'Reverse posted journal entries', 0),
    ('je.reclassify', 'Ledger', 'Reclassify posted lines to another job, account or dimension', 1),
    ('account.manage', 'Ledger', 'Create and edit accounts', 0),
    ('ledger.view', 'Ledger', 'View the general ledger', 0),
    ('customer.manage', 'Customers / AR', 'Create and edit customers', 0),
    ('invoice.create', 'Customers / AR', 'Create invoices', 0),
    ('invoice.send', 'Customers / AR', 'Send (post) invoices', 0),
    ('invoice.void', 'Customers / AR', 'Void invoices', 0),
    ('payment.receive', 'Customers / AR', 'Receive customer payments', 0),
    ('credit_memo.create', 'Customers / AR', 'Create credit memos', 0),
    ('ar.view', 'Customers / AR', 'View receivables', 0),
    ('vendor.manage', 'Vendors / AP', 'Create and edit vendors', 0),
    ('bill.create', 'Vendors / AP', 'Enter vendor bills', 0),
    ('bill.approve', 'Vendors / AP', 'Approve vendor bills', 1),
    ('bill.override_match', 'Vendors / AP', 'Override a purchase order match exception', 1),
    ('bill.void', 'Vendors / AP', 'Void vendor bills', 0),
    ('waiver.save', 'Vendors / AP', 'Save lien waivers and sub draws', 0),
    ('vendor_document.save', 'Vendors / AP', 'Save vendor documents (insurance, licences, W-9s)', 0),
    ('payment.make', 'Vendors / AP', 'Pay vendor bills', 0),
    ('payment.approve', 'Vendors / AP', 'Approve payments', 1),
    ('payment.release_hold', 'Vendors / AP', 'Release a compliance hold on payment', 1),
    ('ap.view', 'Vendors / AP', 'View payables', 0),
    ('po.create', 'Purchasing', 'Create purchase orders', 0),
    ('po.approve', 'Purchasing', 'Approve purchase orders', 1),
    ('subcontract.approve', 'Purchasing', 'Approve subcontracts', 1),
    ('receiving.stock', 'Purchasing', 'Receive stock into the warehouse', 0),
    ('receiving.jobsite', 'Purchasing', 'Confirm delivery tickets at the job site', 0),
    ('po.view', 'Purchasing', 'View purchase orders', 0),
    ('inventory.pull', 'Inventory', 'Pull inventory to a job', 0),
    ('inventory.adjust', 'Inventory', 'Adjust inventory quantities', 0),
    ('inventory.count', 'Inventory', 'Count inventory', 0),
    ('inventory.view', 'Inventory', 'View inventory', 0),
    ('project.create', 'Projects / CRM', 'Create projects and leads', 0),
    ('project.manage', 'Projects / CRM', 'Manage projects', 0),
    ('estimate.create', 'Projects / CRM', 'Create estimates', 0),
    ('estimate.approve', 'Projects / CRM', 'Approve estimates', 1),
    ('change_order.create', 'Projects / CRM', 'Create change orders', 0),
    ('change_order.approve', 'Projects / CRM', 'Approve change orders', 1),
    ('contract.approve', 'Projects / CRM', 'Approve contracts', 1),
    ('project.view', 'Projects / CRM', 'View projects', 0),
    ('payapp.create', 'Pay applications', 'Create pay applications', 0),
    ('payapp.approve', 'Pay applications', 'Approve pay applications', 1),
    ('retainage.release', 'Pay applications', 'Release retainage', 0),
    ('payapp.subcontractor.view', 'Pay applications', 'View subcontractor pay applications', 0),
    ('asset.create', 'Fixed assets', 'Create fixed assets', 0),
    ('asset.dispose', 'Fixed assets', 'Dispose of fixed assets', 0),
    ('asset.approve', 'Fixed assets', 'Approve asset disposals', 1),
    ('depreciation.run', 'Fixed assets', 'Run depreciation', 0),
    ('asset.view', 'Fixed assets', 'View fixed assets', 0),
    ('loan.manage', 'Loans', 'Manage loans', 0),
    ('loan.view', 'Loans', 'View loans', 0),
    ('time.enter', 'Payroll / time', 'Enter time', 0),
    ('time.approve', 'Payroll / time', 'Approve time', 1),
    ('payroll.view', 'Payroll / time', 'View wages and payroll', 1),
    ('payroll.import', 'Payroll / time', 'Import payroll', 1),
    ('import.run', 'Imports', 'Run imports into staging', 0),
    ('import.approve', 'Imports', 'Approve staged import batches', 1),
    ('view.tax_ids', 'Sensitive data', 'See tax IDs unmasked', 1),
    ('view.bank_details', 'Sensitive data', 'See bank details unmasked', 1),
    ('report.financial', 'Reports', 'Run financial reports', 0),
    ('report.job_cost', 'Reports', 'Run job cost reports', 0),
    ('report.export', 'Reports', 'Export reports', 0),
    ('money.view', 'Reports', 'See money amounts in reports and lists', 0),
    ('ai.use', 'AI', 'Open and use the AI Copilot', 0),
    ('ai.settings', 'AI', 'Change AI keys, data sharing and budget', 0),
    ('capture.draft', 'AI', 'Write Capture inbox drafts', 0),
    ('playbook.rules', 'AI', 'Create and change Playbook rules', 0),
    ('playbook.view', 'AI', 'View Playbook pages', 0),
    ('audit.view', 'Audit', 'View the audit trail', 1),
    ('ledger.verify', 'Audit', 'Verify ledger integrity', 1);

INSERT INTO role (role_code, name, is_system, is_active, project_scope, created_at)
    VALUES ('Admin', 'Admin', 1, 1, 'All', strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'));

INSERT INTO role_permission (role_code, permission_code)
    SELECT 'Admin', permission_code FROM permission;


-- ---------------------------------------------------------------------------
-- 2.4: per-document approval switches, voucher numbers, bank account details
-- ---------------------------------------------------------------------------

-- Decision 1.6: approval is OFF by default for every document type. Journal entries use
-- company_settings.manual_entry_approval as their switch, so they have no row here.
CREATE TABLE document_approval_setting (
    document_type TEXT PRIMARY KEY CHECK (document_type IN ('Bill', 'Payment', 'Purchase order', 'Subcontract', 'Pay application', 'Import batch', 'Asset disposal', 'Estimate', 'Change order', 'Contract', 'Invoice', 'Credit Memo', 'Vendor credit', 'Pay run')),
    requires_approval INTEGER NOT NULL DEFAULT 0 CHECK (requires_approval IN (0, 1))
);

INSERT INTO document_approval_setting (document_type) VALUES
    ('Bill'), ('Payment'), ('Purchase order'), ('Subcontract'), ('Pay application'),
    ('Import batch'), ('Asset disposal'), ('Estimate'), ('Change order'), ('Contract'),
    -- RP9: every approval toggle lives here, all OFF by default (1.6).
    ('Invoice'), ('Credit Memo'), ('Vendor credit'), ('Pay run');

-- Decision 1.3: bills get a system voucher number (VCH-1001...) from their own sequence,
-- assigned at entry; gaps are allowed when drafts are deleted.
CREATE TABLE voucher_sequence (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_number INTEGER NOT NULL DEFAULT 1000 CHECK (typeof(last_number) = 'integer' AND last_number >= 1000)
);

INSERT INTO voucher_sequence (id, last_number) VALUES (1, 1000);

INSERT INTO period_close_check (check_code, step_code, name) VALUES
    ('draft_entries', 'review', 'Draft entries'),
    ('earlier_period_open', 'close', 'Earlier period open'),
    ('pending_approvals', 'review', 'Pending approvals'),
    ('control_overrides', 'review', 'Control overrides'),
    ('ledger_integrity', 'close', 'Ledger integrity'),
    ('clearing_open_items', 'reconciliations', 'Open clearing items'),
    ('period_balance_tie_out', 'close', 'Period balance tie-out');

-- Area 13 (section 2.5): one System template task per built check. Owner and due are set by the company.
INSERT INTO close_task_template (kind, check_code, name, step_code, sort_order)
    SELECT 'System', c.check_code, c.name, c.step_code, ROW_NUMBER() OVER (ORDER BY s.sort_order, c.rowid) * 10
    FROM period_close_check AS c JOIN close_step AS s ON s.step_code = c.step_code;

-- 2.5 step 1b: a seal never repeats; one active chain key; keys and checkpoints are never removed.
CREATE UNIQUE INDEX journal_entry_chain_hash_unique ON journal_entry (chain_hash) WHERE chain_hash IS NOT NULL;
CREATE UNIQUE INDEX ledger_chain_key_one_active ON ledger_chain_key (is_active) WHERE is_active = 1;

CREATE TRIGGER ledger_chain_key_no_delete
BEFORE DELETE ON ledger_chain_key
BEGIN
    SELECT RAISE(ABORT, 'Ledger keys are never deleted; retired keys verify the entries they sealed');
END;

CREATE TRIGGER ledger_chain_key_retire_only
BEFORE UPDATE ON ledger_chain_key
WHEN NOT (OLD.is_active = 1 AND NEW.is_active = 0
          AND NEW.key_id IS OLD.key_id AND NEW.fingerprint IS OLD.fingerprint
          AND NEW.created_at IS OLD.created_at AND NEW.created_by IS OLD.created_by)
BEGIN
    SELECT RAISE(ABORT, 'A ledger key can only be retired, once; nothing else about it changes');
END;

CREATE TRIGGER ledger_checkpoint_no_update
BEFORE UPDATE ON ledger_checkpoint
BEGIN
    SELECT RAISE(ABORT, 'Ledger checkpoints cannot be changed');
END;

CREATE TRIGGER ledger_checkpoint_no_delete
BEFORE DELETE ON ledger_checkpoint
BEGIN
    SELECT RAISE(ABORT, 'Ledger checkpoints cannot be deleted');
END;

-- 2.5: an entry has at most one Void or Correction reversal and at most one Accrual reversal, so an accrual and
-- its automatic reversal can be voided as a pair (decision L5).
CREATE UNIQUE INDEX journal_entry_one_void_or_correction ON journal_entry (reverses_entry_id)
    WHERE reversal_reason IN ('Void', 'Correction');
CREATE UNIQUE INDEX journal_entry_one_accrual_reversal ON journal_entry (reverses_entry_id)
    WHERE reversal_reason = 'Accrual reversal';

-- Decision C4: full routing and account numbers live here only; they are shown masked without
-- view.bank_details, never sent to the AI and never written in full to the audit log.
CREATE TABLE bank_account (
    bank_account_id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL UNIQUE REFERENCES account(account_id),
    bank_name TEXT,
    routing_number TEXT,
    account_number TEXT,
    account_last4 TEXT CHECK (account_last4 IS NULL OR (length(account_last4) <= 4 AND account_last4 NOT GLOB '*[^0-9]*')),
    -- Area 12 section 5.3. The default keeps today's callers working; the service sets the real kind (a Credit card
    -- needs a Liability account, every other kind an Asset account).
    kind TEXT NOT NULL DEFAULT 'Checking' CHECK (kind IN ('Checking', 'Savings', 'Money market', 'Cash', 'Credit card')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    feed_provider TEXT NOT NULL DEFAULT 'File' CHECK (feed_provider IN ('File')),
    statement_format TEXT CHECK (statement_format IS NULL OR statement_format IN ('CSV', 'OFX', 'QFX', 'QBO')),
    -- Area 12 amendment (owner 2026-12-01 01:05): rules-based posting for this account, OFF by default, with a
    -- dollar limit per posting (integer cents, default $500.00). Only used while the company control is on.
    rules_posting_enabled INTEGER NOT NULL DEFAULT 0 CHECK (rules_posting_enabled IN (0, 1)),
    rules_posting_limit_cents INTEGER NOT NULL DEFAULT 50000
        CHECK (typeof(rules_posting_limit_cents) = 'integer' AND rules_posting_limit_cents >= 0),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);


-- ---------------------------------------------------------------------------
-- Indexes
-- ---------------------------------------------------------------------------

CREATE UNIQUE INDEX invoice_sales_number_unique ON invoice (invoice_number) WHERE ledger_side = 'Sales';

CREATE UNIQUE INDEX approval_request_one_pending
    ON approval_request (record_type, record_id) WHERE status = 'Pending';


-- ---------------------------------------------------------------------------
-- Triggers
-- ---------------------------------------------------------------------------

CREATE TRIGGER dimension_value_validate_insert
BEFORE INSERT ON dimension_value
BEGIN
    SELECT CASE WHEN NEW.parent_value_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM dimension_value
        WHERE dimension_value_id = NEW.parent_value_id
          AND dimension_type_id = NEW.dimension_type_id
    ) THEN RAISE(ABORT, 'Parent dimension value must have the same dimension type') END;
    SELECT CASE WHEN NEW.parent_value_id IS NOT NULL AND (WITH RECURSIVE ancestors(value_id, parent_value_id, depth) AS (
    SELECT dimension_value_id, parent_value_id, 1 FROM dimension_value
    WHERE dimension_value_id = NEW.parent_value_id
    UNION ALL
    SELECT parent.dimension_value_id, parent.parent_value_id, ancestors.depth + 1
    FROM dimension_value AS parent JOIN ancestors
      ON parent.dimension_value_id = ancestors.parent_value_id
    WHERE ancestors.depth < __MAX_DIMENSION_DEPTH__
)
SELECT COALESCE(MAX(depth), 0) + 1 FROM ancestors) > __MAX_DIMENSION_DEPTH__
        THEN RAISE(ABORT, 'Dimension depth limit exceeded') END;
END;

CREATE TRIGGER dimension_value_validate_update
BEFORE UPDATE OF parent_value_id, dimension_type_id ON dimension_value
BEGIN
    SELECT CASE WHEN NEW.parent_value_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM dimension_value
        WHERE dimension_value_id = NEW.parent_value_id
          AND dimension_type_id = NEW.dimension_type_id
    ) THEN RAISE(ABORT, 'Parent dimension value must have the same dimension type') END;
    SELECT CASE WHEN NEW.parent_value_id = NEW.dimension_value_id
        THEN RAISE(ABORT, 'A dimension value cannot parent itself') END;
    SELECT CASE WHEN NEW.parent_value_id IS NOT NULL AND EXISTS (
        WITH RECURSIVE ancestors(value_id, parent_value_id) AS (
            SELECT dimension_value_id, parent_value_id FROM dimension_value
            WHERE dimension_value_id = NEW.parent_value_id
            UNION ALL
            SELECT parent.dimension_value_id, parent.parent_value_id
            FROM dimension_value AS parent JOIN ancestors
              ON parent.dimension_value_id = ancestors.parent_value_id
        ) SELECT 1 FROM ancestors WHERE value_id = NEW.dimension_value_id
    ) THEN RAISE(ABORT, 'Dimension hierarchy cannot contain a cycle') END;
    SELECT CASE WHEN (WITH RECURSIVE ancestors(value_id, parent_value_id, depth) AS (
    SELECT dimension_value_id, parent_value_id, 1 FROM dimension_value
    WHERE dimension_value_id = NEW.parent_value_id
    UNION ALL
    SELECT parent.dimension_value_id, parent.parent_value_id, ancestors.depth + 1
    FROM dimension_value AS parent JOIN ancestors
      ON parent.dimension_value_id = ancestors.parent_value_id
    WHERE ancestors.depth < __MAX_DIMENSION_DEPTH__
)
SELECT COALESCE(MAX(depth), 0) + 1 FROM ancestors) + (WITH RECURSIVE descendants(value_id, depth, path) AS (
    SELECT dimension_value_id, 1, printf('/%d/', dimension_value_id)
    FROM dimension_value WHERE parent_value_id = NEW.dimension_value_id
    UNION ALL
    SELECT child.dimension_value_id, descendants.depth + 1,
           descendants.path || child.dimension_value_id || '/'
    FROM dimension_value AS child JOIN descendants
      ON child.parent_value_id = descendants.value_id
    WHERE instr(descendants.path, printf('/%d/', child.dimension_value_id)) = 0
      AND descendants.depth < __MAX_DIMENSION_DEPTH__
)
SELECT COALESCE(MAX(depth), 0) FROM descendants) > __MAX_DIMENSION_DEPTH__
        THEN RAISE(ABORT, 'Dimension depth limit exceeded') END;
END;

CREATE TRIGGER audit_context_no_delete
BEFORE DELETE ON audit_context
BEGIN
    SELECT RAISE(ABORT, 'audit_context row cannot be deleted');
END;

CREATE TRIGGER audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER invoice_line_dimension_lock_delete
BEFORE DELETE ON invoice_line_dimension
WHEN EXISTS (SELECT 1 FROM invoice_line AS l JOIN invoice AS i ON i.invoice_id = l.invoice_id
             WHERE l.line_id = OLD.line_id AND (i.status IS NOT 'Draft' OR i.entry_id IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'Lines of a Sent or posted invoice cannot be changed'); END;

CREATE TRIGGER invoice_line_dimension_lock_insert
BEFORE INSERT ON invoice_line_dimension
WHEN EXISTS (SELECT 1 FROM invoice_line AS l JOIN invoice AS i ON i.invoice_id = l.invoice_id
             WHERE l.line_id = NEW.line_id AND (i.status IS NOT 'Draft' OR i.entry_id IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'Lines of a Sent or posted invoice cannot be changed'); END;

CREATE TRIGGER invoice_line_dimension_lock_update
BEFORE UPDATE ON invoice_line_dimension
WHEN EXISTS (SELECT 1 FROM invoice_line AS l JOIN invoice AS i ON i.invoice_id = l.invoice_id
             WHERE l.line_id IN (OLD.line_id, NEW.line_id) AND (i.status IS NOT 'Draft' OR i.entry_id IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'Lines of a Sent or posted invoice cannot be changed'); END;

CREATE TRIGGER invoice_line_lock_delete
BEFORE DELETE ON invoice_line
WHEN EXISTS (SELECT 1 FROM invoice WHERE invoice_id = OLD.invoice_id
             AND (status IS NOT 'Draft' OR entry_id IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'Lines of a Sent or posted invoice cannot be changed'); END;

CREATE TRIGGER invoice_line_lock_insert
BEFORE INSERT ON invoice_line
WHEN EXISTS (SELECT 1 FROM invoice WHERE invoice_id = NEW.invoice_id
             AND (status IS NOT 'Draft' OR entry_id IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'Lines of a Sent or posted invoice cannot be changed'); END;

CREATE TRIGGER invoice_line_lock_update
BEFORE UPDATE ON invoice_line
WHEN EXISTS (SELECT 1 FROM invoice WHERE invoice_id IN (OLD.invoice_id, NEW.invoice_id)
             AND (status IS NOT 'Draft' OR entry_id IS NOT NULL))
BEGIN SELECT RAISE(ABORT, 'Lines of a Sent or posted invoice cannot be changed'); END;

CREATE TRIGGER invoice_lock_delete
BEFORE DELETE ON invoice
WHEN OLD.status IS NOT 'Draft' OR OLD.entry_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Only Draft invoices without a journal entry can be deleted');
END;

CREATE TRIGGER invoice_status_flow
BEFORE UPDATE OF status ON invoice
WHEN NEW.status IS NOT OLD.status
BEGIN
    SELECT CASE WHEN NOT (
           (OLD.status = 'Draft' AND NEW.status IN ('Sent', 'Covered by advance'))
        OR (OLD.status = 'Sent' AND NEW.status IN ('Paid', 'Void', 'Covered by advance'))
        OR (OLD.status = 'Paid' AND NEW.status = 'Sent')
        -- Pay Run (docs/design.md section 6): an approved run locks the bill; paying it or removing it moves it on.
        OR (OLD.status = 'Sent' AND NEW.status = 'In pay run' AND OLD.invoice_type = 'Bill')
        OR (OLD.status = 'In pay run' AND NEW.status IN ('Paid', 'Sent'))
    ) THEN RAISE(ABORT, 'Invoice status move not allowed (Draft -> Sent -> Paid/Void; Paid -> Sent; Sent <-> In pay run -> Paid)') END;
    SELECT CASE WHEN NEW.status = 'Void' AND OLD.entry_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM journal_entry WHERE entry_id = OLD.entry_id AND is_void = 1
    ) THEN RAISE(ABORT, 'Void the invoice journal entry (post a Void reversal) before voiding the invoice') END;
END;

CREATE TRIGGER journal_entry_lock_delete_posted
BEFORE DELETE ON journal_entry
WHEN OLD.is_posted = 1
BEGIN
    SELECT RAISE(ABORT, 'Posted journal entries cannot be deleted; post a reversing entry');
END;

CREATE TRIGGER journal_entry_no_direct_post
BEFORE INSERT ON journal_entry
WHEN NEW.is_posted = 1 OR NEW.is_void = 1
BEGIN
    SELECT CASE WHEN NEW.is_posted = 1
        THEN RAISE(ABORT, 'Create journal entries as unposted, add balanced lines, then post') END;
    SELECT CASE WHEN NEW.is_void = 1
        THEN RAISE(ABORT, 'is_void is set only by posting a Void reversal') END;
END;

CREATE TRIGGER journal_entry_no_draft_void
BEFORE UPDATE OF is_void ON journal_entry
WHEN OLD.is_posted = 0 AND NEW.is_void IS NOT OLD.is_void
BEGIN
    SELECT RAISE(ABORT, 'is_void is set only by posting a Void reversal');
END;

CREATE TRIGGER journal_entry_void_on_reversal
AFTER UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND NEW.reversal_reason = 'Void'
BEGIN
    UPDATE journal_entry SET is_void = 1 WHERE entry_id = NEW.reverses_entry_id;
END;

CREATE TRIGGER journal_line_lock_delete_posted
BEFORE DELETE ON journal_line
WHEN EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = OLD.entry_id AND is_posted = 1)
BEGIN SELECT RAISE(ABORT, 'Posted journal entries cannot be changed'); END;

CREATE TRIGGER journal_line_lock_insert_posted
BEFORE INSERT ON journal_line
WHEN EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = NEW.entry_id AND is_posted = 1)
BEGIN SELECT RAISE(ABORT, 'Posted journal entries cannot be changed'); END;

-- RP11: allocations of a posted payment or credit memo are never deleted; voiding the source releases each
-- allocation once (released_at, released_by, release_reason), and only after the source's entry is voided.
-- Allocations of a draft source stay editable.
CREATE TRIGGER payment_allocation_lock_delete
BEFORE DELETE ON payment_allocation
WHEN EXISTS (SELECT 1 FROM payment WHERE payment_id = OLD.payment_id AND entry_id IS NOT NULL)
  OR EXISTS (SELECT 1 FROM invoice WHERE invoice_id = OLD.credit_memo_id AND entry_id IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'Allocations of a posted payment or credit memo are released, never deleted'); END;

CREATE TRIGGER payment_allocation_lock_update
BEFORE UPDATE ON payment_allocation
WHEN (EXISTS (SELECT 1 FROM payment WHERE payment_id IN (OLD.payment_id, NEW.payment_id) AND entry_id IS NOT NULL)
   OR EXISTS (SELECT 1 FROM invoice WHERE invoice_id IN (OLD.credit_memo_id, NEW.credit_memo_id)
              AND entry_id IS NOT NULL))
 AND NOT (
        OLD.released_at IS NULL AND NEW.released_at IS NOT NULL
        AND NEW.allocation_id IS OLD.allocation_id
        AND NEW.payment_id IS OLD.payment_id
        AND NEW.credit_memo_id IS OLD.credit_memo_id
        AND NEW.invoice_id IS OLD.invoice_id
        AND NEW.deferral_id IS OLD.deferral_id
        AND NEW.amount_applied_cents IS OLD.amount_applied_cents
        AND NEW.applied_date IS OLD.applied_date
        AND NEW.created_by IS OLD.created_by
        AND NEW.created_at IS OLD.created_at
        AND NEW.application_entry_id IS OLD.application_entry_id
        AND (EXISTS (SELECT 1 FROM payment AS p JOIN journal_entry AS e ON e.entry_id = p.entry_id
                     WHERE p.payment_id = OLD.payment_id AND e.is_void = 1)
          OR EXISTS (SELECT 1 FROM invoice AS i JOIN journal_entry AS e ON e.entry_id = i.entry_id
                     WHERE i.invoice_id = OLD.credit_memo_id AND e.is_void = 1))
 )
BEGIN SELECT RAISE(ABORT, 'Allocations of a posted payment or credit memo cannot be changed; void the source to release them'); END;

CREATE TRIGGER payment_allocation_no_voided_credit_memo
BEFORE INSERT ON payment_allocation
WHEN EXISTS (SELECT 1 FROM invoice AS i JOIN journal_entry AS e ON e.entry_id = i.entry_id
             WHERE i.invoice_id = NEW.credit_memo_id AND e.is_void = 1)
BEGIN SELECT RAISE(ABORT, 'A voided credit memo cannot be applied'); END;

-- R56: a sales credit memo applies to invoices, a vendor credit (a Purchase credit memo) to bills; the payments
-- service checks the side, the schema that the source is a credit memo.
CREATE TRIGGER payment_allocation_credit_memo_source_insert
BEFORE INSERT ON payment_allocation
WHEN NEW.credit_memo_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM invoice WHERE invoice_id = NEW.credit_memo_id AND invoice_type = 'Credit Memo')
BEGIN SELECT RAISE(ABORT, 'A credit memo source must be a credit memo or vendor credit'); END;

CREATE TRIGGER payment_allocation_credit_memo_source_update
BEFORE UPDATE OF credit_memo_id ON payment_allocation
WHEN NEW.credit_memo_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM invoice WHERE invoice_id = NEW.credit_memo_id AND invoice_type = 'Credit Memo')
BEGIN SELECT RAISE(ABORT, 'A credit memo source must be a credit memo or vendor credit'); END;

CREATE TRIGGER payment_allocation_no_voided_payment
BEFORE INSERT ON payment_allocation
WHEN EXISTS (SELECT 1 FROM payment AS p JOIN journal_entry AS e ON e.entry_id = p.entry_id
             WHERE p.payment_id = NEW.payment_id AND e.is_void = 1)
BEGIN SELECT RAISE(ABORT, 'A voided payment cannot be allocated'); END;

CREATE TRIGGER payment_lock
BEFORE UPDATE ON payment
WHEN OLD.entry_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Posted payments cannot be changed; void the payment entry instead');
END;

CREATE TRIGGER payment_lock_delete
BEFORE DELETE ON payment
WHEN OLD.entry_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Posted payments cannot be deleted; void the payment entry instead');
END;

CREATE TRIGGER fiscal_period_contiguous_insert
BEFORE INSERT ON fiscal_period
WHEN NEW.is_adjustment_period = 0 AND EXISTS (SELECT 1 FROM fiscal_period WHERE is_adjustment_period = 0)
BEGIN
    SELECT CASE WHEN NOT (
           NEW.start_date = (SELECT date(MAX(end_date), '+1 day') FROM fiscal_period WHERE is_adjustment_period = 0)
        OR NEW.end_date = (SELECT date(MIN(start_date), '-1 day') FROM fiscal_period WHERE is_adjustment_period = 0)
    ) THEN RAISE(ABORT, 'Fiscal periods must be contiguous: start the day after the last period or end the day before the first') END;
END;

-- Periods 13 and 14 are one day long: the last day of their fiscal year (A1).
CREATE TRIGGER fiscal_period_adjustment_insert
BEFORE INSERT ON fiscal_period
WHEN NEW.is_adjustment_period = 1
BEGIN
    SELECT CASE WHEN NEW.fiscal_year_id IS NULL OR NOT EXISTS (
        SELECT 1 FROM fiscal_year WHERE year_id = NEW.fiscal_year_id
           AND end_date = NEW.start_date AND end_date = NEW.end_date)
    THEN RAISE(ABORT, 'Adjustment periods 13 and 14 are dated the last day of their fiscal year') END;
END;

-- A period of a closed fiscal year cannot be reopened; reopen the year first (L7).
CREATE TRIGGER fiscal_period_reopen_in_closed_year
BEFORE UPDATE OF is_closed ON fiscal_period
WHEN OLD.is_closed = 1 AND NEW.is_closed = 0
 AND EXISTS (SELECT 1 FROM fiscal_year WHERE year_id = NEW.fiscal_year_id AND is_year_closed = 1)
BEGIN
    SELECT RAISE(ABORT, 'This fiscal year is closed; reopen the year first');
END;

CREATE TRIGGER fiscal_period_close_insert
BEFORE INSERT ON fiscal_period
WHEN NEW.is_closed = 1 AND (NEW.closed_at IS NULL OR NEW.closed_by IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'Closing a period records closed_at and closed_by');
END;

CREATE TRIGGER fiscal_period_close_update
BEFORE UPDATE OF is_closed ON fiscal_period
WHEN OLD.is_closed = 0 AND NEW.is_closed = 1 AND (NEW.closed_at IS NULL OR NEW.closed_by IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'Closing a period records closed_at and closed_by');
END;

CREATE TRIGGER fiscal_period_dates_update
BEFORE UPDATE OF start_date, end_date ON fiscal_period
WHEN NEW.start_date IS NOT OLD.start_date OR NEW.end_date IS NOT OLD.end_date
BEGIN
    SELECT CASE WHEN EXISTS (SELECT 1 FROM journal_entry WHERE period_id = OLD.period_id)
        THEN RAISE(ABORT, 'Fiscal period dates cannot change once entries use the period') END;
    SELECT CASE WHEN NEW.start_date IS NOT OLD.start_date
                 AND EXISTS (SELECT 1 FROM fiscal_period WHERE end_date < OLD.start_date)
        THEN RAISE(ABORT, 'Only the start of the first period can move') END;
    SELECT CASE WHEN NEW.end_date IS NOT OLD.end_date
                 AND EXISTS (SELECT 1 FROM fiscal_period WHERE start_date > OLD.end_date)
        THEN RAISE(ABORT, 'Only the end of the last period can move') END;
END;

CREATE TRIGGER fiscal_period_delete
BEFORE DELETE ON fiscal_period
WHEN OLD.is_adjustment_period = 0
 AND EXISTS (SELECT 1 FROM fiscal_period WHERE is_adjustment_period = 0 AND end_date < OLD.start_date)
 AND EXISTS (SELECT 1 FROM fiscal_period WHERE is_adjustment_period = 0 AND start_date > OLD.end_date)
BEGIN
    SELECT RAISE(ABORT, 'Only the first or last period can be deleted');
END;

CREATE TRIGGER journal_entry_period_matches_insert
BEFORE INSERT ON journal_entry
WHEN NOT EXISTS (SELECT 1 FROM fiscal_period
                 WHERE period_id = NEW.period_id AND NEW.entry_date BETWEEN start_date AND end_date)
BEGIN
    SELECT RAISE(ABORT, 'period_id must be the fiscal period that contains entry_date');
END;

CREATE TRIGGER journal_entry_period_matches_update
BEFORE UPDATE OF entry_date, period_id ON journal_entry
WHEN NOT EXISTS (SELECT 1 FROM fiscal_period
                 WHERE period_id = NEW.period_id AND NEW.entry_date BETWEEN start_date AND end_date)
BEGIN
    SELECT RAISE(ABORT, 'period_id must be the fiscal period that contains entry_date');
END;

CREATE TRIGGER journal_entry_require_balance_on_post
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0
BEGIN
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM fiscal_period WHERE period_id = NEW.period_id AND is_closed = 1
    ) THEN RAISE(ABORT, 'Cannot post into a closed fiscal period') END;
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM fiscal_period
        WHERE is_closed = 1 AND is_adjustment_period = 0
          AND NEW.entry_date BETWEEN start_date AND end_date
    ) AND COALESCE((SELECT is_adjustment_period FROM fiscal_period WHERE period_id = NEW.period_id), 0) = 0
    THEN RAISE(ABORT, 'Cannot post: the entry date falls in a closed fiscal period') END;
    SELECT CASE WHEN NEW.created_by IS NULL OR NEW.posted_by IS NULL
                  OR NEW.posted_at IS NULL OR datetime(NEW.posted_at) IS NULL
        THEN RAISE(ABORT, 'Posting records who created the entry, who posted it and when') END;
    SELECT CASE WHEN NEW.entry_number IS NOT (SELECT last_number FROM entry_number_sequence WHERE id = 1)
        THEN RAISE(ABORT, 'A posted entry takes the next entry number from entry_number_sequence') END;
    SELECT CASE WHEN (
        SELECT COUNT(*) FROM journal_line WHERE entry_id = NEW.entry_id
    ) < 2 THEN RAISE(ABORT, 'A journal entry needs at least two lines to post') END;
    SELECT CASE WHEN EXISTS (
        SELECT 1 FROM journal_line
        WHERE entry_id = NEW.entry_id
          AND ((debit_cents > 0 AND credit_cents = 0)
               OR (debit_cents = 0 AND credit_cents > 0)) IS NOT 1
    ) THEN RAISE(ABORT, 'Every journal line must have exactly one non-zero side') END;
    SELECT CASE WHEN
        (SELECT COALESCE(SUM(debit_cents), 0) FROM journal_line WHERE entry_id = NEW.entry_id) <= 0
        OR (SELECT COALESCE(SUM(debit_cents), 0) FROM journal_line WHERE entry_id = NEW.entry_id)
           != (SELECT COALESCE(SUM(credit_cents), 0) FROM journal_line WHERE entry_id = NEW.entry_id)
    THEN RAISE(ABORT, 'Journal entry must balance before posting') END;
    SELECT CASE WHEN NEW.reverses_entry_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM journal_entry
        WHERE entry_id = NEW.reverses_entry_id AND is_posted = 1 AND is_void = 0
    ) THEN RAISE(ABORT, 'A reversal can only reverse a posted, unvoided entry') END;
    SELECT CASE WHEN NEW.reverses_entry_id IS NOT NULL AND (
        EXISTS (
            SELECT account_id, contact_id, project_id, cost_code_id, deferral_id,
                   SUM(credit_cents), SUM(debit_cents)
            FROM journal_line WHERE entry_id = NEW.reverses_entry_id
            GROUP BY account_id, contact_id, project_id, cost_code_id, deferral_id
            EXCEPT
            SELECT account_id, contact_id, project_id, cost_code_id, deferral_id,
                   SUM(debit_cents), SUM(credit_cents)
            FROM journal_line WHERE entry_id = NEW.entry_id
            GROUP BY account_id, contact_id, project_id, cost_code_id, deferral_id
        )
        OR EXISTS (
            SELECT account_id, contact_id, project_id, cost_code_id, deferral_id,
                   SUM(debit_cents), SUM(credit_cents)
            FROM journal_line WHERE entry_id = NEW.entry_id
            GROUP BY account_id, contact_id, project_id, cost_code_id, deferral_id
            EXCEPT
            SELECT account_id, contact_id, project_id, cost_code_id, deferral_id,
                   SUM(credit_cents), SUM(debit_cents)
            FROM journal_line WHERE entry_id = NEW.reverses_entry_id
            GROUP BY account_id, contact_id, project_id, cost_code_id, deferral_id
        )
    ) THEN RAISE(ABORT, 'A reversal must mirror the original entry exactly') END;
END;

-- Area 13 / owner 2026-12-01 00:20: the database itself also refuses a post into a locked area, a post dated on or
-- before a Special cutoff, and a post to an inactive account. Guards only: no workflow, nothing is written (Q-X4).
-- The area is journal_entry.lock_area_code, set by the service that makes the entry; no area, no post. Account locks
-- (period_lock kind Account) are checked against the entry's lines.
CREATE TRIGGER journal_entry_post_refuse_no_area
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND NEW.lock_area_code IS NULL
BEGIN
    SELECT RAISE(ABORT, 'Cannot post: the entry has no area');
END;

CREATE TRIGGER journal_entry_post_refuse_locked_area
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0
 AND EXISTS (SELECT 1 FROM period_lock AS pl
             WHERE pl.period_id = NEW.period_id AND pl.kind = 'Area' AND pl.unlocked_at IS NULL
               AND pl.area_code = NEW.lock_area_code)
BEGIN
    SELECT RAISE(ABORT, 'Cannot post: this area is locked for the period');
END;

CREATE TRIGGER journal_entry_post_refuse_locked_account
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0
 AND EXISTS (SELECT 1 FROM journal_line AS l
             JOIN period_lock AS pl ON pl.account_id = l.account_id AND pl.kind = 'Account'
                                   AND pl.unlocked_at IS NULL AND pl.period_id = NEW.period_id
             WHERE l.entry_id = NEW.entry_id)
BEGIN
    SELECT RAISE(ABORT, 'Cannot post: a line uses an account locked for the period');
END;

CREATE TRIGGER journal_entry_post_refuse_after_cutoff
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0
 AND NEW.entry_date <= (SELECT books_closed_through FROM company_settings WHERE id = 1)
 AND COALESCE((SELECT is_adjustment_period FROM fiscal_period WHERE period_id = NEW.period_id), 0) = 0
BEGIN
    SELECT RAISE(ABORT, 'Cannot post: the entry date is on or before the books-closed-through date');
END;

CREATE TRIGGER journal_entry_post_refuse_inactive_account
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0
 AND EXISTS (SELECT 1 FROM journal_line AS l JOIN account AS a ON a.account_id = l.account_id
             WHERE l.entry_id = NEW.entry_id AND a.is_active = 0)
BEGIN
    SELECT RAISE(ABORT, 'Cannot post: a line uses an inactive account');
END;

-- Area 12 amendment (owner 2026-12-01 01:05): an entry the rules post by themselves (origin 'Rule') needs the
-- company control on, the switch on for each bank or card account it moves, every one of those accounts active
-- (owner 2026-12-01 13:50), and an amount within each account's limit.
-- Guards only. The open-period condition is Area 13's triggers; "never when the approval matrix would require
-- approval" stays in the service, which does not offer a post that needs one.
-- An entry with origin 'Rule' keeps it for good, on a draft or as it posts (owner 2026-12-01 15:10, 20:05), so the
-- guards below, which read the new origin, always run on it. An entry of another origin may still be relabelled; once
-- it is 'Rule', it stays 'Rule'.
CREATE TRIGGER journal_entry_rule_origin_frozen
BEFORE UPDATE OF origin ON journal_entry
WHEN OLD.origin = 'Rule' AND NEW.origin IS NOT 'Rule'
BEGIN
    SELECT RAISE(ABORT, 'An entry made by a rule keeps its origin');
END;

CREATE TRIGGER journal_entry_post_rule_control_off
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND NEW.origin = 'Rule'
 AND COALESCE((SELECT rules_based_posting FROM company_settings WHERE id = 1), 0) = 0
BEGIN
    SELECT RAISE(ABORT, 'Cannot post by rule: rules-based posting is turned off for the company');
END;

CREATE TRIGGER journal_entry_post_rule_account_off
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND NEW.origin = 'Rule'
 AND (NOT EXISTS (SELECT 1 FROM journal_line AS l JOIN bank_account AS b ON b.account_id = l.account_id
                  WHERE l.entry_id = NEW.entry_id)
      OR EXISTS (SELECT 1 FROM journal_line AS l JOIN bank_account AS b ON b.account_id = l.account_id
                 WHERE l.entry_id = NEW.entry_id AND b.rules_posting_enabled = 0))
BEGIN
    SELECT RAISE(ABORT, 'Cannot post by rule: rules-based posting is not turned on for this bank or card account');
END;

CREATE TRIGGER journal_entry_post_rule_account_inactive
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND NEW.origin = 'Rule'
 AND EXISTS (SELECT 1 FROM journal_line AS l JOIN bank_account AS b ON b.account_id = l.account_id
             WHERE l.entry_id = NEW.entry_id AND b.is_active = 0)
BEGIN
    SELECT RAISE(ABORT, 'Cannot post by rule: a line uses an inactive bank or card account');
END;

-- The limit is per entry (owner 2026-12-01 13:50): the entry's lines on each account are added up, debits and credits
-- alike, and each total is compared with that account's own limit.
CREATE TRIGGER journal_entry_post_rule_over_limit
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND NEW.origin = 'Rule'
 AND EXISTS (SELECT 1 FROM bank_account AS b
             WHERE (SELECT SUM(l.debit_cents + l.credit_cents) FROM journal_line AS l
                    WHERE l.entry_id = NEW.entry_id AND l.account_id = b.account_id) > b.rules_posting_limit_cents)
BEGIN
    SELECT RAISE(ABORT, 'Cannot post by rule: the amount is over this account''s limit');
END;

-- Area 13: a Special cutoff is linked to the fiscal period that contains its date.
CREATE TRIGGER period_status_history_cutoff_in_period
BEFORE INSERT ON period_status_history
WHEN NEW.action = 'Special cutoff'
 AND NOT EXISTS (SELECT 1 FROM fiscal_period WHERE period_id = NEW.period_id
                 AND NEW.cutoff_date BETWEEN start_date AND end_date)
BEGIN
    SELECT RAISE(ABORT, 'A special cutoff date must fall inside its fiscal period');
END;

CREATE TRIGGER entry_number_sequence_step
BEFORE UPDATE ON entry_number_sequence
BEGIN
    SELECT CASE WHEN NEW.id IS NOT OLD.id OR NEW.last_number IS NOT OLD.last_number + 1
        THEN RAISE(ABORT, 'The entry number counter only moves forward by one') END;
    SELECT CASE WHEN OLD.last_number IS NOT (SELECT COALESCE(MAX(entry_number), 0) FROM journal_entry)
        THEN RAISE(ABORT, 'The current entry number has not been used yet') END;
END;

CREATE TRIGGER entry_number_sequence_no_delete
BEFORE DELETE ON entry_number_sequence
BEGIN
    SELECT RAISE(ABORT, 'The entry number counter cannot be deleted');
END;

-- Posted records are locked (CLAUDE.md rule 8). A posted entry cannot be
-- unposted or edited; the only allowed change is marking it void, and only
-- when a posted reversing entry with reason 'Void' exists. Corrections are
-- reversing entries, never edits or deletes.

CREATE TRIGGER journal_entry_lock_posted
BEFORE UPDATE ON journal_entry
WHEN OLD.is_posted = 1
BEGIN
    SELECT CASE WHEN NEW.is_posted IS NOT 1
        THEN RAISE(ABORT, 'Posted journal entries cannot be unposted; post a reversing entry') END;
    SELECT CASE WHEN NOT (
        OLD.is_void = 0 AND NEW.is_void = 1
        AND EXISTS (
            SELECT 1 FROM journal_entry AS reversal
            WHERE reversal.reverses_entry_id = OLD.entry_id
              AND reversal.reversal_reason = 'Void'
              AND reversal.is_posted = 1
        )
        AND NEW.entry_id IS OLD.entry_id
        AND NEW.entry_date IS OLD.entry_date
        AND NEW.period_id IS OLD.period_id
        AND NEW.reference IS OLD.reference
        AND NEW.description IS OLD.description
        AND NEW.source IS OLD.source
        AND NEW.reverses_entry_id IS OLD.reverses_entry_id
        AND NEW.reversal_reason IS OLD.reversal_reason
        AND NEW.created_by IS OLD.created_by
        AND NEW.created_at IS OLD.created_at
        AND NEW.entry_number IS OLD.entry_number
        AND NEW.posted_by IS OLD.posted_by
        AND NEW.posted_at IS OLD.posted_at
        AND NEW.approved_by IS OLD.approved_by
        AND NEW.approved_at IS OLD.approved_at
        AND NEW.origin IS OLD.origin
        AND NEW.lock_area_code IS OLD.lock_area_code
        AND NEW.auto_reverse_date IS OLD.auto_reverse_date
        AND NEW.reversal_note IS OLD.reversal_note
        AND NEW.chain_version IS OLD.chain_version
        AND NEW.chain_key_id IS OLD.chain_key_id
        AND NEW.chain_prev_hash IS OLD.chain_prev_hash
        AND NEW.chain_hash IS OLD.chain_hash
    ) THEN RAISE(ABORT, 'Posted journal entries cannot be changed; void them by posting a Void reversal') END;
END;

-- Area 12 (Q1 A): the cleared state moved to bank_line_clearing, so a posted line has no editable column at all.
CREATE TRIGGER journal_line_lock_update_posted
BEFORE UPDATE ON journal_line
WHEN EXISTS (SELECT 1 FROM journal_entry WHERE entry_id IN (OLD.entry_id, NEW.entry_id) AND is_posted = 1)
BEGIN SELECT RAISE(ABORT, 'Posted journal entries cannot be changed'); END;

-- Area 12 (Q8 A): once a reconciliation has been Finished, its id, account, beginning balance, statement date and
-- statement balance never change, and its finish record (finished_at, finished_by) is never cleared; finishing again
-- writes a new one (owner 2026-12-01 13:50). State moves are service rules (H4).
CREATE TRIGGER bank_reconciliation_lock
BEFORE UPDATE ON bank_reconciliation
WHEN OLD.finished_at IS NOT NULL
 AND (NEW.bank_account_id IS NOT OLD.bank_account_id
      OR NEW.beginning_balance_cents IS NOT OLD.beginning_balance_cents
      OR NEW.statement_date IS NOT OLD.statement_date
      OR NEW.statement_balance_cents IS NOT OLD.statement_balance_cents
      OR NEW.recon_id IS NOT OLD.recon_id
      OR COALESCE(trim(NEW.finished_at), '') = ''
      OR NEW.finished_by IS NULL)
BEGIN
    SELECT RAISE(ABORT, 'A finished bank reconciliation cannot be changed');
END;

CREATE TRIGGER bank_reconciliation_lock_delete
BEFORE DELETE ON bank_reconciliation
WHEN OLD.finished_at IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'A finished bank reconciliation cannot be deleted');
END;

-- Area 12 (Q8 A): the clearing rows of a Finished reconciliation change only by an unmatch (back to Not cleared,
-- no reconciliation) or after the reconciliation has left Finished (an undo or a period reopen moves it first). No
-- row joins a Finished reconciliation, by insert or by update (owner 2026-12-01 13:50).
CREATE TRIGGER bank_line_clearing_finished_lock
BEFORE UPDATE ON bank_line_clearing
WHEN (EXISTS (SELECT 1 FROM bank_reconciliation WHERE recon_id = OLD.recon_id AND state = 'Finished')
      AND NOT (NEW.state = 'Not cleared' AND NEW.recon_id IS NULL))
  OR EXISTS (SELECT 1 FROM bank_reconciliation WHERE recon_id = NEW.recon_id AND state = 'Finished')
BEGIN
    SELECT RAISE(ABORT, 'Lines of a finished bank reconciliation cannot change');
END;

CREATE TRIGGER bank_line_clearing_finished_lock_insert
BEFORE INSERT ON bank_line_clearing
WHEN EXISTS (SELECT 1 FROM bank_reconciliation WHERE recon_id = NEW.recon_id AND state = 'Finished')
BEGIN
    SELECT RAISE(ABORT, 'Lines cannot be added to a finished bank reconciliation');
END;

CREATE TRIGGER bank_line_clearing_finished_lock_delete
BEFORE DELETE ON bank_line_clearing
WHEN OLD.recon_id IS NOT NULL
 AND EXISTS (SELECT 1 FROM bank_reconciliation WHERE recon_id = OLD.recon_id AND state = 'Finished')
BEGIN
    SELECT RAISE(ABORT, 'Lines of a finished bank reconciliation cannot be deleted');
END;

CREATE TRIGGER journal_line_dimension_lock_insert
BEFORE INSERT ON journal_line_dimension
WHEN EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id
             WHERE l.line_id = NEW.line_id AND e.is_posted = 1)
BEGIN SELECT RAISE(ABORT, 'Posted journal entries cannot be changed'); END;

CREATE TRIGGER journal_line_dimension_lock_update
BEFORE UPDATE ON journal_line_dimension
WHEN EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id
             WHERE l.line_id IN (OLD.line_id, NEW.line_id) AND e.is_posted = 1)
BEGIN SELECT RAISE(ABORT, 'Posted journal entries cannot be changed'); END;

CREATE TRIGGER journal_line_dimension_lock_delete
BEFORE DELETE ON journal_line_dimension
WHEN EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id
             WHERE l.line_id = OLD.line_id AND e.is_posted = 1)
BEGIN SELECT RAISE(ABORT, 'Posted journal entries cannot be changed'); END;

CREATE TRIGGER account_lock_after_posting
BEFORE UPDATE OF type_id, parent_id, control_type, normal_balance ON account
WHEN (NEW.type_id IS NOT OLD.type_id
      OR NEW.parent_id IS NOT OLD.parent_id OR NEW.control_type IS NOT OLD.control_type
      OR NEW.normal_balance IS NOT OLD.normal_balance)
 AND EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id
             WHERE l.account_id = OLD.account_id AND e.is_posted = 1)
BEGIN
    SELECT RAISE(ABORT, 'An account with posted entries keeps its type, parent, control type and normal balance; its name and number can still change');
END;

CREATE TRIGGER invoice_series_step
BEFORE UPDATE OF last_number ON invoice_series
WHEN NEW.last_number IS NOT OLD.last_number AND NEW.last_number IS NOT OLD.last_number + 1
BEGIN
    SELECT RAISE(ABORT, 'An invoice series counter only moves forward by one');
END;

CREATE TRIGGER invoice_series_lock_after_use
BEFORE UPDATE ON invoice_series
WHEN EXISTS (SELECT 1 FROM invoice WHERE series_id = OLD.series_id)
 AND NOT (
        NEW.series_id IS OLD.series_id
        AND NEW.document_type IS OLD.document_type
        AND NEW.prefix IS OLD.prefix
        AND NEW.registered_from IS OLD.registered_from
        AND NEW.registered_to IS OLD.registered_to
        AND NEW.authority_ref IS OLD.authority_ref
        AND NEW.valid_until IS OLD.valid_until
 )
BEGIN
    SELECT RAISE(ABORT, 'A used invoice series keeps its type, prefix, range and authority; start a new series instead');
END;

CREATE TRIGGER invoice_insert_as_draft
BEFORE INSERT ON invoice
WHEN NEW.status IS NOT 'Draft' OR NEW.entry_id IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'Create invoices as Draft without a journal entry, add lines, then send');
END;

CREATE TRIGGER invoice_leave_draft
BEFORE UPDATE OF status ON invoice
WHEN OLD.status = 'Draft' AND NEW.status IS NOT 'Draft'
BEGIN
    SELECT CASE WHEN NEW.contact_id IS NULL
        THEN RAISE(ABORT, 'An invoice needs a contact before it leaves Draft') END;
    SELECT CASE WHEN NEW.invoice_number IS NULL
        THEN RAISE(ABORT, 'An invoice needs a number before it leaves Draft') END;
    SELECT CASE WHEN NEW.subtotal_cents IS NOT (
        SELECT COALESCE(SUM(CAST(ROUND(COALESCE(quantity, 0) * COALESCE(unit_price_hundredth_cents, 0) / 100.0)
                         AS INTEGER)), 0)
        FROM invoice_line WHERE invoice_id = NEW.invoice_id
    ) THEN RAISE(ABORT, 'subtotal_cents must equal the sum of the invoice lines') END;
    SELECT CASE WHEN NEW.ledger_side = 'Sales' AND NOT EXISTS (
        SELECT 1 FROM invoice_series AS s
        WHERE s.series_id = NEW.series_id
          AND s.is_active = 1
          AND s.document_type = NEW.invoice_type
          AND s.last_number = NEW.sequence_number
          AND (s.registered_from IS NULL OR NEW.sequence_number BETWEEN s.registered_from AND s.registered_to)
          AND (s.valid_until IS NULL OR NEW.issue_date <= s.valid_until)
          AND NEW.invoice_number = s.prefix || printf('%06d', NEW.sequence_number)
    ) THEN RAISE(ABORT, 'Sales documents take the next number of an active, registered invoice series when they leave Draft') END;
END;

CREATE TRIGGER invoice_lock
BEFORE UPDATE ON invoice
BEGIN
    SELECT CASE WHEN NEW.entry_id IS NOT OLD.entry_id AND NOT (
        OLD.entry_id IS NULL AND OLD.status = 'Draft' AND NEW.status = 'Sent'
    ) THEN RAISE(ABORT, 'Invoice entry_id is set only when the invoice moves from Draft to Sent') END;
    SELECT CASE WHEN (OLD.status IS NOT 'Draft' OR OLD.entry_id IS NOT NULL) AND NOT (
        NEW.invoice_id IS OLD.invoice_id
        AND NEW.invoice_type IS OLD.invoice_type
        AND NEW.contact_id IS OLD.contact_id
        AND NEW.project_id IS OLD.project_id
        AND NEW.subscription_id IS OLD.subscription_id
        AND NEW.invoice_number IS OLD.invoice_number
        AND NEW.issue_date IS OLD.issue_date
        AND NEW.due_date IS OLD.due_date
        AND NEW.terms IS OLD.terms
        AND NEW.currency IS OLD.currency
        AND NEW.exchange_rate IS OLD.exchange_rate
        AND NEW.subtotal_cents IS OLD.subtotal_cents
        AND NEW.vatable_sales_cents IS OLD.vatable_sales_cents
        AND NEW.vat_exempt_sales_cents IS OLD.vat_exempt_sales_cents
        AND NEW.zero_rated_sales_cents IS OLD.zero_rated_sales_cents
        AND NEW.tax_cents IS OLD.tax_cents
        AND NEW.cwt_rate IS OLD.cwt_rate
        AND NEW.cwt_amount_cents IS OLD.cwt_amount_cents
        AND NEW.total_cents IS OLD.total_cents
        AND NEW.retainage_cents IS OLD.retainage_cents
        AND (NEW.is_eis_transmitted IS OLD.is_eis_transmitted
             OR (OLD.is_eis_transmitted = 0 AND NEW.is_eis_transmitted = 1))
        AND NEW.entry_id IS OLD.entry_id
        AND NEW.batch_id IS OLD.batch_id
        AND NEW.external_ref IS OLD.external_ref
        AND NEW.ledger_side IS OLD.ledger_side
        AND NEW.series_id IS OLD.series_id
        AND NEW.sequence_number IS OLD.sequence_number
        AND NEW.voucher_number IS OLD.voucher_number
        AND NEW.revision_no IS OLD.revision_no
        AND NEW.supersedes_id IS OLD.supersedes_id
        AND NEW.memo IS OLD.memo
        AND NEW.is_opening IS OLD.is_opening
        AND NEW.payment_term_id IS OLD.payment_term_id
        -- Recorded once after the document leaves Draft: when and to whom it was sent, and why it was voided.
        AND (NEW.sent_at IS OLD.sent_at OR OLD.sent_at IS NULL)
        AND (NEW.sent_to IS OLD.sent_to OR OLD.sent_to IS NULL)
        AND (NEW.void_reason IS OLD.void_reason OR OLD.void_reason IS NULL)
    ) THEN RAISE(ABORT, 'Sent or posted invoices cannot be changed; issue a credit memo') END;
END;

CREATE TRIGGER invoice_one_document_per_entry_insert
BEFORE INSERT ON invoice
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM payment WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM deferral_schedule_line WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM poc_snapshot WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER invoice_one_document_per_entry_update
BEFORE UPDATE OF entry_id ON invoice
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM payment WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM deferral_schedule_line WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM poc_snapshot WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER payment_one_document_per_entry_insert
BEFORE INSERT ON payment
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM invoice WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM deferral_schedule_line WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM poc_snapshot WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER payment_one_document_per_entry_update
BEFORE UPDATE OF entry_id ON payment
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM invoice WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM deferral_schedule_line WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM poc_snapshot WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER deferral_schedule_line_one_document_per_entry_insert
BEFORE INSERT ON deferral_schedule_line
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM invoice WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM payment WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM poc_snapshot WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER deferral_schedule_line_one_document_per_entry_update
BEFORE UPDATE OF entry_id ON deferral_schedule_line
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM invoice WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM payment WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM poc_snapshot WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER poc_snapshot_one_document_per_entry_insert
BEFORE INSERT ON poc_snapshot
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM invoice WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM payment WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM deferral_schedule_line WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER poc_snapshot_one_document_per_entry_update
BEFORE UPDATE OF entry_id ON poc_snapshot
WHEN NEW.entry_id IS NOT NULL AND (
       EXISTS (SELECT 1 FROM invoice WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM payment WHERE entry_id = NEW.entry_id)
    OR EXISTS (SELECT 1 FROM deferral_schedule_line WHERE entry_id = NEW.entry_id)
)
BEGIN
    SELECT RAISE(ABORT, 'A journal entry belongs to one source document');
END;

CREATE TRIGGER audit_journal_entry_insert
AFTER INSERT ON journal_entry
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'journal_entry', NEW.entry_id,
        'Insert',
        NULL,
        json_object(
            'entry_id', NEW.entry_id,
            'entry_date', NEW.entry_date,
            'period_id', NEW.period_id,
            'reference', NEW.reference,
            'description', NEW.description,
            'source', NEW.source,
            'is_posted', NEW.is_posted,
            'is_void', NEW.is_void,
            'reverses_entry_id', NEW.reverses_entry_id,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'reversal_reason', NEW.reversal_reason,
            'entry_number', NEW.entry_number,
            'posted_by', NEW.posted_by,
            'posted_at', NEW.posted_at,
            'approved_by', NEW.approved_by,
            'approved_at', NEW.approved_at,
            'origin', NEW.origin,
            'auto_reverse_date', NEW.auto_reverse_date,
            'lock_area_code', NEW.lock_area_code,
            'reversal_note', NEW.reversal_note,
            'chain_version', NEW.chain_version,
            'chain_key_id', NEW.chain_key_id,
            'chain_prev_hash', NEW.chain_prev_hash,
            'chain_hash', NEW.chain_hash),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_journal_entry_update
AFTER UPDATE ON journal_entry
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'journal_entry', NEW.entry_id,
        CASE WHEN OLD.is_posted = 0 AND NEW.is_posted = 1 THEN 'Post'
             WHEN OLD.is_void = 0 AND NEW.is_void = 1 THEN 'Void'
             ELSE 'Update' END,
        json_object(
            'entry_id', OLD.entry_id,
            'entry_date', OLD.entry_date,
            'period_id', OLD.period_id,
            'reference', OLD.reference,
            'description', OLD.description,
            'source', OLD.source,
            'is_posted', OLD.is_posted,
            'is_void', OLD.is_void,
            'reverses_entry_id', OLD.reverses_entry_id,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'reversal_reason', OLD.reversal_reason,
            'entry_number', OLD.entry_number,
            'posted_by', OLD.posted_by,
            'posted_at', OLD.posted_at,
            'approved_by', OLD.approved_by,
            'approved_at', OLD.approved_at,
            'origin', OLD.origin,
            'auto_reverse_date', OLD.auto_reverse_date,
            'lock_area_code', OLD.lock_area_code,
            'reversal_note', OLD.reversal_note,
            'chain_version', OLD.chain_version,
            'chain_key_id', OLD.chain_key_id,
            'chain_prev_hash', OLD.chain_prev_hash,
            'chain_hash', OLD.chain_hash),
        CASE WHEN OLD.is_posted = 0 AND NEW.is_posted = 1 THEN json_insert(json_object(
            'entry_id', NEW.entry_id,
            'entry_date', NEW.entry_date,
            'period_id', NEW.period_id,
            'reference', NEW.reference,
            'description', NEW.description,
            'source', NEW.source,
            'is_posted', NEW.is_posted,
            'is_void', NEW.is_void,
            'reverses_entry_id', NEW.reverses_entry_id,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'reversal_reason', NEW.reversal_reason,
            'entry_number', NEW.entry_number,
            'posted_by', NEW.posted_by,
            'posted_at', NEW.posted_at,
            'approved_by', NEW.approved_by,
            'approved_at', NEW.approved_at,
            'origin', NEW.origin,
            'auto_reverse_date', NEW.auto_reverse_date,
            'lock_area_code', NEW.lock_area_code,
            'reversal_note', NEW.reversal_note,
            'chain_version', NEW.chain_version,
            'chain_key_id', NEW.chain_key_id,
            'chain_prev_hash', NEW.chain_prev_hash,
            'chain_hash', NEW.chain_hash),
            '$.lines', json((SELECT json_group_array(json_object(
                    'line_id', l.line_id,
                    'entry_id', l.entry_id,
                    'account_id', l.account_id,
                    'debit_cents', l.debit_cents,
                    'credit_cents', l.credit_cents,
                    'memo', l.memo,
                    'contact_id', l.contact_id,
                    'project_id', l.project_id,
                    'cost_code_id', l.cost_code_id,
                    'deferral_id', l.deferral_id,
                    'batch_id', l.batch_id,
                    'is_retainage_line', l.is_retainage_line,
                    'external_ref', l.external_ref,
                    'is_control_override', l.is_control_override,
                    'is_rounding_adjustment', l.is_rounding_adjustment,
                    'entity_id', l.entity_id,
                    'clearing_id', l.clearing_id))
                FROM journal_line AS l WHERE l.entry_id = NEW.entry_id)))
        ELSE json_object(
            'entry_id', NEW.entry_id,
            'entry_date', NEW.entry_date,
            'period_id', NEW.period_id,
            'reference', NEW.reference,
            'description', NEW.description,
            'source', NEW.source,
            'is_posted', NEW.is_posted,
            'is_void', NEW.is_void,
            'reverses_entry_id', NEW.reverses_entry_id,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'reversal_reason', NEW.reversal_reason,
            'entry_number', NEW.entry_number,
            'posted_by', NEW.posted_by,
            'posted_at', NEW.posted_at,
            'approved_by', NEW.approved_by,
            'approved_at', NEW.approved_at,
            'origin', NEW.origin,
            'auto_reverse_date', NEW.auto_reverse_date,
            'lock_area_code', NEW.lock_area_code,
            'reversal_note', NEW.reversal_note,
            'chain_version', NEW.chain_version,
            'chain_key_id', NEW.chain_key_id,
            'chain_prev_hash', NEW.chain_prev_hash,
            'chain_hash', NEW.chain_hash) END,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_journal_entry_delete
AFTER DELETE ON journal_entry
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'journal_entry', OLD.entry_id,
        'Delete',
        json_object(
            'entry_id', OLD.entry_id,
            'entry_date', OLD.entry_date,
            'period_id', OLD.period_id,
            'reference', OLD.reference,
            'description', OLD.description,
            'source', OLD.source,
            'is_posted', OLD.is_posted,
            'is_void', OLD.is_void,
            'reverses_entry_id', OLD.reverses_entry_id,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'reversal_reason', OLD.reversal_reason,
            'entry_number', OLD.entry_number,
            'posted_by', OLD.posted_by,
            'posted_at', OLD.posted_at,
            'approved_by', OLD.approved_by,
            'approved_at', OLD.approved_at,
            'origin', OLD.origin,
            'auto_reverse_date', OLD.auto_reverse_date,
            'lock_area_code', OLD.lock_area_code,
            'reversal_note', OLD.reversal_note,
            'chain_version', OLD.chain_version,
            'chain_key_id', OLD.chain_key_id,
            'chain_prev_hash', OLD.chain_prev_hash,
            'chain_hash', OLD.chain_hash),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_fiscal_period_insert
AFTER INSERT ON fiscal_period
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'fiscal_period', NEW.period_id,
        'Insert',
        NULL,
        json_object(
            'period_id', NEW.period_id,
            'name', NEW.name,
            'start_date', NEW.start_date,
            'end_date', NEW.end_date,
            'is_closed', NEW.is_closed,
            'closed_at', NEW.closed_at,
            'closed_by', NEW.closed_by,
            'fiscal_year_id', NEW.fiscal_year_id,
            'period_number', NEW.period_number,
            'is_adjustment_period', NEW.is_adjustment_period,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_fiscal_period_update
AFTER UPDATE ON fiscal_period
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'fiscal_period', NEW.period_id,
        'Update',
        json_object(
            'period_id', OLD.period_id,
            'name', OLD.name,
            'start_date', OLD.start_date,
            'end_date', OLD.end_date,
            'is_closed', OLD.is_closed,
            'closed_at', OLD.closed_at,
            'closed_by', OLD.closed_by,
            'fiscal_year_id', OLD.fiscal_year_id,
            'period_number', OLD.period_number,
            'is_adjustment_period', OLD.is_adjustment_period,
            'row_version', OLD.row_version),
        json_object(
            'period_id', NEW.period_id,
            'name', NEW.name,
            'start_date', NEW.start_date,
            'end_date', NEW.end_date,
            'is_closed', NEW.is_closed,
            'closed_at', NEW.closed_at,
            'closed_by', NEW.closed_by,
            'fiscal_year_id', NEW.fiscal_year_id,
            'period_number', NEW.period_number,
            'is_adjustment_period', NEW.is_adjustment_period,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_fiscal_period_delete
AFTER DELETE ON fiscal_period
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'fiscal_period', OLD.period_id,
        'Delete',
        json_object(
            'period_id', OLD.period_id,
            'name', OLD.name,
            'start_date', OLD.start_date,
            'end_date', OLD.end_date,
            'is_closed', OLD.is_closed,
            'closed_at', OLD.closed_at,
            'closed_by', OLD.closed_by,
            'fiscal_year_id', OLD.fiscal_year_id,
            'period_number', OLD.period_number,
            'is_adjustment_period', OLD.is_adjustment_period,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_account_insert
AFTER INSERT ON account
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'account', NEW.account_id,
        'Insert',
        NULL,
        json_object(
            'account_id', NEW.account_id,
            'code', NEW.code,
            'name', NEW.name,
            'type_id', NEW.type_id,
            'parent_id', NEW.parent_id,
            'is_postable', NEW.is_postable,
            'is_active', NEW.is_active,
            'is_deferral_account', NEW.is_deferral_account,
            'control_type', NEW.control_type,
            'subtype', NEW.subtype,
            'normal_balance', NEW.normal_balance,
            'is_tax_strategy_only', NEW.is_tax_strategy_only,
            'track_clearing_id', NEW.track_clearing_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_account_update
AFTER UPDATE ON account
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'account', NEW.account_id,
        'Update',
        json_object(
            'account_id', OLD.account_id,
            'code', OLD.code,
            'name', OLD.name,
            'type_id', OLD.type_id,
            'parent_id', OLD.parent_id,
            'is_postable', OLD.is_postable,
            'is_active', OLD.is_active,
            'is_deferral_account', OLD.is_deferral_account,
            'control_type', OLD.control_type,
            'subtype', OLD.subtype,
            'normal_balance', OLD.normal_balance,
            'is_tax_strategy_only', OLD.is_tax_strategy_only,
            'track_clearing_id', OLD.track_clearing_id),
        json_object(
            'account_id', NEW.account_id,
            'code', NEW.code,
            'name', NEW.name,
            'type_id', NEW.type_id,
            'parent_id', NEW.parent_id,
            'is_postable', NEW.is_postable,
            'is_active', NEW.is_active,
            'is_deferral_account', NEW.is_deferral_account,
            'control_type', NEW.control_type,
            'subtype', NEW.subtype,
            'normal_balance', NEW.normal_balance,
            'is_tax_strategy_only', NEW.is_tax_strategy_only,
            'track_clearing_id', NEW.track_clearing_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_account_delete
AFTER DELETE ON account
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'account', OLD.account_id,
        'Delete',
        json_object(
            'account_id', OLD.account_id,
            'code', OLD.code,
            'name', OLD.name,
            'type_id', OLD.type_id,
            'parent_id', OLD.parent_id,
            'is_postable', OLD.is_postable,
            'is_active', OLD.is_active,
            'is_deferral_account', OLD.is_deferral_account,
            'control_type', OLD.control_type,
            'subtype', OLD.subtype,
            'normal_balance', OLD.normal_balance,
            'is_tax_strategy_only', OLD.is_tax_strategy_only,
            'track_clearing_id', OLD.track_clearing_id),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_invoice_insert
AFTER INSERT ON invoice
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'invoice', NEW.invoice_id,
        'Insert',
        NULL,
        json_object(
            'invoice_id', NEW.invoice_id,
            'invoice_type', NEW.invoice_type,
            'contact_id', NEW.contact_id,
            'project_id', NEW.project_id,
            'subscription_id', NEW.subscription_id,
            'invoice_number', NEW.invoice_number,
            'issue_date', NEW.issue_date,
            'due_date', NEW.due_date,
            'terms', NEW.terms,
            'status', NEW.status,
            'currency', NEW.currency,
            'exchange_rate', NEW.exchange_rate,
            'subtotal_cents', NEW.subtotal_cents,
            'vatable_sales_cents', NEW.vatable_sales_cents,
            'vat_exempt_sales_cents', NEW.vat_exempt_sales_cents,
            'zero_rated_sales_cents', NEW.zero_rated_sales_cents,
            'tax_cents', NEW.tax_cents,
            'cwt_rate', NEW.cwt_rate,
            'cwt_amount_cents', NEW.cwt_amount_cents,
            'total_cents', NEW.total_cents,
            'retainage_cents', NEW.retainage_cents,
            'is_eis_transmitted', NEW.is_eis_transmitted,
            'entry_id', NEW.entry_id,
            'batch_id', NEW.batch_id,
            'external_ref', NEW.external_ref,
            'ledger_side', NEW.ledger_side,
            'series_id', NEW.series_id,
            'sequence_number', NEW.sequence_number,
            'voucher_number', NEW.voucher_number,
            'revision_no', NEW.revision_no,
            'supersedes_id', NEW.supersedes_id,
            'sent_at', NEW.sent_at,
            'sent_to', NEW.sent_to,
            'void_reason', NEW.void_reason,
            'memo', NEW.memo,
            'is_opening', NEW.is_opening,
            'payment_term_id', NEW.payment_term_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_invoice_update
AFTER UPDATE ON invoice
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'invoice', NEW.invoice_id,
        'Update',
        json_object(
            'invoice_id', OLD.invoice_id,
            'invoice_type', OLD.invoice_type,
            'contact_id', OLD.contact_id,
            'project_id', OLD.project_id,
            'subscription_id', OLD.subscription_id,
            'invoice_number', OLD.invoice_number,
            'issue_date', OLD.issue_date,
            'due_date', OLD.due_date,
            'terms', OLD.terms,
            'status', OLD.status,
            'currency', OLD.currency,
            'exchange_rate', OLD.exchange_rate,
            'subtotal_cents', OLD.subtotal_cents,
            'vatable_sales_cents', OLD.vatable_sales_cents,
            'vat_exempt_sales_cents', OLD.vat_exempt_sales_cents,
            'zero_rated_sales_cents', OLD.zero_rated_sales_cents,
            'tax_cents', OLD.tax_cents,
            'cwt_rate', OLD.cwt_rate,
            'cwt_amount_cents', OLD.cwt_amount_cents,
            'total_cents', OLD.total_cents,
            'retainage_cents', OLD.retainage_cents,
            'is_eis_transmitted', OLD.is_eis_transmitted,
            'entry_id', OLD.entry_id,
            'batch_id', OLD.batch_id,
            'external_ref', OLD.external_ref,
            'ledger_side', OLD.ledger_side,
            'series_id', OLD.series_id,
            'sequence_number', OLD.sequence_number,
            'voucher_number', OLD.voucher_number,
            'revision_no', OLD.revision_no,
            'supersedes_id', OLD.supersedes_id,
            'sent_at', OLD.sent_at,
            'sent_to', OLD.sent_to,
            'void_reason', OLD.void_reason,
            'memo', OLD.memo,
            'is_opening', OLD.is_opening,
            'payment_term_id', OLD.payment_term_id),
        json_object(
            'invoice_id', NEW.invoice_id,
            'invoice_type', NEW.invoice_type,
            'contact_id', NEW.contact_id,
            'project_id', NEW.project_id,
            'subscription_id', NEW.subscription_id,
            'invoice_number', NEW.invoice_number,
            'issue_date', NEW.issue_date,
            'due_date', NEW.due_date,
            'terms', NEW.terms,
            'status', NEW.status,
            'currency', NEW.currency,
            'exchange_rate', NEW.exchange_rate,
            'subtotal_cents', NEW.subtotal_cents,
            'vatable_sales_cents', NEW.vatable_sales_cents,
            'vat_exempt_sales_cents', NEW.vat_exempt_sales_cents,
            'zero_rated_sales_cents', NEW.zero_rated_sales_cents,
            'tax_cents', NEW.tax_cents,
            'cwt_rate', NEW.cwt_rate,
            'cwt_amount_cents', NEW.cwt_amount_cents,
            'total_cents', NEW.total_cents,
            'retainage_cents', NEW.retainage_cents,
            'is_eis_transmitted', NEW.is_eis_transmitted,
            'entry_id', NEW.entry_id,
            'batch_id', NEW.batch_id,
            'external_ref', NEW.external_ref,
            'ledger_side', NEW.ledger_side,
            'series_id', NEW.series_id,
            'sequence_number', NEW.sequence_number,
            'voucher_number', NEW.voucher_number,
            'revision_no', NEW.revision_no,
            'supersedes_id', NEW.supersedes_id,
            'sent_at', NEW.sent_at,
            'sent_to', NEW.sent_to,
            'void_reason', NEW.void_reason,
            'memo', NEW.memo,
            'is_opening', NEW.is_opening,
            'payment_term_id', NEW.payment_term_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_invoice_delete
AFTER DELETE ON invoice
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'invoice', OLD.invoice_id,
        'Delete',
        json_object(
            'invoice_id', OLD.invoice_id,
            'invoice_type', OLD.invoice_type,
            'contact_id', OLD.contact_id,
            'project_id', OLD.project_id,
            'subscription_id', OLD.subscription_id,
            'invoice_number', OLD.invoice_number,
            'issue_date', OLD.issue_date,
            'due_date', OLD.due_date,
            'terms', OLD.terms,
            'status', OLD.status,
            'currency', OLD.currency,
            'exchange_rate', OLD.exchange_rate,
            'subtotal_cents', OLD.subtotal_cents,
            'vatable_sales_cents', OLD.vatable_sales_cents,
            'vat_exempt_sales_cents', OLD.vat_exempt_sales_cents,
            'zero_rated_sales_cents', OLD.zero_rated_sales_cents,
            'tax_cents', OLD.tax_cents,
            'cwt_rate', OLD.cwt_rate,
            'cwt_amount_cents', OLD.cwt_amount_cents,
            'total_cents', OLD.total_cents,
            'retainage_cents', OLD.retainage_cents,
            'is_eis_transmitted', OLD.is_eis_transmitted,
            'entry_id', OLD.entry_id,
            'batch_id', OLD.batch_id,
            'external_ref', OLD.external_ref,
            'ledger_side', OLD.ledger_side,
            'series_id', OLD.series_id,
            'sequence_number', OLD.sequence_number,
            'voucher_number', OLD.voucher_number,
            'revision_no', OLD.revision_no,
            'supersedes_id', OLD.supersedes_id,
            'sent_at', OLD.sent_at,
            'sent_to', OLD.sent_to,
            'void_reason', OLD.void_reason,
            'memo', OLD.memo,
            'is_opening', OLD.is_opening,
            'payment_term_id', OLD.payment_term_id),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_insert
AFTER INSERT ON payment
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment', NEW.payment_id,
        'Insert',
        NULL,
        json_object(
            'payment_id', NEW.payment_id,
            'direction', NEW.direction,
            'contact_id', NEW.contact_id,
            'payment_date', NEW.payment_date,
            'amount_cents', NEW.amount_cents,
            'currency', NEW.currency,
            'exchange_rate', NEW.exchange_rate,
            'method', NEW.method,
            'bank_account_id', NEW.bank_account_id,
            'entry_id', NEW.entry_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_update
AFTER UPDATE ON payment
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment', NEW.payment_id,
        'Update',
        json_object(
            'payment_id', OLD.payment_id,
            'direction', OLD.direction,
            'contact_id', OLD.contact_id,
            'payment_date', OLD.payment_date,
            'amount_cents', OLD.amount_cents,
            'currency', OLD.currency,
            'exchange_rate', OLD.exchange_rate,
            'method', OLD.method,
            'bank_account_id', OLD.bank_account_id,
            'entry_id', OLD.entry_id),
        json_object(
            'payment_id', NEW.payment_id,
            'direction', NEW.direction,
            'contact_id', NEW.contact_id,
            'payment_date', NEW.payment_date,
            'amount_cents', NEW.amount_cents,
            'currency', NEW.currency,
            'exchange_rate', NEW.exchange_rate,
            'method', NEW.method,
            'bank_account_id', NEW.bank_account_id,
            'entry_id', NEW.entry_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_delete
AFTER DELETE ON payment
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment', OLD.payment_id,
        'Delete',
        json_object(
            'payment_id', OLD.payment_id,
            'direction', OLD.direction,
            'contact_id', OLD.contact_id,
            'payment_date', OLD.payment_date,
            'amount_cents', OLD.amount_cents,
            'currency', OLD.currency,
            'exchange_rate', OLD.exchange_rate,
            'method', OLD.method,
            'bank_account_id', OLD.bank_account_id,
            'entry_id', OLD.entry_id),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_allocation_insert
AFTER INSERT ON payment_allocation
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment_allocation', NEW.allocation_id,
        'Insert',
        NULL,
        json_object(
            'allocation_id', NEW.allocation_id,
            'payment_id', NEW.payment_id,
            'invoice_id', NEW.invoice_id,
            'deferral_id', NEW.deferral_id,
            'amount_applied_cents', NEW.amount_applied_cents,
            'applied_date', NEW.applied_date,
            'credit_memo_id', NEW.credit_memo_id,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'released_at', NEW.released_at,
            'released_by', NEW.released_by,
            'release_reason', NEW.release_reason,
            'application_entry_id', NEW.application_entry_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_allocation_update
AFTER UPDATE ON payment_allocation
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment_allocation', NEW.allocation_id,
        'Update',
        json_object(
            'allocation_id', OLD.allocation_id,
            'payment_id', OLD.payment_id,
            'invoice_id', OLD.invoice_id,
            'deferral_id', OLD.deferral_id,
            'amount_applied_cents', OLD.amount_applied_cents,
            'applied_date', OLD.applied_date,
            'credit_memo_id', OLD.credit_memo_id,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'released_at', OLD.released_at,
            'released_by', OLD.released_by,
            'release_reason', OLD.release_reason,
            'application_entry_id', OLD.application_entry_id),
        json_object(
            'allocation_id', NEW.allocation_id,
            'payment_id', NEW.payment_id,
            'invoice_id', NEW.invoice_id,
            'deferral_id', NEW.deferral_id,
            'amount_applied_cents', NEW.amount_applied_cents,
            'applied_date', NEW.applied_date,
            'credit_memo_id', NEW.credit_memo_id,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'released_at', NEW.released_at,
            'released_by', NEW.released_by,
            'release_reason', NEW.release_reason,
            'application_entry_id', NEW.application_entry_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_allocation_delete
AFTER DELETE ON payment_allocation
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment_allocation', OLD.allocation_id,
        'Delete',
        json_object(
            'allocation_id', OLD.allocation_id,
            'payment_id', OLD.payment_id,
            'invoice_id', OLD.invoice_id,
            'deferral_id', OLD.deferral_id,
            'amount_applied_cents', OLD.amount_applied_cents,
            'applied_date', OLD.applied_date,
            'credit_memo_id', OLD.credit_memo_id,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'released_at', OLD.released_at,
            'released_by', OLD.released_by,
            'release_reason', OLD.release_reason,
            'application_entry_id', OLD.application_entry_id),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_invoice_series_insert
AFTER INSERT ON invoice_series
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'invoice_series', NEW.series_id,
        'Insert',
        NULL,
        json_object(
            'series_id', NEW.series_id,
            'document_type', NEW.document_type,
            'prefix', NEW.prefix,
            'last_number', NEW.last_number,
            'registered_from', NEW.registered_from,
            'registered_to', NEW.registered_to,
            'authority_ref', NEW.authority_ref,
            'valid_until', NEW.valid_until,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_invoice_series_update
AFTER UPDATE ON invoice_series
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'invoice_series', NEW.series_id,
        'Update',
        json_object(
            'series_id', OLD.series_id,
            'document_type', OLD.document_type,
            'prefix', OLD.prefix,
            'last_number', OLD.last_number,
            'registered_from', OLD.registered_from,
            'registered_to', OLD.registered_to,
            'authority_ref', OLD.authority_ref,
            'valid_until', OLD.valid_until,
            'is_active', OLD.is_active),
        json_object(
            'series_id', NEW.series_id,
            'document_type', NEW.document_type,
            'prefix', NEW.prefix,
            'last_number', NEW.last_number,
            'registered_from', NEW.registered_from,
            'registered_to', NEW.registered_to,
            'authority_ref', NEW.authority_ref,
            'valid_until', NEW.valid_until,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_invoice_series_delete
AFTER DELETE ON invoice_series
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'invoice_series', OLD.series_id,
        'Delete',
        json_object(
            'series_id', OLD.series_id,
            'document_type', OLD.document_type,
            'prefix', OLD.prefix,
            'last_number', OLD.last_number,
            'registered_from', OLD.registered_from,
            'registered_to', OLD.registered_to,
            'authority_ref', OLD.authority_ref,
            'valid_until', OLD.valid_until,
            'is_active', OLD.is_active),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_addon_insert
AFTER INSERT ON company_addon
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_addon', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'addon_key', NEW.addon_key,
            'enabled', NEW.enabled,
            'enabled_at', NEW.enabled_at,
            'enabled_by', NEW.enabled_by,
            'addon_version', NEW.addon_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_addon_update
AFTER UPDATE ON company_addon
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_addon', NEW.rowid,
        'Update',
        json_object(
            'addon_key', OLD.addon_key,
            'enabled', OLD.enabled,
            'enabled_at', OLD.enabled_at,
            'enabled_by', OLD.enabled_by,
            'addon_version', OLD.addon_version),
        json_object(
            'addon_key', NEW.addon_key,
            'enabled', NEW.enabled,
            'enabled_at', NEW.enabled_at,
            'enabled_by', NEW.enabled_by,
            'addon_version', NEW.addon_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_addon_delete
AFTER DELETE ON company_addon
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_addon', OLD.rowid,
        'Delete',
        json_object(
            'addon_key', OLD.addon_key,
            'enabled', OLD.enabled,
            'enabled_at', OLD.enabled_at,
            'enabled_by', OLD.enabled_by,
            'addon_version', OLD.addon_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- HA9 (2026-11-17): add-on migration history is audit-logged like any table.
CREATE TRIGGER audit_addon_schema_version_insert
AFTER INSERT ON addon_schema_version
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'addon_schema_version', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'addon_key', NEW.addon_key,
            'version', NEW.version,
            'sha256', NEW.sha256),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_addon_schema_version_update
AFTER UPDATE ON addon_schema_version
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'addon_schema_version', NEW.rowid,
        'Update',
        json_object(
            'addon_key', OLD.addon_key,
            'version', OLD.version,
            'sha256', OLD.sha256),
        json_object(
            'addon_key', NEW.addon_key,
            'version', NEW.version,
            'sha256', NEW.sha256),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_addon_schema_version_delete
AFTER DELETE ON addon_schema_version
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'addon_schema_version', OLD.rowid,
        'Delete',
        json_object(
            'addon_key', OLD.addon_key,
            'version', OLD.version,
            'sha256', OLD.sha256),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER access_event_no_update
BEFORE UPDATE ON access_event
BEGIN
    SELECT RAISE(ABORT, 'access_event is append-only');
END;

CREATE TRIGGER access_event_no_delete
BEFORE DELETE ON access_event
BEGIN
    SELECT RAISE(ABORT, 'access_event is append-only');
END;

-- 2.5 step 4 (R16): approval requests are part of the audit trail. A request is never deleted (a rejected or
-- cancelled one stays); which status changes are allowed is a service rule (H4). approval_action is
-- append-only, so only its insert is audited.
CREATE TRIGGER approval_request_no_delete
BEFORE DELETE ON approval_request
BEGIN
    SELECT RAISE(ABORT, 'approval_request rows are never deleted');
END;

CREATE TRIGGER audit_approval_request_insert
AFTER INSERT ON approval_request
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_request', NEW.request_id,
        'Insert',
        NULL,
        json_object(
            'request_id', NEW.request_id,
            'document_type', NEW.document_type,
            'record_type', NEW.record_type,
            'record_id', NEW.record_id,
            'amount_cents', NEW.amount_cents,
            'policy_id', NEW.policy_id,
            'created_by', NEW.created_by,
            'project_id', NEW.project_id,
            'chain_json', NEW.chain_json,
            'status', NEW.status,
            'submitted_by', NEW.submitted_by,
            'submitted_at', NEW.submitted_at,
            'completed_at', NEW.completed_at,
            'document_digest', NEW.document_digest,
            'change_json', NEW.change_json,
            'agent_run_id', NEW.agent_run_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_request_update
AFTER UPDATE ON approval_request
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_request', NEW.request_id,
        'Update',
        json_object(
            'request_id', OLD.request_id,
            'document_type', OLD.document_type,
            'record_type', OLD.record_type,
            'record_id', OLD.record_id,
            'amount_cents', OLD.amount_cents,
            'policy_id', OLD.policy_id,
            'created_by', OLD.created_by,
            'project_id', OLD.project_id,
            'chain_json', OLD.chain_json,
            'status', OLD.status,
            'submitted_by', OLD.submitted_by,
            'submitted_at', OLD.submitted_at,
            'completed_at', OLD.completed_at,
            'document_digest', OLD.document_digest,
            'change_json', OLD.change_json,
            'agent_run_id', OLD.agent_run_id),
        json_object(
            'request_id', NEW.request_id,
            'document_type', NEW.document_type,
            'record_type', NEW.record_type,
            'record_id', NEW.record_id,
            'amount_cents', NEW.amount_cents,
            'policy_id', NEW.policy_id,
            'created_by', NEW.created_by,
            'project_id', NEW.project_id,
            'chain_json', NEW.chain_json,
            'status', NEW.status,
            'submitted_by', NEW.submitted_by,
            'submitted_at', NEW.submitted_at,
            'completed_at', NEW.completed_at,
            'document_digest', NEW.document_digest,
            'change_json', NEW.change_json,
            'agent_run_id', NEW.agent_run_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_action_insert
AFTER INSERT ON approval_action
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_action', NEW.action_id,
        'Insert',
        NULL,
        json_object(
            'action_id', NEW.action_id,
            'request_id', NEW.request_id,
            'step_no', NEW.step_no,
            'role_code', NEW.role_code,
            'user_id', NEW.user_id,
            'decision', NEW.decision,
            'reason', NEW.reason,
            'self_approved', NEW.self_approved,
            'acted_at', NEW.acted_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER approval_action_no_update
BEFORE UPDATE ON approval_action
BEGIN
    SELECT RAISE(ABORT, 'approval_action is append-only');
END;

CREATE TRIGGER approval_action_no_delete
BEFORE DELETE ON approval_action
BEGIN
    SELECT RAISE(ABORT, 'approval_action is append-only');
END;

-- Admin is protected: it is the one fixed company role and holds every
-- permission, so a company can never lock itself out. Its role row and its
-- grants cannot be changed or removed; inserts stay allowed so a later
-- change can grant Admin new permissions.

CREATE TRIGGER role_admin_no_update
BEFORE UPDATE ON role
WHEN OLD.role_code = 'Admin'
BEGIN
    SELECT RAISE(ABORT, 'The Admin role cannot be changed');
END;

CREATE TRIGGER role_admin_no_delete
BEFORE DELETE ON role
WHEN OLD.role_code = 'Admin'
BEGIN
    SELECT RAISE(ABORT, 'The Admin role cannot be deleted');
END;

CREATE TRIGGER role_permission_admin_no_delete
BEFORE DELETE ON role_permission
WHEN OLD.role_code = 'Admin'
BEGIN
    SELECT RAISE(ABORT, 'Admin permissions cannot be removed');
END;

CREATE TRIGGER role_permission_admin_no_update
BEFORE UPDATE ON role_permission
WHEN OLD.role_code = 'Admin'
BEGIN
    SELECT RAISE(ABORT, 'Admin permissions cannot be changed');
END;

CREATE TRIGGER audit_role_insert
AFTER INSERT ON role
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'role', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'role_code', NEW.role_code,
            'name', NEW.name,
            'is_system', NEW.is_system,
            'is_active', NEW.is_active,
            'project_scope', NEW.project_scope,
            'created_at', NEW.created_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_role_update
AFTER UPDATE ON role
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'role', NEW.rowid,
        'Update',
        json_object(
            'role_code', OLD.role_code,
            'name', OLD.name,
            'is_system', OLD.is_system,
            'is_active', OLD.is_active,
            'project_scope', OLD.project_scope,
            'created_at', OLD.created_at),
        json_object(
            'role_code', NEW.role_code,
            'name', NEW.name,
            'is_system', NEW.is_system,
            'is_active', NEW.is_active,
            'project_scope', NEW.project_scope,
            'created_at', NEW.created_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_role_delete
AFTER DELETE ON role
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'role', OLD.rowid,
        'Delete',
        json_object(
            'role_code', OLD.role_code,
            'name', OLD.name,
            'is_system', OLD.is_system,
            'is_active', OLD.is_active,
            'project_scope', OLD.project_scope,
            'created_at', OLD.created_at),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_role_permission_insert
AFTER INSERT ON role_permission
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'role_permission', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'role_code', NEW.role_code,
            'permission_code', NEW.permission_code),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_role_permission_update
AFTER UPDATE ON role_permission
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'role_permission', NEW.rowid,
        'Update',
        json_object(
            'role_code', OLD.role_code,
            'permission_code', OLD.permission_code),
        json_object(
            'role_code', NEW.role_code,
            'permission_code', NEW.permission_code),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_role_permission_delete
AFTER DELETE ON role_permission
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'role_permission', OLD.rowid,
        'Delete',
        json_object(
            'role_code', OLD.role_code,
            'permission_code', OLD.permission_code),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_limit_insert
AFTER INSERT ON approval_limit
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_limit', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'role_code', NEW.role_code,
            'document_type', NEW.document_type,
            'max_amount_cents', NEW.max_amount_cents),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_limit_update
AFTER UPDATE ON approval_limit
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_limit', NEW.rowid,
        'Update',
        json_object(
            'role_code', OLD.role_code,
            'document_type', OLD.document_type,
            'max_amount_cents', OLD.max_amount_cents),
        json_object(
            'role_code', NEW.role_code,
            'document_type', NEW.document_type,
            'max_amount_cents', NEW.max_amount_cents),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_limit_delete
AFTER DELETE ON approval_limit
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_limit', OLD.rowid,
        'Delete',
        json_object(
            'role_code', OLD.role_code,
            'document_type', OLD.document_type,
            'max_amount_cents', OLD.max_amount_cents),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_user_project_scope_insert
AFTER INSERT ON user_project_scope
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'user_project_scope', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'user_id', NEW.user_id,
            'project_id', NEW.project_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_user_project_scope_update
AFTER UPDATE ON user_project_scope
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'user_project_scope', NEW.rowid,
        'Update',
        json_object(
            'user_id', OLD.user_id,
            'project_id', OLD.project_id),
        json_object(
            'user_id', NEW.user_id,
            'project_id', NEW.project_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_user_project_scope_delete
AFTER DELETE ON user_project_scope
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'user_project_scope', OLD.rowid,
        'Delete',
        json_object(
            'user_id', OLD.user_id,
            'project_id', OLD.project_id),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_policy_insert
AFTER INSERT ON approval_policy
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_policy', NEW.policy_id,
        'Insert',
        NULL,
        json_object(
            'policy_id', NEW.policy_id,
            'name', NEW.name,
            'document_type', NEW.document_type,
            'min_amount_cents', NEW.min_amount_cents,
            'max_amount_cents', NEW.max_amount_cents,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_policy_update
AFTER UPDATE ON approval_policy
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_policy', NEW.policy_id,
        'Update',
        json_object(
            'policy_id', OLD.policy_id,
            'name', OLD.name,
            'document_type', OLD.document_type,
            'min_amount_cents', OLD.min_amount_cents,
            'max_amount_cents', OLD.max_amount_cents,
            'is_active', OLD.is_active),
        json_object(
            'policy_id', NEW.policy_id,
            'name', NEW.name,
            'document_type', NEW.document_type,
            'min_amount_cents', NEW.min_amount_cents,
            'max_amount_cents', NEW.max_amount_cents,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_policy_delete
AFTER DELETE ON approval_policy
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_policy', OLD.policy_id,
        'Delete',
        json_object(
            'policy_id', OLD.policy_id,
            'name', OLD.name,
            'document_type', OLD.document_type,
            'min_amount_cents', OLD.min_amount_cents,
            'max_amount_cents', OLD.max_amount_cents,
            'is_active', OLD.is_active),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_step_insert
AFTER INSERT ON approval_step
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_step', NEW.step_id,
        'Insert',
        NULL,
        json_object(
            'step_id', NEW.step_id,
            'policy_id', NEW.policy_id,
            'step_no', NEW.step_no,
            'role_code', NEW.role_code,
            'required_count', NEW.required_count),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_step_update
AFTER UPDATE ON approval_step
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_step', NEW.step_id,
        'Update',
        json_object(
            'step_id', OLD.step_id,
            'policy_id', OLD.policy_id,
            'step_no', OLD.step_no,
            'role_code', OLD.role_code,
            'required_count', OLD.required_count),
        json_object(
            'step_id', NEW.step_id,
            'policy_id', NEW.policy_id,
            'step_no', NEW.step_no,
            'role_code', NEW.role_code,
            'required_count', NEW.required_count),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_approval_step_delete
AFTER DELETE ON approval_step
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'approval_step', OLD.step_id,
        'Delete',
        json_object(
            'step_id', OLD.step_id,
            'policy_id', OLD.policy_id,
            'step_no', OLD.step_no,
            'role_code', OLD.role_code,
            'required_count', OLD.required_count),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_settings_insert
AFTER INSERT ON company_settings
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_settings', NEW.id,
        'Insert',
        NULL,
        json_object(
            'id', NEW.id,
            'company_name', NEW.company_name,
            'fiscal_year_start', NEW.fiscal_year_start,
            'base_currency', NEW.base_currency,
            'tax_id', NEW.tax_id,
            'branch_code', NEW.branch_code,
            'tax_type', NEW.tax_type,
            'cas_permit_number', NEW.cas_permit_number,
            'next_invoice_number', NEW.next_invoice_number,
            'contract_revenue_acct_id', NEW.contract_revenue_acct_id,
            'contract_cost_acct_id', NEW.contract_cost_acct_id,
            'underbilled_acct_id', NEW.underbilled_acct_id,
            'overbilled_acct_id', NEW.overbilled_acct_id,
            'payroll_clearing_acct_id', NEW.payroll_clearing_acct_id,
            'manual_entry_approval', NEW.manual_entry_approval,
            'manual_entry_approval_threshold_cents', NEW.manual_entry_approval_threshold_cents,
            'require_separate_approver', NEW.require_separate_approver,
            'country', NEW.country,
            'timezone', NEW.timezone,
            'date_format', NEW.date_format,
            'warn_future_days', NEW.warn_future_days,
            'warn_past_days', NEW.warn_past_days,
            'books_closed_through', NEW.books_closed_through,
            'allow_manual_control_je', NEW.allow_manual_control_je,
            'adjustment_periods_enabled', NEW.adjustment_periods_enabled,
            'first_fiscal_year', NEW.first_fiscal_year,
            'ar_acct_id', NEW.ar_acct_id,
            'ap_acct_id', NEW.ap_acct_id,
            'sales_tax_payable_acct_id', NEW.sales_tax_payable_acct_id,
            'default_bank_acct_id', NEW.default_bank_acct_id,
            'retained_earnings_acct_id', NEW.retained_earnings_acct_id,
            'opening_balance_equity_acct_id', NEW.opening_balance_equity_acct_id,
            'undeposited_funds_acct_id', NEW.undeposited_funds_acct_id,
            'retainage_receivable_acct_id', NEW.retainage_receivable_acct_id,
            'retainage_payable_acct_id', NEW.retainage_payable_acct_id,
            'employee_advances_acct_id', NEW.employee_advances_acct_id,
            'prepaid_expenses_acct_id', NEW.prepaid_expenses_acct_id,
            'grni_acct_id', NEW.grni_acct_id,
            'credit_card_clearing_acct_id', NEW.credit_card_clearing_acct_id,
            'use_tax_payable_acct_id', NEW.use_tax_payable_acct_id,
            'unearned_revenue_acct_id', NEW.unearned_revenue_acct_id,
            'customer_deposits_acct_id', NEW.customer_deposits_acct_id,
            'equipment_recovery_acct_id', NEW.equipment_recovery_acct_id,
            'inventory_adjustments_acct_id', NEW.inventory_adjustments_acct_id,
            'bank_charges_acct_id', NEW.bank_charges_acct_id,
            'interest_income_acct_id', NEW.interest_income_acct_id,
            'gain_loss_disposal_acct_id', NEW.gain_loss_disposal_acct_id,
            'interest_expense_acct_id', NEW.interest_expense_acct_id,
            'rounding_variance_acct_id', NEW.rounding_variance_acct_id,
            'lock_documents_after_posting', NEW.lock_documents_after_posting,
            'tasks_wait_for_dependencies', NEW.tasks_wait_for_dependencies,
            'close_target_bd', NEW.close_target_bd,
            'work_week', NEW.work_week,
            'rules_based_posting', NEW.rules_based_posting,
            'reconciliation_discrepancies_acct_id', NEW.reconciliation_discrepancies_acct_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_settings_update
AFTER UPDATE ON company_settings
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_settings', NEW.id,
        'Update',
        json_object(
            'id', OLD.id,
            'company_name', OLD.company_name,
            'fiscal_year_start', OLD.fiscal_year_start,
            'base_currency', OLD.base_currency,
            'tax_id', OLD.tax_id,
            'branch_code', OLD.branch_code,
            'tax_type', OLD.tax_type,
            'cas_permit_number', OLD.cas_permit_number,
            'next_invoice_number', OLD.next_invoice_number,
            'contract_revenue_acct_id', OLD.contract_revenue_acct_id,
            'contract_cost_acct_id', OLD.contract_cost_acct_id,
            'underbilled_acct_id', OLD.underbilled_acct_id,
            'overbilled_acct_id', OLD.overbilled_acct_id,
            'payroll_clearing_acct_id', OLD.payroll_clearing_acct_id,
            'manual_entry_approval', OLD.manual_entry_approval,
            'manual_entry_approval_threshold_cents', OLD.manual_entry_approval_threshold_cents,
            'require_separate_approver', OLD.require_separate_approver,
            'country', OLD.country,
            'timezone', OLD.timezone,
            'date_format', OLD.date_format,
            'warn_future_days', OLD.warn_future_days,
            'warn_past_days', OLD.warn_past_days,
            'books_closed_through', OLD.books_closed_through,
            'allow_manual_control_je', OLD.allow_manual_control_je,
            'adjustment_periods_enabled', OLD.adjustment_periods_enabled,
            'first_fiscal_year', OLD.first_fiscal_year,
            'ar_acct_id', OLD.ar_acct_id,
            'ap_acct_id', OLD.ap_acct_id,
            'sales_tax_payable_acct_id', OLD.sales_tax_payable_acct_id,
            'default_bank_acct_id', OLD.default_bank_acct_id,
            'retained_earnings_acct_id', OLD.retained_earnings_acct_id,
            'opening_balance_equity_acct_id', OLD.opening_balance_equity_acct_id,
            'undeposited_funds_acct_id', OLD.undeposited_funds_acct_id,
            'retainage_receivable_acct_id', OLD.retainage_receivable_acct_id,
            'retainage_payable_acct_id', OLD.retainage_payable_acct_id,
            'employee_advances_acct_id', OLD.employee_advances_acct_id,
            'prepaid_expenses_acct_id', OLD.prepaid_expenses_acct_id,
            'grni_acct_id', OLD.grni_acct_id,
            'credit_card_clearing_acct_id', OLD.credit_card_clearing_acct_id,
            'use_tax_payable_acct_id', OLD.use_tax_payable_acct_id,
            'unearned_revenue_acct_id', OLD.unearned_revenue_acct_id,
            'customer_deposits_acct_id', OLD.customer_deposits_acct_id,
            'equipment_recovery_acct_id', OLD.equipment_recovery_acct_id,
            'inventory_adjustments_acct_id', OLD.inventory_adjustments_acct_id,
            'bank_charges_acct_id', OLD.bank_charges_acct_id,
            'interest_income_acct_id', OLD.interest_income_acct_id,
            'gain_loss_disposal_acct_id', OLD.gain_loss_disposal_acct_id,
            'interest_expense_acct_id', OLD.interest_expense_acct_id,
            'rounding_variance_acct_id', OLD.rounding_variance_acct_id,
            'lock_documents_after_posting', OLD.lock_documents_after_posting,
            'tasks_wait_for_dependencies', OLD.tasks_wait_for_dependencies,
            'close_target_bd', OLD.close_target_bd,
            'work_week', OLD.work_week,
            'rules_based_posting', OLD.rules_based_posting,
            'reconciliation_discrepancies_acct_id', OLD.reconciliation_discrepancies_acct_id),
        json_object(
            'id', NEW.id,
            'company_name', NEW.company_name,
            'fiscal_year_start', NEW.fiscal_year_start,
            'base_currency', NEW.base_currency,
            'tax_id', NEW.tax_id,
            'branch_code', NEW.branch_code,
            'tax_type', NEW.tax_type,
            'cas_permit_number', NEW.cas_permit_number,
            'next_invoice_number', NEW.next_invoice_number,
            'contract_revenue_acct_id', NEW.contract_revenue_acct_id,
            'contract_cost_acct_id', NEW.contract_cost_acct_id,
            'underbilled_acct_id', NEW.underbilled_acct_id,
            'overbilled_acct_id', NEW.overbilled_acct_id,
            'payroll_clearing_acct_id', NEW.payroll_clearing_acct_id,
            'manual_entry_approval', NEW.manual_entry_approval,
            'manual_entry_approval_threshold_cents', NEW.manual_entry_approval_threshold_cents,
            'require_separate_approver', NEW.require_separate_approver,
            'country', NEW.country,
            'timezone', NEW.timezone,
            'date_format', NEW.date_format,
            'warn_future_days', NEW.warn_future_days,
            'warn_past_days', NEW.warn_past_days,
            'books_closed_through', NEW.books_closed_through,
            'allow_manual_control_je', NEW.allow_manual_control_je,
            'adjustment_periods_enabled', NEW.adjustment_periods_enabled,
            'first_fiscal_year', NEW.first_fiscal_year,
            'ar_acct_id', NEW.ar_acct_id,
            'ap_acct_id', NEW.ap_acct_id,
            'sales_tax_payable_acct_id', NEW.sales_tax_payable_acct_id,
            'default_bank_acct_id', NEW.default_bank_acct_id,
            'retained_earnings_acct_id', NEW.retained_earnings_acct_id,
            'opening_balance_equity_acct_id', NEW.opening_balance_equity_acct_id,
            'undeposited_funds_acct_id', NEW.undeposited_funds_acct_id,
            'retainage_receivable_acct_id', NEW.retainage_receivable_acct_id,
            'retainage_payable_acct_id', NEW.retainage_payable_acct_id,
            'employee_advances_acct_id', NEW.employee_advances_acct_id,
            'prepaid_expenses_acct_id', NEW.prepaid_expenses_acct_id,
            'grni_acct_id', NEW.grni_acct_id,
            'credit_card_clearing_acct_id', NEW.credit_card_clearing_acct_id,
            'use_tax_payable_acct_id', NEW.use_tax_payable_acct_id,
            'unearned_revenue_acct_id', NEW.unearned_revenue_acct_id,
            'customer_deposits_acct_id', NEW.customer_deposits_acct_id,
            'equipment_recovery_acct_id', NEW.equipment_recovery_acct_id,
            'inventory_adjustments_acct_id', NEW.inventory_adjustments_acct_id,
            'bank_charges_acct_id', NEW.bank_charges_acct_id,
            'interest_income_acct_id', NEW.interest_income_acct_id,
            'gain_loss_disposal_acct_id', NEW.gain_loss_disposal_acct_id,
            'interest_expense_acct_id', NEW.interest_expense_acct_id,
            'rounding_variance_acct_id', NEW.rounding_variance_acct_id,
            'lock_documents_after_posting', NEW.lock_documents_after_posting,
            'tasks_wait_for_dependencies', NEW.tasks_wait_for_dependencies,
            'close_target_bd', NEW.close_target_bd,
            'work_week', NEW.work_week,
            'rules_based_posting', NEW.rules_based_posting,
            'reconciliation_discrepancies_acct_id', NEW.reconciliation_discrepancies_acct_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- Decision 1.7 / A9: a journal entry cannot be approved by its creator when the company requires a
-- separate approver. No settings row counts as "required" (the safe default).
CREATE TRIGGER journal_entry_separate_approver_insert
BEFORE INSERT ON journal_entry
WHEN NEW.approved_by IS NOT NULL AND NEW.approved_by IS NEW.created_by
 AND COALESCE((SELECT require_separate_approver FROM company_settings WHERE id = 1), 1) = 1
BEGIN
    SELECT RAISE(ABORT, 'This company requires a different user to approve an entry');
END;

CREATE TRIGGER journal_entry_separate_approver_update
BEFORE UPDATE OF approved_by, created_by ON journal_entry
WHEN NEW.approved_by IS NOT NULL AND NEW.approved_by IS NEW.created_by
 AND COALESCE((SELECT require_separate_approver FROM company_settings WHERE id = 1), 1) = 1
BEGIN
    SELECT RAISE(ABORT, 'This company requires a different user to approve an entry');
END;

CREATE TRIGGER audit_document_approval_setting_update
AFTER UPDATE ON document_approval_setting
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'document_approval_setting', NEW.rowid,
        'Update',
        json_object('document_type', OLD.document_type, 'requires_approval', OLD.requires_approval),
        json_object('document_type', NEW.document_type, 'requires_approval', NEW.requires_approval),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- Only the last four digits of a bank account number are ever written to the audit log.
CREATE TRIGGER audit_bank_account_insert
AFTER INSERT ON bank_account
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_account', NEW.bank_account_id,
        'Insert',
        NULL,
        json_object('account_id', NEW.account_id, 'bank_name', NEW.bank_name, 'account_last4', NEW.account_last4, 'kind', NEW.kind, 'is_active', NEW.is_active, 'feed_provider', NEW.feed_provider, 'statement_format', NEW.statement_format, 'rules_posting_enabled', NEW.rules_posting_enabled, 'rules_posting_limit_cents', NEW.rules_posting_limit_cents, 'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_account_update
AFTER UPDATE ON bank_account
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_account', NEW.bank_account_id,
        'Update',
        json_object('account_id', OLD.account_id, 'bank_name', OLD.bank_name, 'account_last4', OLD.account_last4, 'kind', OLD.kind, 'is_active', OLD.is_active, 'feed_provider', OLD.feed_provider, 'statement_format', OLD.statement_format, 'rules_posting_enabled', OLD.rules_posting_enabled, 'rules_posting_limit_cents', OLD.rules_posting_limit_cents, 'row_version', OLD.row_version),
        json_object('account_id', NEW.account_id, 'bank_name', NEW.bank_name, 'account_last4', NEW.account_last4, 'kind', NEW.kind, 'is_active', NEW.is_active, 'feed_provider', NEW.feed_provider, 'statement_format', NEW.statement_format, 'rules_posting_enabled', NEW.rules_posting_enabled, 'rules_posting_limit_cents', NEW.rules_posting_limit_cents, 'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_account_delete
AFTER DELETE ON bank_account
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_account', OLD.bank_account_id,
        'Delete',
        json_object('account_id', OLD.account_id, 'bank_name', OLD.bank_name, 'account_last4', OLD.account_last4, 'kind', OLD.kind, 'is_active', OLD.is_active, 'feed_provider', OLD.feed_provider, 'statement_format', OLD.statement_format, 'rules_posting_enabled', OLD.rules_posting_enabled, 'rules_posting_limit_cents', OLD.rules_posting_limit_cents, 'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- 2.4b: history is append-only; fiscal years and the close-check modes are audited.
CREATE TRIGGER period_status_history_no_update
BEFORE UPDATE ON period_status_history
BEGIN SELECT RAISE(ABORT, 'Period history cannot be changed'); END;

CREATE TRIGGER period_status_history_no_delete
BEFORE DELETE ON period_status_history
BEGIN SELECT RAISE(ABORT, 'Period history cannot be deleted'); END;

CREATE TRIGGER audit_fiscal_year_insert
AFTER INSERT ON fiscal_year
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'fiscal_year', NEW.year_id, 'Insert', NULL,
        json_object('year_id', NEW.year_id, 'name', NEW.name, 'start_date', NEW.start_date,
                    'end_date', NEW.end_date, 'is_year_closed', NEW.is_year_closed, 'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_fiscal_year_update
AFTER UPDATE ON fiscal_year
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'fiscal_year', NEW.year_id, 'Update',
        json_object('name', OLD.name, 'start_date', OLD.start_date, 'end_date', OLD.end_date,
                    'is_year_closed', OLD.is_year_closed, 'closed_at', OLD.closed_at, 'closed_by', OLD.closed_by, 'row_version', OLD.row_version),
        json_object('name', NEW.name, 'start_date', NEW.start_date, 'end_date', NEW.end_date,
                    'is_year_closed', NEW.is_year_closed, 'closed_at', NEW.closed_at, 'closed_by', NEW.closed_by, 'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_fiscal_year_delete
AFTER DELETE ON fiscal_year
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'fiscal_year', OLD.year_id, 'Delete',
        json_object('name', OLD.name, 'start_date', OLD.start_date, 'end_date', OLD.end_date), NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- 2.5 step 1b: audit rows for chain keys and checkpoints (a checkpoint's chain head is thereby in audit_log).
CREATE TRIGGER audit_ledger_chain_key_insert
AFTER INSERT ON ledger_chain_key
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ledger_chain_key', NEW.key_id, 'Insert', NULL,
        json_object('key_id', NEW.key_id, 'fingerprint', NEW.fingerprint, 'created_at', NEW.created_at, 'created_by', NEW.created_by, 'is_active', NEW.is_active, 'retired_at', NEW.retired_at, 'retire_reason', NEW.retire_reason),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ledger_chain_key_update
AFTER UPDATE ON ledger_chain_key
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ledger_chain_key', NEW.key_id, 'Update',
        json_object('key_id', OLD.key_id, 'fingerprint', OLD.fingerprint, 'created_at', OLD.created_at, 'created_by', OLD.created_by, 'is_active', OLD.is_active, 'retired_at', OLD.retired_at, 'retire_reason', OLD.retire_reason),
        json_object('key_id', NEW.key_id, 'fingerprint', NEW.fingerprint, 'created_at', NEW.created_at, 'created_by', NEW.created_by, 'is_active', NEW.is_active, 'retired_at', NEW.retired_at, 'retire_reason', NEW.retire_reason),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ledger_checkpoint_insert
AFTER INSERT ON ledger_checkpoint
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ledger_checkpoint', NEW.checkpoint_id, 'Insert', NULL,
        json_object('checkpoint_id', NEW.checkpoint_id, 'created_at', NEW.created_at, 'created_by', NEW.created_by, 'kind', NEW.kind, 'scope', NEW.scope, 'result', NEW.result, 'through_entry_number', NEW.through_entry_number, 'chain_hash', NEW.chain_hash, 'first_broken_entry_number', NEW.first_broken_entry_number, 'key_id', NEW.key_id, 'ref_type', NEW.ref_type, 'ref_id', NEW.ref_id, 'mac', NEW.mac),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;


-- ===========================================================================
-- Consolidated replan update, STOP 1 (decisions RP1-RP11; docs/design.md section 10)
-- ===========================================================================

-- Entities in one file (rule 3): a parent's subsidiaries as entities, for consolidation. NULL entity_id on a
-- journal line means the file's own company.
CREATE TABLE company_entity (
    entity_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    parent_entity_id INTEGER REFERENCES company_entity(entity_id),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    is_eliminations INTEGER NOT NULL DEFAULT 0 CHECK (is_eliminations IN (0, 1)),
    created_at TEXT
);

-- RP2: open items per account are the (account_id, clearing_id) groups that do not net to zero.
CREATE INDEX idx_journal_line_account_clearing ON journal_line (account_id, clearing_id) WHERE clearing_id IS NOT NULL;

CREATE TABLE payment_term (
    term_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    days_due INTEGER NOT NULL DEFAULT 0 CHECK (typeof(days_due) = 'integer' AND days_due >= 0),
    discount_percent REAL CHECK (discount_percent IS NULL OR (discount_percent >= 0 AND discount_percent <= 100)),
    discount_days INTEGER CHECK (discount_days IS NULL OR (typeof(discount_days) = 'integer' AND discount_days >= 0)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE contact_site (
    site_id INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER NOT NULL REFERENCES contact(contact_id),
    name TEXT NOT NULL,
    street TEXT,
    city TEXT,
    state TEXT,
    zip TEXT,
    country TEXT,
    is_billing INTEGER NOT NULL DEFAULT 0 CHECK (is_billing IN (0, 1)),
    is_shipping INTEGER NOT NULL DEFAULT 0 CHECK (is_shipping IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    memo TEXT
);

CREATE UNIQUE INDEX invoice_voucher_number_unique ON invoice (voucher_number) WHERE voucher_number IS NOT NULL;

-- Area 13 (section 1.3): a partial lock, one row per locked area or account. Append-only apart from one unlock. A
-- relock inserts a new row, so this table is the lock history. A bank account lock is an Account lock on its GL
-- account. Reasons follow the owner's OD-31 rule (at least 10 characters after trimming).
CREATE TABLE period_lock (
    lock_id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_id INTEGER NOT NULL REFERENCES fiscal_period(period_id),
    kind TEXT NOT NULL CHECK (kind IN ('Area', 'Account')),
    area_code TEXT REFERENCES lock_area(area_code),
    account_id INTEGER REFERENCES account(account_id),
    locked_by INTEGER NOT NULL,
    locked_at TEXT NOT NULL,
    lock_reason TEXT NOT NULL CHECK (length(trim(lock_reason)) BETWEEN 10 AND 1000),
    unlocked_by INTEGER,
    unlocked_at TEXT,
    unlock_reason TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((kind = 'Area') = (area_code IS NOT NULL)),
    CHECK ((kind = 'Account') = (account_id IS NOT NULL)),
    CHECK ((unlocked_by IS NULL) = (unlocked_at IS NULL) AND (unlocked_at IS NULL) = (unlock_reason IS NULL)),
    CHECK (unlock_reason IS NULL OR length(trim(unlock_reason)) BETWEEN 10 AND 1000)
);

CREATE UNIQUE INDEX period_lock_one_live_area ON period_lock (period_id, area_code)
    WHERE kind = 'Area' AND unlocked_at IS NULL;
CREATE UNIQUE INDEX period_lock_one_live_account ON period_lock (period_id, account_id)
    WHERE kind = 'Account' AND unlocked_at IS NULL;
CREATE INDEX period_lock_live ON period_lock (period_id) WHERE unlocked_at IS NULL;

-- A lock is released once (the three unlock columns and the version), never edited or deleted.
CREATE TRIGGER period_lock_no_delete
BEFORE DELETE ON period_lock
BEGIN SELECT RAISE(ABORT, 'A period lock is unlocked, never deleted'); END;

CREATE TRIGGER period_lock_unlock_once
BEFORE UPDATE ON period_lock
WHEN NOT (
    OLD.unlocked_at IS NULL AND NEW.unlocked_at IS NOT NULL
    AND NEW.lock_id IS OLD.lock_id AND NEW.period_id IS OLD.period_id AND NEW.kind IS OLD.kind
    AND NEW.area_code IS OLD.area_code AND NEW.account_id IS OLD.account_id
    AND NEW.locked_by IS OLD.locked_by AND NEW.locked_at IS OLD.locked_at
    AND NEW.lock_reason IS OLD.lock_reason AND NEW.row_version = OLD.row_version + 1)
BEGIN SELECT RAISE(ABORT, 'A period lock can only be unlocked, once'); END;

CREATE TRIGGER cost_code_parent_level_insert
BEFORE INSERT ON cost_code
WHEN NEW.parent_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM cost_code WHERE cost_code_id = NEW.parent_id AND level = NEW.level - 1)
BEGIN SELECT RAISE(ABORT, 'A cost code''s parent must be one level up'); END;

CREATE TRIGGER cost_code_parent_level_update
BEFORE UPDATE OF parent_id, level ON cost_code
BEGIN
    SELECT CASE WHEN NEW.parent_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM cost_code WHERE cost_code_id = NEW.parent_id AND level = NEW.level - 1)
    THEN RAISE(ABORT, 'A cost code''s parent must be one level up') END;
    SELECT CASE WHEN NEW.level IS NOT OLD.level AND EXISTS (
        SELECT 1 FROM cost_code WHERE parent_id = NEW.cost_code_id)
    THEN RAISE(ABORT, 'A cost code with sub-codes cannot change level') END;
END;

-- RP4: service types and their stages replace pipeline_stage; triggers run in services (H4), once per event.
CREATE TABLE service_type (
    service_type_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE service_stage (
    stage_id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_type_id INTEGER NOT NULL REFERENCES service_type(service_type_id),
    phase TEXT NOT NULL CHECK (phase IN ('Sales', 'Delivery')),
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    allows_costs INTEGER NOT NULL DEFAULT 0 CHECK (allows_costs IN (0, 1)),
    allows_billing INTEGER NOT NULL DEFAULT 0 CHECK (allows_billing IN (0, 1)),
    is_closed_stage INTEGER NOT NULL DEFAULT 0 CHECK (is_closed_stage IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    UNIQUE (service_type_id, name)
);

CREATE TABLE stage_trigger (
    trigger_id INTEGER PRIMARY KEY AUTOINCREMENT,
    stage_id INTEGER NOT NULL REFERENCES service_stage(stage_id),
    event TEXT NOT NULL CHECK (event IN ('Enter', 'Leave')),
    action TEXT NOT NULL,
    config_json TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE stage_trigger_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    trigger_id INTEGER NOT NULL REFERENCES stage_trigger(trigger_id),
    record_type TEXT NOT NULL,
    record_id INTEGER NOT NULL,
    event_key TEXT NOT NULL,
    ran_at TEXT NOT NULL,
    result TEXT NOT NULL CHECK (result IN ('Done', 'Skipped', 'Failed')),
    message TEXT,
    UNIQUE (trigger_id, record_type, record_id, event_key)
);

CREATE TRIGGER stage_trigger_run_no_update
BEFORE UPDATE ON stage_trigger_run
BEGIN SELECT RAISE(ABORT, 'Trigger runs are a permanent record'); END;

CREATE TRIGGER stage_trigger_run_no_delete
BEFORE DELETE ON stage_trigger_run
BEGIN SELECT RAISE(ABORT, 'Trigger runs are a permanent record'); END;

-- Pay Run (docs/design.md section 6): approve the run, then complete each line with the date paid and reference.
CREATE TABLE pay_run (
    pay_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_number TEXT NOT NULL UNIQUE,
    bank_account_id INTEGER NOT NULL REFERENCES bank_account(bank_account_id),
    status TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN ('Draft', 'Approved', 'Completed', 'Cancelled')),
    scheduled_date TEXT CHECK (scheduled_date IS date(scheduled_date)),
    memo TEXT,
    created_by INTEGER,
    created_at TEXT,
    approved_by INTEGER,
    approved_at TEXT
);

CREATE TABLE pay_run_line (
    line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    pay_run_id INTEGER NOT NULL REFERENCES pay_run(pay_run_id),
    invoice_id INTEGER NOT NULL REFERENCES invoice(invoice_id),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Paid', 'Removed')),
    date_paid TEXT CHECK (date_paid IS date(date_paid)),
    payment_ref TEXT,
    payment_id INTEGER REFERENCES payment(payment_id),
    completed_by INTEGER,
    completed_at TEXT,
    UNIQUE (pay_run_id, invoice_id),
    CHECK ((status = 'Paid') = (payment_id IS NOT NULL AND date_paid IS NOT NULL AND payment_ref IS NOT NULL))
);

CREATE TRIGGER pay_run_line_bill_insert
BEFORE INSERT ON pay_run_line
WHEN NOT EXISTS (SELECT 1 FROM invoice WHERE invoice_id = NEW.invoice_id AND invoice_type = 'Bill')
BEGIN SELECT RAISE(ABORT, 'A pay run pays bills only'); END;

CREATE TRIGGER pay_run_line_bill_update
BEFORE UPDATE OF invoice_id ON pay_run_line
WHEN NOT EXISTS (SELECT 1 FROM invoice WHERE invoice_id = NEW.invoice_id AND invoice_type = 'Bill')
BEGIN SELECT RAISE(ABORT, 'A pay run pays bills only'); END;

-- One staging table for bank and card lines from files and feeds (B11, B11a); amounts are signed
-- (+ money in, - money out). A line of a completed reconciliation cannot change.
CREATE TABLE bank_statement_line (
    statement_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    bank_account_id INTEGER NOT NULL REFERENCES bank_account(bank_account_id),
    -- 'PDF': a PDF statement read by the assistant (owner 2026-12-01 16:35).
    source TEXT NOT NULL CHECK (source IN ('File', 'Feed', 'Manual', 'PDF')),
    import_batch_id INTEGER REFERENCES import_batch(batch_id),
    external_id TEXT,
    posted_date TEXT NOT NULL CHECK (posted_date IS date(posted_date)),
    description TEXT,
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer'),
    -- Area 12 section 1.3: For review / Posted / Excluded. Posted means at least one live match row (a service rule).
    status TEXT NOT NULL DEFAULT 'For review' CHECK (status IN ('For review', 'Posted', 'Excluded')),
    recon_id INTEGER REFERENCES bank_reconciliation(recon_id),
    created_at TEXT,
    check_number TEXT,
    payee_text TEXT,
    -- A service-computed hash of account, date, amount and the normalized description or check number. A repeat
    -- warns in the preview and is never refused, so the index is not unique.
    fingerprint TEXT NOT NULL CHECK (length(fingerprint) > 0),
    excluded_by INTEGER,
    excluded_at TEXT,
    exclude_reason TEXT CHECK (exclude_reason IS NULL OR length(trim(exclude_reason)) BETWEEN 1 AND 1000),
    posted_by INTEGER,
    posted_at TEXT,
    -- 'Agent': a line the assistant imported (G2, owner 2026-12-02 17:58); only the Agent writer sets it.
    origin TEXT NOT NULL DEFAULT 'Import' CHECK (origin IN ('Import', 'Feed', 'Manual', 'Agent')),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((excluded_by IS NULL) = (excluded_at IS NULL) AND (excluded_at IS NULL) = (exclude_reason IS NULL)),
    CHECK ((status = 'Excluded') = (exclude_reason IS NOT NULL)),
    CHECK ((posted_by IS NULL) = (posted_at IS NULL)),
    CHECK ((status = 'Posted') = (posted_at IS NOT NULL))
);

CREATE INDEX idx_bank_statement_line_fingerprint ON bank_statement_line (bank_account_id, fingerprint);

-- Area 12 (owner 2026-12-01 21:40): a line's source matches its batch's format. A 'PDF' line goes only in a PDF batch,
-- and a PDF batch holds only 'PDF' lines; a line with no batch is never 'PDF'.
CREATE TRIGGER bank_statement_line_pdf_batch_insert
BEFORE INSERT ON bank_statement_line
WHEN (NEW.source = 'PDF') IS NOT (COALESCE((SELECT file_format FROM import_batch WHERE batch_id = NEW.import_batch_id), '') = 'PDF')
BEGIN
    SELECT RAISE(ABORT, 'A PDF statement line goes only in a PDF statement import, and a PDF import holds only PDF lines');
END;

CREATE TRIGGER bank_statement_line_pdf_batch_update
BEFORE UPDATE OF source, import_batch_id ON bank_statement_line
WHEN (NEW.source = 'PDF') IS NOT (COALESCE((SELECT file_format FROM import_batch WHERE batch_id = NEW.import_batch_id), '') = 'PDF')
BEGIN
    SELECT RAISE(ABORT, 'A PDF statement line goes only in a PDF statement import, and a PDF import holds only PDF lines');
END;

-- Area 12 (owner 2026-12-01 21:45): a statement batch that states a lines total moves forward (In review, Approved,
-- Posted) only when its lines really add up to that total. Undo import (Voided) is never refused. The import service
-- also computes the total from the lines it writes and refuses a batch that does not tie out.
CREATE TRIGGER import_batch_statement_lines_add_up
BEFORE UPDATE OF status ON import_batch
WHEN NEW.status IN ('In review', 'Approved', 'Posted') AND NEW.status IS NOT OLD.status
 AND (NEW.batch_type = 'Bank statement' OR OLD.batch_type = 'Bank statement')
 AND NEW.statement_lines_total_cents IS NOT NULL
 AND NEW.statement_lines_total_cents IS NOT (SELECT COALESCE(SUM(amount_cents), 0) FROM bank_statement_line
                                             WHERE import_batch_id = NEW.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'A statement import is complete only when its lines add up to its stated lines total');
END;

-- A statement batch inserted already moved forward has no lines yet, so it may state only a zero lines total.
CREATE TRIGGER import_batch_statement_lines_add_up_insert
BEFORE INSERT ON import_batch
WHEN NEW.status IN ('In review', 'Approved', 'Posted') AND NEW.batch_type = 'Bank statement'
 AND NEW.statement_lines_total_cents IS NOT NULL AND NEW.statement_lines_total_cents <> 0
BEGIN
    SELECT RAISE(ABORT, 'A statement import is complete only when its lines add up to its stated lines total');
END;

-- Area 12 (owner 2026-12-01 22:45): a finished statement import (In review, Approved or Posted) is locked. Its lines
-- gain no rows, lose none, and keep their amount, date, source and batch; no line moves in or out; its three balance
-- figures stay. Matching and coding a line stay allowed. Undo import sets the batch to Voided first, which unlocks it,
-- and then deletes its lines. The figures also cannot change in the update that finishes an import (owner 23:45).
CREATE TRIGGER bank_statement_line_finished_import_insert
BEFORE INSERT ON bank_statement_line
WHEN EXISTS (SELECT 1 FROM import_batch WHERE batch_id = NEW.import_batch_id AND status IN ('In review', 'Approved', 'Posted'))
BEGIN
    SELECT RAISE(ABORT, 'A finished statement import is locked: its lines cannot be added, removed, moved or changed');
END;

CREATE TRIGGER bank_statement_line_finished_import_update
BEFORE UPDATE OF amount_cents, posted_date, source, import_batch_id, bank_account_id, external_id, fingerprint
    ON bank_statement_line
WHEN (NEW.amount_cents IS NOT OLD.amount_cents OR NEW.posted_date IS NOT OLD.posted_date
      OR NEW.source IS NOT OLD.source OR NEW.import_batch_id IS NOT OLD.import_batch_id
      OR NEW.bank_account_id IS NOT OLD.bank_account_id
      -- identity, not coding (planning reading 2026-12-02 02:40)
      OR NEW.external_id IS NOT OLD.external_id OR NEW.fingerprint IS NOT OLD.fingerprint)
 AND EXISTS (SELECT 1 FROM import_batch
             WHERE batch_id IN (OLD.import_batch_id, NEW.import_batch_id) AND status IN ('In review', 'Approved', 'Posted'))
BEGIN
    SELECT RAISE(ABORT, 'A finished statement import is locked: its lines cannot be added, removed, moved or changed');
END;

CREATE TRIGGER bank_statement_line_finished_import_delete
BEFORE DELETE ON bank_statement_line
WHEN EXISTS (SELECT 1 FROM import_batch WHERE batch_id = OLD.import_batch_id AND status IN ('In review', 'Approved', 'Posted'))
BEGIN
    SELECT RAISE(ABORT, 'A finished statement import is locked: its lines cannot be added, removed, moved or changed');
END;

CREATE TRIGGER import_batch_finished_figures_locked
BEFORE UPDATE OF statement_beginning_balance_cents, statement_lines_total_cents, statement_ending_balance_cents
    ON import_batch
WHEN (OLD.status IN ('In review', 'Approved', 'Posted') OR NEW.status IN ('In review', 'Approved', 'Posted'))
 AND (NEW.statement_beginning_balance_cents IS NOT OLD.statement_beginning_balance_cents
      OR NEW.statement_lines_total_cents IS NOT OLD.statement_lines_total_cents
      OR NEW.statement_ending_balance_cents IS NOT OLD.statement_ending_balance_cents)
BEGIN
    SELECT RAISE(ABORT, 'The balance figures of a finished statement import cannot be edited');
END;

-- Area 12 (owner 2026-12-01 23:45): a finished statement import never moves back to Imported; Undo import, then
-- importing again, is the only way to change it. Moves forward, to Voided and between the finished statuses are
-- unchanged. A statement import's status is never emptied, and a Voided one stays Voided (planning readings).
CREATE TRIGGER import_batch_finished_no_move_back
BEFORE UPDATE OF status ON import_batch
WHEN OLD.status IN ('In review', 'Approved', 'Posted') AND NEW.status = 'Imported'
 AND (OLD.batch_type = 'Bank statement' OR NEW.batch_type = 'Bank statement')
BEGIN
    SELECT RAISE(ABORT, 'A finished statement import cannot move back to Imported; undo the import and import it again');
END;

CREATE TRIGGER import_batch_status_never_empty
BEFORE UPDATE OF status ON import_batch
WHEN NEW.status IS NULL AND OLD.status IS NOT NULL AND (OLD.batch_type = 'Bank statement' OR NEW.batch_type = 'Bank statement')
BEGIN
    SELECT RAISE(ABORT, 'A statement import always has a status');
END;

-- A Voided import stays Voided whatever its type (planning reading 2026-12-02 01:10).
CREATE TRIGGER import_batch_voided_stays_voided
BEFORE UPDATE OF status ON import_batch
WHEN OLD.status = 'Voided' AND NEW.status IS NOT 'Voided'
BEGIN
    SELECT RAISE(ABORT, 'A voided statement import stays voided; import the file again');
END;

-- Owner 2026-12-02 00:45: a statement import moves forward only (Imported, In review, Approved, Posted; skipping a step
-- forward is allowed, the plan is silent on it), plus Voided (Undo import) from any of them.
CREATE TRIGGER import_batch_forward_only
BEFORE UPDATE OF status ON import_batch
WHEN OLD.status IN ('In review', 'Approved', 'Posted') AND NEW.status IN ('In review', 'Approved', 'Posted') AND (OLD.batch_type = 'Bank statement' OR NEW.batch_type = 'Bank statement')
 AND (CASE NEW.status WHEN 'In review' THEN 1 WHEN 'Approved' THEN 2 ELSE 3 END)
   < (CASE OLD.status WHEN 'In review' THEN 1 WHEN 'Approved' THEN 2 ELSE 3 END)
BEGIN
    SELECT RAISE(ABORT, 'A statement import moves forward only; undo the import and import it again');
END;

-- Owner 2026-12-02 00:45: a replace write (INSERT OR REPLACE, UPDATE OR REPLACE) would remove an import without its
-- guards or the audit trigger firing, and bring a finished one back as Imported. A write that collides with another
-- import's id is refused for every import, and one that collides with a finished statement import's file (the
-- duplicate-file index) is refused too. A plain duplicate of an Imported file still meets the index's own error.
CREATE TRIGGER import_batch_no_replace_insert
BEFORE INSERT ON import_batch
WHEN EXISTS (SELECT 1 FROM import_batch WHERE batch_id = NEW.batch_id)
  OR (NEW.batch_type = 'Bank statement' AND COALESCE(NEW.status, '') <> 'Voided'
      AND EXISTS (SELECT 1 FROM import_batch
                  WHERE batch_type = 'Bank statement' AND status IN ('In review', 'Approved', 'Posted')
                    AND bank_account_id = NEW.bank_account_id AND file_sha256 = NEW.file_sha256))
BEGIN
    SELECT RAISE(ABORT, 'A statement import cannot replace another import; undo it instead');
END;

CREATE TRIGGER import_batch_no_replace_update
BEFORE UPDATE OF batch_type, status, bank_account_id, file_sha256 ON import_batch
WHEN (NEW.batch_type = 'Bank statement' AND COALESCE(NEW.status, '') <> 'Voided'
      AND EXISTS (SELECT 1 FROM import_batch
                  WHERE batch_type = 'Bank statement' AND status IN ('In review', 'Approved', 'Posted') AND batch_id IS NOT OLD.batch_id
                    AND bank_account_id = NEW.bank_account_id AND file_sha256 = NEW.file_sha256))
BEGIN
    SELECT RAISE(ABORT, 'A statement import cannot replace another import; undo it instead');
END;

-- Planning readings 2026-12-02 01:10, for every import type: an import's id never changes (so no update moves one onto
-- another's id); its type never changes once it has statement lines or is past Imported (In review, Approved, Posted or
-- Voided); and one past Imported is never deleted (Undo import keeps the row). An Imported import with no lines can
-- still change type or be deleted.
CREATE TRIGGER import_batch_id_fixed
BEFORE UPDATE OF batch_id ON import_batch
WHEN NEW.batch_id IS NOT OLD.batch_id
BEGIN
    SELECT RAISE(ABORT, 'The id of an import never changes');
END;

CREATE TRIGGER import_batch_type_fixed
BEFORE UPDATE OF batch_type ON import_batch
WHEN NEW.batch_type IS NOT OLD.batch_type
 AND (OLD.status IN ('In review', 'Approved', 'Posted', 'Voided') OR NEW.status IN ('In review', 'Approved', 'Posted', 'Voided')
      OR EXISTS (SELECT 1 FROM bank_statement_line WHERE import_batch_id = OLD.batch_id))
BEGIN
    SELECT RAISE(ABORT, 'An import keeps its type once it has lines or has moved past Imported');
END;

CREATE TRIGGER import_batch_kept_past_imported
BEFORE DELETE ON import_batch
WHEN OLD.status IN ('In review', 'Approved', 'Posted', 'Voided')
BEGIN
    SELECT RAISE(ABORT, 'An import past Imported cannot be deleted; undo it instead');
END;

-- A finished statement import keeps its type and bank account, including in the update that finishes it.
CREATE TRIGGER import_batch_finished_identity_locked
BEFORE UPDATE OF batch_type, bank_account_id ON import_batch
WHEN (OLD.status IN ('In review', 'Approved', 'Posted') OR NEW.status IN ('In review', 'Approved', 'Posted')) AND (OLD.batch_type = 'Bank statement' OR NEW.batch_type = 'Bank statement')
 AND (NEW.batch_type IS NOT OLD.batch_type OR NEW.bank_account_id IS NOT OLD.bank_account_id)
BEGIN
    SELECT RAISE(ABORT, 'A finished statement import keeps its type and bank account');
END;

-- A replace write (INSERT OR REPLACE, UPDATE OR REPLACE) would remove a line without the delete guards or the audit
-- trigger firing (recursive_triggers is off), so a write that would collide with another line, by id or by
-- account and external id, is refused for every statement line.
CREATE TRIGGER bank_statement_line_no_replace_insert
BEFORE INSERT ON bank_statement_line
WHEN EXISTS (SELECT 1 FROM bank_statement_line WHERE statement_line_id = NEW.statement_line_id)
  OR (NEW.external_id IS NOT NULL
      AND EXISTS (SELECT 1 FROM bank_statement_line
                  WHERE bank_account_id = NEW.bank_account_id AND external_id = NEW.external_id))
BEGIN
    SELECT RAISE(ABORT, 'A statement line cannot replace another line; delete it first');
END;

CREATE TRIGGER bank_statement_line_no_replace_update
BEFORE UPDATE OF statement_line_id, bank_account_id, external_id ON bank_statement_line
WHEN (NEW.statement_line_id IS NOT OLD.statement_line_id
      AND EXISTS (SELECT 1 FROM bank_statement_line WHERE statement_line_id = NEW.statement_line_id))
  OR (NEW.external_id IS NOT NULL
      AND EXISTS (SELECT 1 FROM bank_statement_line
                  WHERE bank_account_id = NEW.bank_account_id AND external_id = NEW.external_id
                    AND statement_line_id IS NOT OLD.statement_line_id))
BEGIN
    SELECT RAISE(ABORT, 'A statement line cannot replace another line; delete it first');
END;

CREATE TRIGGER import_batch_pdf_format_kept
BEFORE UPDATE OF file_format ON import_batch
WHEN (OLD.file_format IS 'PDF') IS NOT (NEW.file_format IS 'PDF')
 AND EXISTS (SELECT 1 FROM bank_statement_line WHERE import_batch_id = OLD.batch_id)
BEGIN
    SELECT RAISE(ABORT, 'A statement import with lines cannot change to or from PDF');
END;

CREATE UNIQUE INDEX bank_statement_line_external_unique
    ON bank_statement_line (bank_account_id, external_id) WHERE external_id IS NOT NULL;

CREATE TRIGGER bank_statement_line_recon_lock
BEFORE UPDATE ON bank_statement_line
WHEN EXISTS (SELECT 1 FROM bank_reconciliation
             WHERE recon_id IN (OLD.recon_id, NEW.recon_id) AND state = 'Finished')
BEGIN SELECT RAISE(ABORT, 'Lines of a finished bank reconciliation cannot change'); END;

CREATE TRIGGER bank_statement_line_recon_lock_delete
BEFORE DELETE ON bank_statement_line
WHEN EXISTS (SELECT 1 FROM bank_reconciliation WHERE recon_id = OLD.recon_id AND state = 'Finished')
BEGIN SELECT RAISE(ABORT, 'Lines of a finished bank reconciliation cannot change'); END;

-- Area 12 section 1.3 ("Playbook rules"): a rule fills a suggestion; with the rules-based posting control on, a rule
-- that fully codes a line may post it (see the journal_entry_post_rule_* triggers).
CREATE TABLE bank_rule (
    rule_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
    bank_account_id INTEGER REFERENCES bank_account(bank_account_id),
    description_contains TEXT CHECK (description_contains IS NULL OR length(trim(description_contains)) > 0),
    amount_min_cents INTEGER CHECK (amount_min_cents IS NULL OR (typeof(amount_min_cents) = 'integer' AND amount_min_cents >= 0)),
    amount_max_cents INTEGER CHECK (amount_max_cents IS NULL OR (typeof(amount_max_cents) = 'integer' AND amount_max_cents >= 0)),
    direction TEXT CHECK (direction IS NULL OR direction IN ('In', 'Out')),
    payee_text TEXT,
    account_id INTEGER REFERENCES account(account_id),
    project_id INTEGER REFERENCES project(project_id),
    cost_code_id INTEGER REFERENCES cost_code(cost_code_id),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (amount_min_cents IS NULL OR amount_max_cents IS NULL OR amount_min_cents <= amount_max_cents)
);

-- Area 12 section 4.3: deposit numbers (DEP-) come from a counter row, as voucher_sequence does (derived, exempt).
CREATE TABLE deposit_sequence (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_number INTEGER NOT NULL DEFAULT 1000 CHECK (typeof(last_number) = 'integer' AND last_number >= 1000)
);

INSERT INTO deposit_sequence (id, last_number) VALUES (1, 1000);

-- Dr bank / Cr undeposited funds; a deposit goes into a bank account that is not a Credit card (service rule).
CREATE TABLE deposit (
    deposit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    deposit_number TEXT NOT NULL UNIQUE,
    bank_account_id INTEGER NOT NULL REFERENCES bank_account(bank_account_id),
    deposit_date TEXT NOT NULL CHECK (deposit_date IS date(deposit_date)),
    entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    total_cents INTEGER NOT NULL CHECK (typeof(total_cents) = 'integer' AND total_cents > 0),
    memo TEXT,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    voided_by INTEGER,
    voided_at TEXT,
    void_reason TEXT CHECK (void_reason IS NULL OR length(trim(void_reason)) BETWEEN 1 AND 1000),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((voided_by IS NULL) = (voided_at IS NULL) AND (voided_at IS NULL) = (void_reason IS NULL))
);

-- A payment is in at most one live deposit: a service rule (Q11 A).
CREATE TABLE deposit_line (
    deposit_id INTEGER NOT NULL REFERENCES deposit(deposit_id),
    payment_id INTEGER NOT NULL REFERENCES payment(payment_id),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    PRIMARY KEY (deposit_id, payment_id)
);

-- Between two different own accounts (bank or card), one entry with source Transfer: Cr from, Dr to.
CREATE TABLE bank_transfer (
    transfer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_bank_account_id INTEGER NOT NULL REFERENCES bank_account(bank_account_id),
    to_bank_account_id INTEGER NOT NULL REFERENCES bank_account(bank_account_id),
    transfer_date TEXT NOT NULL CHECK (transfer_date IS date(transfer_date)),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents > 0),
    entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    memo TEXT,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    voided_by INTEGER,
    voided_at TEXT,
    void_reason TEXT CHECK (void_reason IS NULL OR length(trim(void_reason)) BETWEEN 1 AND 1000),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (from_bank_account_id <> to_bank_account_id),
    CHECK ((voided_by IS NULL) = (voided_at IS NULL) AND (voided_at IS NULL) = (void_reason IS NULL))
);

-- A match is released once, never deleted, so the history shows what was matched and undone.
CREATE TABLE bank_statement_match (
    match_id INTEGER PRIMARY KEY AUTOINCREMENT,
    statement_line_id INTEGER NOT NULL REFERENCES bank_statement_line(statement_line_id),
    -- Area 12 (Q2 A): always the bank or card journal line of the matched record, plus the record it names (R38).
    journal_line_id INTEGER NOT NULL REFERENCES journal_line(line_id),
    record_type TEXT NOT NULL CHECK (record_type IN ('Payment received', 'Bill payment', 'Deposit', 'Transfer',
        'Customer refund', 'Vendor refund', 'Loan payment', 'Card payment', 'Journal entry', 'Feed adjustment')),
    record_id INTEGER NOT NULL,
    match_kind TEXT NOT NULL CHECK (match_kind IN ('Match', 'Categorize')),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer'),
    matched_by INTEGER,
    matched_at TEXT,
    released_at TEXT,
    released_by INTEGER,
    release_reason TEXT,
    CHECK ((released_at IS NULL) = (released_by IS NULL) AND (released_at IS NULL) = (release_reason IS NULL))
);

-- A bank or card line clears against one live match; the R38 badge looks the record up.
CREATE UNIQUE INDEX bank_statement_match_one_live ON bank_statement_match (journal_line_id) WHERE released_at IS NULL;
CREATE INDEX bank_statement_match_live_line ON bank_statement_match (statement_line_id) WHERE released_at IS NULL;
CREATE INDEX idx_bank_statement_match_record ON bank_statement_match (record_type, record_id);

CREATE TRIGGER bank_statement_match_release_only
BEFORE UPDATE ON bank_statement_match
WHEN NOT (
        OLD.released_at IS NULL AND NEW.released_at IS NOT NULL
        AND NEW.match_id IS OLD.match_id
        AND NEW.statement_line_id IS OLD.statement_line_id
        AND NEW.journal_line_id IS OLD.journal_line_id
        AND NEW.record_type IS OLD.record_type
        AND NEW.record_id IS OLD.record_id
        AND NEW.match_kind IS OLD.match_kind
        AND NEW.amount_cents IS OLD.amount_cents
        AND NEW.matched_by IS OLD.matched_by
        AND NEW.matched_at IS OLD.matched_at
)
BEGIN SELECT RAISE(ABORT, 'A bank match cannot be changed; release it instead'); END;

CREATE TRIGGER bank_statement_match_no_delete
BEFORE DELETE ON bank_statement_match
BEGIN SELECT RAISE(ABORT, 'A bank match is released, never deleted'); END;

-- Close checklist (Area 13 section 2.4): the period's tasks, copied from the template at period start. A block only
-- when the control `tasks_wait_for_dependencies` is on.
CREATE TABLE close_task (
    task_id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_id INTEGER NOT NULL REFERENCES fiscal_period(period_id),
    template_task_id INTEGER REFERENCES close_task_template(template_task_id),
    kind TEXT NOT NULL CHECK (kind IN ('System', 'Custom')),
    check_code TEXT REFERENCES period_close_check(check_code),
    name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
    step_code TEXT NOT NULL REFERENCES close_step(step_code),
    owner_user_id INTEGER,
    owner_role_code TEXT REFERENCES role(role_code),
    due_type TEXT CHECK (due_type IS NULL OR due_type IN ('business_day', 'fixed_day')),
    due_n INTEGER,
    how_to TEXT CHECK (how_to IS NULL OR length(how_to) <= 4000),
    needs_attachment INTEGER NOT NULL DEFAULT 0 CHECK (needs_attachment IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    area_code TEXT REFERENCES lock_area(area_code),
    status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Done', 'Skipped')),
    done_by INTEGER,
    done_at TEXT,
    done_note TEXT CHECK (done_note IS NULL OR length(done_note) <= 1000),
    -- The database checks only non-blank (a listed reason stores its label, which can be short). The close-task
    -- service enforces OD-31: a listed reason, or at least 10 typed characters for Other.
    skip_reason TEXT CHECK (skip_reason IS NULL OR length(trim(skip_reason)) BETWEEN 1 AND 1000),
    skipped_by INTEGER,
    skipped_at TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((kind = 'System') = (check_code IS NOT NULL)),
    CHECK (owner_user_id IS NULL OR owner_role_code IS NULL),
    CHECK ((due_type IS NULL) = (due_n IS NULL)),
    CHECK (due_type IS NULL OR (due_type = 'business_day' AND due_n BETWEEN 1 AND 23)
           OR (due_type = 'fixed_day' AND due_n BETWEEN 1 AND 31)),
    CHECK (needs_attachment = 0 OR kind = 'Custom'),
    CHECK ((done_by IS NULL) = (done_at IS NULL)),
    CHECK ((status = 'Done') = (done_by IS NOT NULL)),
    CHECK ((skip_reason IS NULL) = (skipped_by IS NULL) AND (skipped_by IS NULL) = (skipped_at IS NULL)),
    CHECK ((status = 'Skipped') = (skip_reason IS NOT NULL)),
    CHECK (kind = 'Custom' OR status <> 'Skipped')
);

CREATE UNIQUE INDEX close_task_period_template_unique ON close_task (period_id, template_task_id)
    WHERE template_task_id IS NOT NULL;
CREATE UNIQUE INDEX close_task_period_check_unique ON close_task (period_id, check_code)
    WHERE check_code IS NOT NULL;
CREATE INDEX close_task_period_step ON close_task (period_id, step_code, sort_order);

-- Dependencies stay inside one period and built-in edges cannot be removed: both are service rules (Q12 B, H4).
CREATE TABLE close_task_dependency (
    task_id INTEGER NOT NULL REFERENCES close_task(task_id),
    depends_on_task_id INTEGER NOT NULL REFERENCES close_task(task_id),
    is_builtin INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0, 1)),
    PRIMARY KEY (task_id, depends_on_task_id),
    CHECK (task_id <> depends_on_task_id)
);

-- Area 13 (section 3.3): holidays for the due-date rules; the work week is a company_settings column.
CREATE TABLE company_holiday (
    holiday_date TEXT PRIMARY KEY CHECK (holiday_date IS date(holiday_date)),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

-- Area 13 (section 4.3): five figures per close event, insert-only. Equity includes unclosed current earnings (B1).
CREATE TABLE period_close_snapshot (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    period_id INTEGER NOT NULL REFERENCES fiscal_period(period_id),
    close_event_id INTEGER NOT NULL UNIQUE REFERENCES period_status_history(history_id),
    closed_at TEXT NOT NULL,
    closed_by INTEGER NOT NULL,
    as_of_date TEXT NOT NULL CHECK (as_of_date IS date(as_of_date)),
    basis TEXT NOT NULL CHECK (basis IN ('pre_adjustment', 'gaap', 'tax')),
    ending_cash_cents INTEGER NOT NULL CHECK (typeof(ending_cash_cents) = 'integer'),
    net_income_cents INTEGER NOT NULL CHECK (typeof(net_income_cents) = 'integer'),
    total_assets_cents INTEGER NOT NULL CHECK (typeof(total_assets_cents) = 'integer'),
    total_liabilities_cents INTEGER NOT NULL CHECK (typeof(total_liabilities_cents) = 'integer'),
    total_equity_cents INTEGER NOT NULL CHECK (typeof(total_equity_cents) = 'integer'),
    through_entry_number INTEGER NOT NULL CHECK (typeof(through_entry_number) = 'integer' AND through_entry_number >= 0),
    CHECK (total_assets_cents = total_liabilities_cents + total_equity_cents)
);

CREATE INDEX period_close_snapshot_period ON period_close_snapshot (period_id, closed_at);

CREATE TRIGGER period_close_snapshot_no_update
BEFORE UPDATE ON period_close_snapshot
BEGIN SELECT RAISE(ABORT, 'A close snapshot is never changed; a new close saves a new one'); END;
CREATE TRIGGER period_close_snapshot_no_delete
BEFORE DELETE ON period_close_snapshot
BEGIN SELECT RAISE(ABORT, 'A close snapshot is never deleted'); END;

-- Area 13 (section 6): the period balance summary. Derived, written only by ledger.py when it posts (never by a
-- trigger, H4), so it is on area 18's derived exempt list and has no audit triggers. Nullable keys are made unique
-- with COALESCE(key, 0). dimension_set_id has no foreign key here: area 10 adds dimension_set and its link.
CREATE TABLE ledger_period_balance (
    period_id INTEGER NOT NULL REFERENCES fiscal_period(period_id),
    account_id INTEGER NOT NULL REFERENCES account(account_id),
    entity_id INTEGER REFERENCES company_entity(entity_id),
    project_id INTEGER REFERENCES project(project_id),
    cost_code_id INTEGER REFERENCES cost_code(cost_code_id),
    dimension_set_id INTEGER,
    debit_cents INTEGER NOT NULL DEFAULT 0 CHECK (typeof(debit_cents) = 'integer' AND debit_cents >= 0),
    credit_cents INTEGER NOT NULL DEFAULT 0 CHECK (typeof(credit_cents) = 'integer' AND credit_cents >= 0),
    line_count INTEGER NOT NULL DEFAULT 0 CHECK (typeof(line_count) = 'integer' AND line_count >= 0)
);

CREATE UNIQUE INDEX ledger_period_balance_key ON ledger_period_balance
    (period_id, account_id, COALESCE(entity_id, 0), COALESCE(project_id, 0), COALESCE(cost_code_id, 0),
     COALESCE(dimension_set_id, 0));
CREATE INDEX idx_journal_entry_lock_area_code ON journal_entry (lock_area_code);
CREATE INDEX idx_journal_entry_period_posted ON journal_entry (period_id, is_posted);
-- Area 12: the "Posted automatically" review list is a query over origin = 'Rule'.
CREATE INDEX idx_journal_entry_rule_posted ON journal_entry (posted_at) WHERE origin = 'Rule';

-- "AI and vendor enablers" slice, part 1 (Areas 18 and 20; owner 2026-12-01 01:05, 20:40, 21:30). Column names are
-- planning proposals unless an owner rule names them.
-- AI settings: one row per company. The controls (Block Post while amber, assistant auto-post) are Company controls,
-- OFF by default, stored here beside the other AI settings. Turning "read company records" on needs an Admin or the
-- Master and a reason (service rule; the reason is in the audit log).
CREATE TABLE ai_setting (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    provider TEXT,
    model_tier TEXT NOT NULL DEFAULT 'Recommended' CHECK (model_tier IN ('Recommended', 'Higher quality')),
    paid_plan_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (paid_plan_confirmed IN (0, 1)),
    who_may_use TEXT NOT NULL DEFAULT 'Everyone'
        CHECK (who_may_use IN ('Everyone', 'Admins and Controllers', 'Chosen roles')),
    monthly_cap_cents INTEGER NOT NULL DEFAULT 2500
        CHECK (typeof(monthly_cap_cents) = 'integer' AND monthly_cap_cents >= 0),
    per_person_cap_cents INTEGER
        CHECK (per_person_cap_cents IS NULL OR (typeof(per_person_cap_cents) = 'integer' AND per_person_cap_cents >= 0)),
    merchant_lookup_on INTEGER NOT NULL DEFAULT 0 CHECK (merchant_lookup_on IN (0, 1)),
    read_company_records INTEGER NOT NULL DEFAULT 0 CHECK (read_company_records IN (0, 1)),
    block_post_while_amber INTEGER NOT NULL DEFAULT 0 CHECK (block_post_while_amber IN (0, 1)),
    assistant_auto_post INTEGER NOT NULL DEFAULT 0 CHECK (assistant_auto_post IN (0, 1)),
    assistant_auto_post_limit_cents INTEGER NOT NULL DEFAULT 50000
        CHECK (typeof(assistant_auto_post_limit_cents) = 'integer' AND assistant_auto_post_limit_cents >= 0),
    warning_acknowledged_by INTEGER,
    warning_acknowledged_at TEXT,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK ((warning_acknowledged_by IS NULL) = (warning_acknowledged_at IS NULL))
);

INSERT INTO ai_setting (id) VALUES (1);

-- The removal list: the fixed list lives in the app; these are the terms an Admin added.
CREATE TABLE ai_removal_term (
    term_id INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(term)) BETWEEN 1 AND 200),
    added_by INTEGER NOT NULL,
    added_at TEXT NOT NULL
);

-- An agent run: one piece of work the assistant did, as a person.
CREATE TABLE agent_run (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (length(trim(kind)) > 0),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL DEFAULT 'Running' CHECK (status IN ('Running', 'Finished', 'Failed', 'Stopped')),
    model TEXT,
    agent_version TEXT,
    CHECK ((status = 'Running') = (finished_at IS NULL))
);

-- A suggestion a run made for a person to accept or dismiss. No model confidence is stored (owner 01:05).
CREATE TABLE agent_suggestion (
    suggestion_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES agent_run(run_id),
    record_type TEXT NOT NULL,
    record_id INTEGER,
    rationale TEXT,
    rule_citations TEXT,
    agent_version TEXT,
    status TEXT NOT NULL DEFAULT 'Proposed' CHECK (status IN ('Proposed', 'Accepted', 'Dismissed')),
    decided_by INTEGER,
    decided_at TEXT,
    CHECK ((decided_by IS NULL) = (decided_at IS NULL)),
    CHECK ((status = 'Proposed') = (decided_at IS NULL))
);

-- AI usage, insert-only (AG8): never the content or the key. Thinking tokens count as output. Cost in integer
-- millicents; usage_month is the company's local month (YYYY-MM), set by the service from context.today.
CREATE TABLE ai_usage (
    usage_id INTEGER PRIMARY KEY AUTOINCREMENT,
    used_at TEXT NOT NULL,
    usage_month TEXT NOT NULL CHECK (usage_month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'
                                     AND substr(usage_month, 6, 2) BETWEEN '01' AND '12'),
    user_id INTEGER,
    agent_run_id INTEGER REFERENCES agent_run(run_id),
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    form_code TEXT,
    input_tokens INTEGER NOT NULL CHECK (typeof(input_tokens) = 'integer' AND input_tokens >= 0),
    output_tokens INTEGER NOT NULL CHECK (typeof(output_tokens) = 'integer' AND output_tokens >= 0),
    cost_millicents INTEGER NOT NULL CHECK (typeof(cost_millicents) = 'integer' AND cost_millicents >= 0),
    outcome TEXT
);

-- The AI price table: per model, the price per million input and output tokens in integer millicents ($0.30 =
-- 30000), as of a date. Admin-editable; every change is in the audit log.
CREATE TABLE ai_model_price (
    price_id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_millicents_per_million INTEGER NOT NULL
        CHECK (typeof(input_millicents_per_million) = 'integer' AND input_millicents_per_million >= 0),
    output_millicents_per_million INTEGER NOT NULL
        CHECK (typeof(output_millicents_per_million) = 'integer' AND output_millicents_per_million >= 0),
    as_of TEXT NOT NULL CHECK (as_of IS date(as_of)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    UNIQUE (provider, model)
);

-- Looked-up merchants (the "Look up merchants on the web" setting, merchant name only), kept so a name is looked
-- up once.
CREATE TABLE merchant_lookup (
    merchant_id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_name TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(merchant_name)) BETWEEN 1 AND 200),
    summary TEXT,
    looked_up_at TEXT NOT NULL,
    looked_up_by INTEGER
);

-- The 1099 threshold by tax year (owner 12/02 07:15): payments made in that year; an Admin adds later years and every
-- change is audited. No row for a year means 1099 prep says the year's threshold is missing.
CREATE TABLE form_1099_threshold (
    tax_year INTEGER PRIMARY KEY CHECK (typeof(tax_year) = 'integer' AND tax_year BETWEEN 2000 AND 2999),
    threshold_cents INTEGER NOT NULL CHECK (typeof(threshold_cents) = 'integer' AND threshold_cents >= 0),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

INSERT INTO form_1099_threshold (tax_year, threshold_cents) VALUES (2025, 60000), (2026, 200000);

-- Capture inbox (Area 20 section 5, built in this slice; owner 01:05: one tray for Email, Upload and Chat).
CREATE TABLE capture_address (
    address_id INTEGER PRIMARY KEY AUTOINCREMENT,
    address TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(address)) > 0),
    item_type TEXT NOT NULL CHECK (item_type IN ('Delivery ticket', 'Pull ticket', 'Vendor bill', 'Supporting document',
                                                 'Job photo')),
    allowed_senders TEXT NOT NULL DEFAULT 'Users and vendor addresses on file'
        CHECK (allowed_senders IN ('Users and vendor addresses on file', 'Users only', 'Anyone')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

-- A message in the tray. The email columns are required for Email and optional otherwise; an upload or chat file
-- names who sent it and carries its content fingerprint, the never-booked-twice key (owner 01:05). run_id is the
-- agent run that read it.
CREATE TABLE capture_message (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL CHECK (source IN ('Email', 'Upload', 'Chat')),
    address_id INTEGER REFERENCES capture_address(address_id),
    provider_message_id TEXT,
    from_address TEXT,
    from_user_id INTEGER,
    from_contact_id INTEGER REFERENCES contact(contact_id),
    uploaded_by_user_id INTEGER,
    received_at TEXT NOT NULL,
    item_type TEXT CHECK (item_type IS NULL OR item_type IN ('Delivery ticket', 'Pull ticket', 'Vendor bill',
                                                             'Supporting document', 'Job photo', 'W-9')),
    project_id INTEGER REFERENCES project(project_id),
    match_method TEXT CHECK (match_method IS NULL OR match_method IN ('Per-job address', 'PO number', 'Vendor or address',
                                                                     'Sender''s jobs', 'Unsorted')),
    status TEXT NOT NULL CHECK (status IN ('Draft ready', 'Needs a job', 'Possible duplicate', 'Needs review',
                                           'Rejected sender', 'Reviewed', 'Discarded', 'Purged')),
    discard_reason_code TEXT,
    discard_reason_text TEXT,
    content_fingerprint TEXT,
    run_id INTEGER REFERENCES agent_run(run_id),
    purge_after TEXT CHECK (purge_after IS date(purge_after)),
    reprocess_count INTEGER NOT NULL DEFAULT 0 CHECK (reprocess_count >= 0),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (source <> 'Email' OR (address_id IS NOT NULL AND provider_message_id IS NOT NULL
                                 AND from_address IS NOT NULL AND uploaded_by_user_id IS NULL)),
    CHECK (source = 'Email' OR (uploaded_by_user_id IS NOT NULL AND content_fingerprint IS NOT NULL)),
    CHECK (status <> 'Discarded' OR discard_reason_code IS NOT NULL),
    CHECK (discard_reason_code IS NOT 'Other' OR length(trim(discard_reason_text)) >= 10)
);

-- An email is booked once per address; an upload or chat file once by its content (owner 01:05).
CREATE UNIQUE INDEX capture_message_provider_unique ON capture_message (address_id, provider_message_id)
    WHERE source = 'Email';
-- Owner 12/02 07:15: unique only among messages that are not Discarded (a Purged message was discarded first), so
-- a file whose earlier draft was discarded can be uploaded again, like the Area 12 duplicate-file rule.
CREATE UNIQUE INDEX capture_message_fingerprint_unique ON capture_message (content_fingerprint)
    WHERE source IN ('Upload', 'Chat') AND status NOT IN ('Discarded', 'Purged');

-- A draft read from a message (or typed by a person). 'Vendor' is the W-9 target: a New vendor (owner 01:05).
CREATE TABLE capture_draft (
    draft_id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id INTEGER NOT NULL REFERENCES capture_message(message_id),
    target_type TEXT NOT NULL CHECK (target_type IN ('Goods receipt', 'Pull ticket', 'Vendor bill', 'Vendor document',
                                                     'Job attachment', 'Vendor')),
    fields_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(fields_json)),
    origin TEXT NOT NULL CHECK (origin IN ('Agent', 'Person')),
    run_id INTEGER REFERENCES agent_run(run_id),
    confirmed_by INTEGER,
    confirmed_at TEXT,
    target_id INTEGER,
    question_for_user_id INTEGER,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (origin <> 'Agent' OR run_id IS NOT NULL),
    CHECK ((confirmed_by IS NULL) = (confirmed_at IS NULL))
);

CREATE INDEX idx_agent_suggestion_run_id ON agent_suggestion (run_id);
CREATE INDEX idx_ai_usage_agent_run_id ON ai_usage (agent_run_id);
CREATE INDEX idx_ai_usage_month_user ON ai_usage (usage_month, user_id);
CREATE INDEX idx_capture_message_address_id ON capture_message (address_id);
CREATE INDEX idx_capture_message_from_contact_id ON capture_message (from_contact_id);
CREATE INDEX idx_capture_message_project_id ON capture_message (project_id);
CREATE INDEX idx_capture_message_run_id ON capture_message (run_id);
CREATE INDEX idx_capture_draft_message_id ON capture_draft (message_id);
CREATE INDEX idx_capture_draft_run_id ON capture_draft (run_id);

-- "AI and vendor enablers" part 3 (Areas 3 and 9; owner 2026-12-01, wire at 0.3850 a foot; owner 12/02 to build the
-- PO line and receipt tables now). Unit prices and unit costs carry up to 4 decimals of a dollar, stored as integer
-- hundredths of a cent (`*_hundredth_cents`: $0.3850 = 3850, $767.5000 = 7675000); amounts stay whole cents.
-- Area 9 section 3: units. Codes are unique ignoring case; a unit is never deleted, only made inactive.
CREATE TABLE unit_of_measure (
    unit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL CHECK (length(trim(code)) BETWEEN 1 AND 10),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    is_shipped INTEGER NOT NULL DEFAULT 0 CHECK (is_shipped IN (0, 1)),
    sort_order INTEGER,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

CREATE UNIQUE INDEX unit_of_measure_code_unique ON unit_of_measure (lower(trim(code)));

INSERT INTO unit_of_measure (code, is_shipped, sort_order) VALUES
    ('ea', 1, 1), ('ft', 1, 2), ('kW', 1, 3), ('hr', 1, 4), ('ls', 1, 5),
    ('box', 1, 6), ('cnt', 1, 7), ('day', 1, 8), ('sf', 1, 9), ('kit', 1, 10);

-- Area 9 section 4: material codes (service-assigned MAT- codes, never reused; never deleted, only made inactive).
CREATE TABLE material_code (
    material_id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE CHECK (code GLOB 'MAT-[0-9][0-9][0-9]*' AND substr(code, 5) NOT GLOB '*[^0-9]*'),
    description TEXT NOT NULL CHECK (length(trim(description)) > 0),
    vendor_id INTEGER REFERENCES contact(contact_id),
    vendor_sku TEXT,
    item_sku TEXT,
    reorder_point REAL CHECK (reorder_point IS NULL OR reorder_point >= 0),
    is_service INTEGER NOT NULL DEFAULT 0 CHECK (is_service IN (0, 1)),
    unit_id INTEGER NOT NULL REFERENCES unit_of_measure(unit_id),
    cost_code_id INTEGER NOT NULL REFERENCES cost_code(cost_code_id),
    default_unit_cost_cents INTEGER NOT NULL DEFAULT 0
        CHECK (typeof(default_unit_cost_cents) = 'integer' AND default_unit_cost_cents >= 0),
    is_stocked INTEGER NOT NULL DEFAULT 0 CHECK (is_stocked IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1)
);

CREATE UNIQUE INDEX material_code_item_sku_unique ON material_code (item_sku) WHERE item_sku IS NOT NULL;

-- Area 9 section 6.1: one commitment record for materials and subcontracts.
CREATE TABLE purchase_order (
    po_id INTEGER PRIMARY KEY AUTOINCREMENT,
    po_number TEXT UNIQUE,
    po_type TEXT NOT NULL CHECK (po_type IN ('Materials', 'Subcontract')),
    vendor_id INTEGER NOT NULL REFERENCES contact(contact_id),
    project_id INTEGER REFERENCES project(project_id),
    contract_id INTEGER REFERENCES contract(contract_id),
    issue_date TEXT CHECK (issue_date IS date(issue_date)),
    expected_on TEXT CHECK (expected_on IS date(expected_on)),
    status TEXT NOT NULL DEFAULT 'Draft' CHECK (status IN ('Draft', 'Pending approval', 'Approved', 'Sent',
                                                           'Partially received', 'Received', 'Closed', 'Cancelled')),
    committed_at TEXT,
    sent_method TEXT CHECK (sent_method IS NULL OR sent_method IN ('Email', 'Printed', 'Marked as sent')),
    sent_by INTEGER,
    sent_at TEXT,
    retainage_pct REAL CHECK (retainage_pct IS NULL OR (retainage_pct >= 0 AND retainage_pct <= 100)),
    revision_no INTEGER NOT NULL DEFAULT 0 CHECK (revision_no >= 0),
    approval_request_id INTEGER REFERENCES approval_request(request_id),
    terms TEXT,
    closed_at TEXT,
    close_reason_code TEXT,
    close_reason_text TEXT,
    origin TEXT NOT NULL DEFAULT 'Human' CHECK (origin IN ('Human', 'Agent', 'Import', 'System')),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (po_type = 'Subcontract' OR retainage_pct IS NULL),
    CHECK ((sent_method IS NULL) = (sent_at IS NULL) AND (sent_at IS NULL) = (sent_by IS NULL)),
    CHECK ((status = 'Closed') = (closed_at IS NOT NULL)),
    CHECK (closed_at IS NULL OR close_reason_code IS NOT NULL),
    CHECK (close_reason_code IS NOT 'Other' OR length(trim(close_reason_text)) >= 10)
);

-- Unit cost to 4 decimals (hundredths of a cent); the amount is whole cents (the service rounds half up).
CREATE TABLE purchase_order_line (
    po_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    po_id INTEGER NOT NULL REFERENCES purchase_order(po_id),
    line_no INTEGER NOT NULL CHECK (line_no >= 1),
    line_type TEXT NOT NULL CHECK (line_type IN ('Item', 'Subcontract work')),
    material_id INTEGER REFERENCES material_code(material_id),
    description TEXT,
    quantity REAL NOT NULL CHECK (quantity >= 0),
    unit_id INTEGER REFERENCES unit_of_measure(unit_id),
    unit_cost_hundredth_cents INTEGER NOT NULL DEFAULT 0
        CHECK (typeof(unit_cost_hundredth_cents) = 'integer' AND unit_cost_hundredth_cents >= 0),
    amount_cents INTEGER NOT NULL DEFAULT 0 CHECK (typeof(amount_cents) = 'integer' AND amount_cents >= 0),
    project_id INTEGER REFERENCES project(project_id),
    cost_code_id INTEGER NOT NULL REFERENCES cost_code(cost_code_id),
    account_id INTEGER REFERENCES account(account_id),
    expected_on TEXT CHECK (expected_on IS date(expected_on)),
    match_type TEXT NOT NULL CHECK (match_type IN ('Two-way', 'Three-way')),
    tax_rate_id INTEGER REFERENCES tax_rate(tax_rate_id),
    scheduled_value_cents INTEGER CHECK (scheduled_value_cents IS NULL
                                         OR (typeof(scheduled_value_cents) = 'integer' AND scheduled_value_cents >= 0)),
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    UNIQUE (po_id, line_no),
    CHECK ((line_type = 'Item') = (material_id IS NOT NULL))
);

-- Area 9 section 7: receipts. A posted receipt is voided by reversal, never edited (service).
CREATE TABLE goods_receipt (
    receipt_id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_no TEXT UNIQUE,
    po_id INTEGER NOT NULL REFERENCES purchase_order(po_id),
    kind TEXT NOT NULL CHECK (kind IN ('Warehouse', 'Job site')),
    project_id INTEGER REFERENCES project(project_id),
    received_on TEXT NOT NULL CHECK (received_on IS date(received_on)),
    received_by INTEGER,
    status TEXT NOT NULL DEFAULT 'Posted' CHECK (status IN ('Posted', 'Voided')),
    entry_id INTEGER UNIQUE REFERENCES journal_entry(entry_id),
    operation_id TEXT UNIQUE,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version >= 1),
    CHECK (kind <> 'Job site' OR project_id IS NOT NULL)
);

-- The PO line's unit cost (stock and job cost at actual PO cost), to 4 decimals; the amount is whole cents.
CREATE TABLE goods_receipt_line (
    receipt_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_id INTEGER NOT NULL REFERENCES goods_receipt(receipt_id),
    po_line_id INTEGER NOT NULL REFERENCES purchase_order_line(po_line_id),
    quantity REAL NOT NULL CHECK (quantity > 0),
    unit_cost_hundredth_cents INTEGER NOT NULL
        CHECK (typeof(unit_cost_hundredth_cents) = 'integer' AND unit_cost_hundredth_cents >= 0),
    amount_cents INTEGER NOT NULL CHECK (typeof(amount_cents) = 'integer' AND amount_cents >= 0)
);

CREATE INDEX idx_material_code_vendor_id ON material_code (vendor_id);
CREATE INDEX idx_material_code_unit_id ON material_code (unit_id);
CREATE INDEX idx_material_code_cost_code_id ON material_code (cost_code_id);
CREATE INDEX idx_purchase_order_vendor_id ON purchase_order (vendor_id);
CREATE INDEX idx_purchase_order_project_id ON purchase_order (project_id);
CREATE INDEX idx_purchase_order_contract_id ON purchase_order (contract_id);
CREATE INDEX idx_purchase_order_approval_request_id ON purchase_order (approval_request_id);
CREATE INDEX idx_purchase_order_line_po_id ON purchase_order_line (po_id);
CREATE INDEX idx_purchase_order_line_material_id ON purchase_order_line (material_id);
CREATE INDEX idx_purchase_order_line_unit_id ON purchase_order_line (unit_id);
CREATE INDEX idx_purchase_order_line_project_id ON purchase_order_line (project_id);
CREATE INDEX idx_purchase_order_line_cost_code_id ON purchase_order_line (cost_code_id);
CREATE INDEX idx_purchase_order_line_account_id ON purchase_order_line (account_id);
CREATE INDEX idx_purchase_order_line_tax_rate_id ON purchase_order_line (tax_rate_id);
CREATE INDEX idx_goods_receipt_po_id ON goods_receipt (po_id);
CREATE INDEX idx_goods_receipt_project_id ON goods_receipt (project_id);
CREATE INDEX idx_goods_receipt_line_receipt_id ON goods_receipt_line (receipt_id);
CREATE INDEX idx_goods_receipt_line_po_line_id ON goods_receipt_line (po_line_id);

-- Area 12: foreign-key indexes (the schema test refuses an unindexed foreign key).
CREATE INDEX idx_import_batch_bank_account_id ON import_batch (bank_account_id);
-- Area 12 (owner 2026-12-01 08:45, 09:05): the same statement file is imported once per bank or card account. Undo
-- import sets the batch to Voided, which frees the file. COALESCE: a batch with no status yet is active.
CREATE UNIQUE INDEX import_batch_statement_file_unique ON import_batch (bank_account_id, file_sha256)
    WHERE batch_type = 'Bank statement' AND COALESCE(status, '') <> 'Voided';
CREATE INDEX idx_bank_reconciliation_bank_account_id ON bank_reconciliation (bank_account_id);
CREATE INDEX idx_bank_rule_bank_account_id ON bank_rule (bank_account_id);
CREATE INDEX idx_bank_rule_account_id ON bank_rule (account_id);
CREATE INDEX idx_bank_rule_project_id ON bank_rule (project_id);
CREATE INDEX idx_bank_rule_cost_code_id ON bank_rule (cost_code_id);
CREATE INDEX idx_deposit_bank_account_id ON deposit (bank_account_id);
CREATE INDEX idx_deposit_line_payment_id ON deposit_line (payment_id);
CREATE INDEX idx_bank_transfer_from ON bank_transfer (from_bank_account_id);
CREATE INDEX idx_bank_transfer_to ON bank_transfer (to_bank_account_id);
CREATE INDEX idx_company_settings_reconciliation_discrepancies ON company_settings (reconciliation_discrepancies_acct_id);

-- Area 13: foreign-key indexes (the schema test refuses an unindexed foreign key).
CREATE INDEX idx_period_lock_period_id ON period_lock (period_id);
CREATE INDEX idx_period_lock_area_code ON period_lock (area_code);
CREATE INDEX idx_period_lock_account_id ON period_lock (account_id);
CREATE INDEX idx_period_close_check_step_code ON period_close_check (step_code);
CREATE INDEX idx_close_task_template_check_code ON close_task_template (check_code);
CREATE INDEX idx_close_task_template_step_code ON close_task_template (step_code);
CREATE INDEX idx_close_task_template_owner_role_code ON close_task_template (owner_role_code);
CREATE INDEX idx_close_task_template_dependency_depends_on ON close_task_template_dependency (depends_on_task_id);
CREATE INDEX idx_close_task_template_task_id ON close_task (template_task_id);
CREATE INDEX idx_close_task_check_code ON close_task (check_code);
CREATE INDEX idx_close_task_step_code ON close_task (step_code);
CREATE INDEX idx_close_task_owner_role_code ON close_task (owner_role_code);
CREATE INDEX idx_close_task_area_code ON close_task (area_code);
CREATE INDEX idx_ledger_period_balance_account_id ON ledger_period_balance (account_id);
CREATE INDEX idx_ledger_period_balance_entity_id ON ledger_period_balance (entity_id);
CREATE INDEX idx_ledger_period_balance_project_id ON ledger_period_balance (project_id);
CREATE INDEX idx_ledger_period_balance_cost_code_id ON ledger_period_balance (cost_code_id);

-- Custom fields: one typed value per field and record; the column used matches the field's type.
CREATE TABLE custom_field_def (
    field_id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_type TEXT NOT NULL CHECK (record_type IN ('Contact', 'Invoice', 'Bill', 'Project', 'Estimate')),
    field_key TEXT NOT NULL,
    label TEXT NOT NULL,
    data_type TEXT NOT NULL CHECK (data_type IN ('Text', 'Number', 'Money', 'Date', 'Yes/No', 'Choice')),
    choices_json TEXT,
    is_required INTEGER NOT NULL DEFAULT 0 CHECK (is_required IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    UNIQUE (record_type, field_key)
);

CREATE TABLE custom_field_value (
    value_id INTEGER PRIMARY KEY AUTOINCREMENT,
    field_id INTEGER NOT NULL REFERENCES custom_field_def(field_id),
    record_id INTEGER NOT NULL,
    value_text TEXT,
    value_number REAL,
    value_cents INTEGER CHECK (value_cents IS NULL OR typeof(value_cents) = 'integer'),
    value_date TEXT CHECK (value_date IS date(value_date)),
    value_bool INTEGER CHECK (value_bool IS NULL OR value_bool IN (0, 1)),
    UNIQUE (field_id, record_id),
    CHECK ((value_text IS NOT NULL) + (value_number IS NOT NULL) + (value_cents IS NOT NULL)
           + (value_date IS NOT NULL) + (value_bool IS NOT NULL) <= 1)
);

CREATE TRIGGER custom_field_value_type_insert
BEFORE INSERT ON custom_field_value
WHEN NOT EXISTS (
    SELECT 1 FROM custom_field_def AS d WHERE d.field_id = NEW.field_id AND (
        (NEW.value_text IS NULL AND NEW.value_number IS NULL AND NEW.value_cents IS NULL
         AND NEW.value_date IS NULL AND NEW.value_bool IS NULL)
        OR (d.data_type IN ('Text', 'Choice') AND NEW.value_text IS NOT NULL)
        OR (d.data_type = 'Number' AND NEW.value_number IS NOT NULL)
        OR (d.data_type = 'Money' AND NEW.value_cents IS NOT NULL)
        OR (d.data_type = 'Date' AND NEW.value_date IS NOT NULL)
        OR (d.data_type = 'Yes/No' AND NEW.value_bool IS NOT NULL)))
BEGIN SELECT RAISE(ABORT, 'A custom field value must use the column of its field''s type'); END;

CREATE TRIGGER custom_field_value_type_update
BEFORE UPDATE ON custom_field_value
WHEN NOT EXISTS (
    SELECT 1 FROM custom_field_def AS d WHERE d.field_id = NEW.field_id AND (
        (NEW.value_text IS NULL AND NEW.value_number IS NULL AND NEW.value_cents IS NULL
         AND NEW.value_date IS NULL AND NEW.value_bool IS NULL)
        OR (d.data_type IN ('Text', 'Choice') AND NEW.value_text IS NOT NULL)
        OR (d.data_type = 'Number' AND NEW.value_number IS NOT NULL)
        OR (d.data_type = 'Money' AND NEW.value_cents IS NOT NULL)
        OR (d.data_type = 'Date' AND NEW.value_date IS NOT NULL)
        OR (d.data_type = 'Yes/No' AND NEW.value_bool IS NOT NULL)))
BEGIN SELECT RAISE(ABORT, 'A custom field value must use the column of its field''s type'); END;

-- Per-user list settings (user ids are master ids, plain integers; section 4).
CREATE TABLE user_list_pref (
    user_id INTEGER NOT NULL,
    list_key TEXT NOT NULL,
    columns_json TEXT,
    sort_json TEXT,
    page_size INTEGER CHECK (page_size IS NULL OR (typeof(page_size) = 'integer' AND page_size > 0)),
    PRIMARY KEY (user_id, list_key)
);

CREATE TABLE saved_view (
    view_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    list_key TEXT NOT NULL,
    name TEXT NOT NULL,
    filters_json TEXT,
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    UNIQUE (user_id, list_key, name)
);

CREATE TABLE alert_dismissal (
    user_id INTEGER NOT NULL,
    alert_key TEXT NOT NULL,
    dismissed_at TEXT NOT NULL,
    until_at TEXT,
    PRIMARY KEY (user_id, alert_key)
);

-- A contact's tax id and exemption certificate number reach the audit log as their last four characters only
-- (K4: tax ids are masked outside the contact record).
CREATE TRIGGER audit_contact_insert
AFTER INSERT ON contact
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'contact', NEW.contact_id,
        'Insert',
        NULL,
        json_object(
            'contact_id', NEW.contact_id,
            'name', NEW.name,
            'bir_registered_name', NEW.bir_registered_name,
            'entity_type', NEW.entity_type,
            'is_customer', NEW.is_customer,
            'is_vendor', NEW.is_vendor,
            'is_employee', NEW.is_employee,
            'email', NEW.email,
            'phone', NEW.phone,
            'address', NEW.address,
            'tax_id_last4', substr(NEW.tax_id, -4),
            'is_active', NEW.is_active,
            'mailing_street', NEW.mailing_street,
            'mailing_city', NEW.mailing_city,
            'mailing_state', NEW.mailing_state,
            'mailing_zip', NEW.mailing_zip,
            'customer_code', NEW.customer_code,
            'vendor_code', NEW.vendor_code,
            'customer_type', NEW.customer_type,
            'first_name', NEW.first_name,
            'last_name', NEW.last_name,
            'tax_exempt_status', NEW.tax_exempt_status,
            'exemption_reason', NEW.exemption_reason,
            'exemption_cert_no_last4', substr(NEW.exemption_cert_no, -4),
            'exemption_expires_at', NEW.exemption_expires_at,
            'bank_details_on_file', NEW.bank_details_on_file,
            'bank_payee_id', NEW.bank_payee_id,
            'memo', NEW.memo,
            'payment_term_id', NEW.payment_term_id,
            'tax_classification', NEW.tax_classification,
            'is_1099', NEW.is_1099,
            'legal_name', NEW.legal_name,
            'remit_to_address', NEW.remit_to_address,
            'contact_name', NEW.contact_name),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_contact_update
AFTER UPDATE ON contact
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'contact', NEW.contact_id,
        'Update',
        json_object(
            'contact_id', OLD.contact_id,
            'name', OLD.name,
            'bir_registered_name', OLD.bir_registered_name,
            'entity_type', OLD.entity_type,
            'is_customer', OLD.is_customer,
            'is_vendor', OLD.is_vendor,
            'is_employee', OLD.is_employee,
            'email', OLD.email,
            'phone', OLD.phone,
            'address', OLD.address,
            'tax_id_last4', substr(OLD.tax_id, -4),
            'is_active', OLD.is_active,
            'mailing_street', OLD.mailing_street,
            'mailing_city', OLD.mailing_city,
            'mailing_state', OLD.mailing_state,
            'mailing_zip', OLD.mailing_zip,
            'customer_code', OLD.customer_code,
            'vendor_code', OLD.vendor_code,
            'customer_type', OLD.customer_type,
            'first_name', OLD.first_name,
            'last_name', OLD.last_name,
            'tax_exempt_status', OLD.tax_exempt_status,
            'exemption_reason', OLD.exemption_reason,
            'exemption_cert_no_last4', substr(OLD.exemption_cert_no, -4),
            'exemption_expires_at', OLD.exemption_expires_at,
            'bank_details_on_file', OLD.bank_details_on_file,
            'bank_payee_id', OLD.bank_payee_id,
            'memo', OLD.memo,
            'payment_term_id', OLD.payment_term_id,
            'tax_classification', OLD.tax_classification,
            'is_1099', OLD.is_1099,
            'legal_name', OLD.legal_name,
            'remit_to_address', OLD.remit_to_address,
            'contact_name', OLD.contact_name),
        json_object(
            'contact_id', NEW.contact_id,
            'name', NEW.name,
            'bir_registered_name', NEW.bir_registered_name,
            'entity_type', NEW.entity_type,
            'is_customer', NEW.is_customer,
            'is_vendor', NEW.is_vendor,
            'is_employee', NEW.is_employee,
            'email', NEW.email,
            'phone', NEW.phone,
            'address', NEW.address,
            'tax_id_last4', substr(NEW.tax_id, -4),
            'is_active', NEW.is_active,
            'mailing_street', NEW.mailing_street,
            'mailing_city', NEW.mailing_city,
            'mailing_state', NEW.mailing_state,
            'mailing_zip', NEW.mailing_zip,
            'customer_code', NEW.customer_code,
            'vendor_code', NEW.vendor_code,
            'customer_type', NEW.customer_type,
            'first_name', NEW.first_name,
            'last_name', NEW.last_name,
            'tax_exempt_status', NEW.tax_exempt_status,
            'exemption_reason', NEW.exemption_reason,
            'exemption_cert_no_last4', substr(NEW.exemption_cert_no, -4),
            'exemption_expires_at', NEW.exemption_expires_at,
            'bank_details_on_file', NEW.bank_details_on_file,
            'bank_payee_id', NEW.bank_payee_id,
            'memo', NEW.memo,
            'payment_term_id', NEW.payment_term_id,
            'tax_classification', NEW.tax_classification,
            'is_1099', NEW.is_1099,
            'legal_name', NEW.legal_name,
            'remit_to_address', NEW.remit_to_address,
            'contact_name', NEW.contact_name),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_contact_delete
AFTER DELETE ON contact
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'contact', OLD.contact_id,
        'Delete',
        json_object(
            'contact_id', OLD.contact_id,
            'name', OLD.name,
            'bir_registered_name', OLD.bir_registered_name,
            'entity_type', OLD.entity_type,
            'is_customer', OLD.is_customer,
            'is_vendor', OLD.is_vendor,
            'is_employee', OLD.is_employee,
            'email', OLD.email,
            'phone', OLD.phone,
            'address', OLD.address,
            'tax_id_last4', substr(OLD.tax_id, -4),
            'is_active', OLD.is_active,
            'mailing_street', OLD.mailing_street,
            'mailing_city', OLD.mailing_city,
            'mailing_state', OLD.mailing_state,
            'mailing_zip', OLD.mailing_zip,
            'customer_code', OLD.customer_code,
            'vendor_code', OLD.vendor_code,
            'customer_type', OLD.customer_type,
            'first_name', OLD.first_name,
            'last_name', OLD.last_name,
            'tax_exempt_status', OLD.tax_exempt_status,
            'exemption_reason', OLD.exemption_reason,
            'exemption_cert_no_last4', substr(OLD.exemption_cert_no, -4),
            'exemption_expires_at', OLD.exemption_expires_at,
            'bank_details_on_file', OLD.bank_details_on_file,
            'bank_payee_id', OLD.bank_payee_id,
            'memo', OLD.memo,
            'payment_term_id', OLD.payment_term_id,
            'tax_classification', OLD.tax_classification,
            'is_1099', OLD.is_1099,
            'legal_name', OLD.legal_name,
            'remit_to_address', OLD.remit_to_address,
            'contact_name', OLD.contact_name),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_contact_site_insert
AFTER INSERT ON contact_site
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'contact_site', NEW.site_id,
        'Insert',
        NULL,
        json_object(
            'site_id', NEW.site_id,
            'contact_id', NEW.contact_id,
            'name', NEW.name,
            'street', NEW.street,
            'city', NEW.city,
            'state', NEW.state,
            'zip', NEW.zip,
            'country', NEW.country,
            'is_billing', NEW.is_billing,
            'is_shipping', NEW.is_shipping,
            'is_active', NEW.is_active,
            'memo', NEW.memo),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_contact_site_update
AFTER UPDATE ON contact_site
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'contact_site', NEW.site_id,
        'Update',
        json_object(
            'site_id', OLD.site_id,
            'contact_id', OLD.contact_id,
            'name', OLD.name,
            'street', OLD.street,
            'city', OLD.city,
            'state', OLD.state,
            'zip', OLD.zip,
            'country', OLD.country,
            'is_billing', OLD.is_billing,
            'is_shipping', OLD.is_shipping,
            'is_active', OLD.is_active,
            'memo', OLD.memo),
        json_object(
            'site_id', NEW.site_id,
            'contact_id', NEW.contact_id,
            'name', NEW.name,
            'street', NEW.street,
            'city', NEW.city,
            'state', NEW.state,
            'zip', NEW.zip,
            'country', NEW.country,
            'is_billing', NEW.is_billing,
            'is_shipping', NEW.is_shipping,
            'is_active', NEW.is_active,
            'memo', NEW.memo),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_contact_site_delete
AFTER DELETE ON contact_site
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'contact_site', OLD.site_id,
        'Delete',
        json_object(
            'site_id', OLD.site_id,
            'contact_id', OLD.contact_id,
            'name', OLD.name,
            'street', OLD.street,
            'city', OLD.city,
            'state', OLD.state,
            'zip', OLD.zip,
            'country', OLD.country,
            'is_billing', OLD.is_billing,
            'is_shipping', OLD.is_shipping,
            'is_active', OLD.is_active,
            'memo', OLD.memo),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_entity_insert
AFTER INSERT ON company_entity
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_entity', NEW.entity_id,
        'Insert',
        NULL,
        json_object(
            'entity_id', NEW.entity_id,
            'code', NEW.code,
            'name', NEW.name,
            'parent_entity_id', NEW.parent_entity_id,
            'is_active', NEW.is_active,
            'is_eliminations', NEW.is_eliminations,
            'created_at', NEW.created_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_entity_update
AFTER UPDATE ON company_entity
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_entity', NEW.entity_id,
        'Update',
        json_object(
            'entity_id', OLD.entity_id,
            'code', OLD.code,
            'name', OLD.name,
            'parent_entity_id', OLD.parent_entity_id,
            'is_active', OLD.is_active,
            'is_eliminations', OLD.is_eliminations,
            'created_at', OLD.created_at),
        json_object(
            'entity_id', NEW.entity_id,
            'code', NEW.code,
            'name', NEW.name,
            'parent_entity_id', NEW.parent_entity_id,
            'is_active', NEW.is_active,
            'is_eliminations', NEW.is_eliminations,
            'created_at', NEW.created_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_entity_delete
AFTER DELETE ON company_entity
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_entity', OLD.entity_id,
        'Delete',
        json_object(
            'entity_id', OLD.entity_id,
            'code', OLD.code,
            'name', OLD.name,
            'parent_entity_id', OLD.parent_entity_id,
            'is_active', OLD.is_active,
            'is_eliminations', OLD.is_eliminations,
            'created_at', OLD.created_at),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_period_lock_insert
AFTER INSERT ON period_lock
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'period_lock', NEW.lock_id,
        'Insert',
        NULL,
        json_object(
            'lock_id', NEW.lock_id,
            'period_id', NEW.period_id,
            'kind', NEW.kind,
            'area_code', NEW.area_code,
            'account_id', NEW.account_id,
            'locked_by', NEW.locked_by,
            'locked_at', NEW.locked_at,
            'lock_reason', NEW.lock_reason,
            'unlocked_by', NEW.unlocked_by,
            'unlocked_at', NEW.unlocked_at,
            'unlock_reason', NEW.unlock_reason,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_period_lock_update
AFTER UPDATE ON period_lock
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'period_lock', NEW.lock_id,
        'Update',
        json_object(
            'lock_id', OLD.lock_id,
            'period_id', OLD.period_id,
            'kind', OLD.kind,
            'area_code', OLD.area_code,
            'account_id', OLD.account_id,
            'locked_by', OLD.locked_by,
            'locked_at', OLD.locked_at,
            'lock_reason', OLD.lock_reason,
            'unlocked_by', OLD.unlocked_by,
            'unlocked_at', OLD.unlocked_at,
            'unlock_reason', OLD.unlock_reason,
            'row_version', OLD.row_version),
        json_object(
            'lock_id', NEW.lock_id,
            'period_id', NEW.period_id,
            'kind', NEW.kind,
            'area_code', NEW.area_code,
            'account_id', NEW.account_id,
            'locked_by', NEW.locked_by,
            'locked_at', NEW.locked_at,
            'lock_reason', NEW.lock_reason,
            'unlocked_by', NEW.unlocked_by,
            'unlocked_at', NEW.unlocked_at,
            'unlock_reason', NEW.unlock_reason,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_period_lock_delete
AFTER DELETE ON period_lock
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'period_lock', OLD.lock_id,
        'Delete',
        json_object(
            'lock_id', OLD.lock_id,
            'period_id', OLD.period_id,
            'kind', OLD.kind,
            'area_code', OLD.area_code,
            'account_id', OLD.account_id,
            'locked_by', OLD.locked_by,
            'locked_at', OLD.locked_at,
            'lock_reason', OLD.lock_reason,
            'unlocked_by', OLD.unlocked_by,
            'unlocked_at', OLD.unlocked_at,
            'unlock_reason', OLD.unlock_reason,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_lock_area_insert
AFTER INSERT ON lock_area
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'lock_area', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'area_code', NEW.area_code,
            'label', NEW.label,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_lock_area_update
AFTER UPDATE ON lock_area
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'lock_area', NEW.rowid,
        'Update',
        json_object(
            'area_code', OLD.area_code,
            'label', OLD.label,
            'sort_order', OLD.sort_order),
        json_object(
            'area_code', NEW.area_code,
            'label', NEW.label,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_lock_area_delete
AFTER DELETE ON lock_area
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'lock_area', OLD.rowid,
        'Delete',
        json_object(
            'area_code', OLD.area_code,
            'label', OLD.label,
            'sort_order', OLD.sort_order),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_step_insert
AFTER INSERT ON close_step
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_step', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'step_code', NEW.step_code,
            'name', NEW.name,
            'sort_order', NEW.sort_order,
            'is_system', NEW.is_system,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_step_update
AFTER UPDATE ON close_step
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_step', NEW.rowid,
        'Update',
        json_object(
            'step_code', OLD.step_code,
            'name', OLD.name,
            'sort_order', OLD.sort_order,
            'is_system', OLD.is_system,
            'row_version', OLD.row_version),
        json_object(
            'step_code', NEW.step_code,
            'name', NEW.name,
            'sort_order', NEW.sort_order,
            'is_system', NEW.is_system,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_step_delete
AFTER DELETE ON close_step
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_step', OLD.rowid,
        'Delete',
        json_object(
            'step_code', OLD.step_code,
            'name', OLD.name,
            'sort_order', OLD.sort_order,
            'is_system', OLD.is_system,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_period_close_check_insert
AFTER INSERT ON period_close_check
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'period_close_check', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'check_code', NEW.check_code,
            'mode', NEW.mode,
            'step_code', NEW.step_code,
            'name', NEW.name,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_period_close_check_update
AFTER UPDATE ON period_close_check
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'period_close_check', NEW.rowid,
        'Update',
        json_object(
            'check_code', OLD.check_code,
            'mode', OLD.mode,
            'step_code', OLD.step_code,
            'name', OLD.name,
            'row_version', OLD.row_version),
        json_object(
            'check_code', NEW.check_code,
            'mode', NEW.mode,
            'step_code', NEW.step_code,
            'name', NEW.name,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_period_close_check_delete
AFTER DELETE ON period_close_check
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'period_close_check', OLD.rowid,
        'Delete',
        json_object(
            'check_code', OLD.check_code,
            'mode', OLD.mode,
            'step_code', OLD.step_code,
            'name', OLD.name,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_template_insert
AFTER INSERT ON close_task_template
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_template', NEW.template_task_id,
        'Insert',
        NULL,
        json_object(
            'template_task_id', NEW.template_task_id,
            'kind', NEW.kind,
            'check_code', NEW.check_code,
            'name', NEW.name,
            'step_code', NEW.step_code,
            'owner_user_id', NEW.owner_user_id,
            'owner_role_code', NEW.owner_role_code,
            'due_type', NEW.due_type,
            'due_n', NEW.due_n,
            'how_to', NEW.how_to,
            'needs_attachment', NEW.needs_attachment,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_template_update
AFTER UPDATE ON close_task_template
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_template', NEW.template_task_id,
        'Update',
        json_object(
            'template_task_id', OLD.template_task_id,
            'kind', OLD.kind,
            'check_code', OLD.check_code,
            'name', OLD.name,
            'step_code', OLD.step_code,
            'owner_user_id', OLD.owner_user_id,
            'owner_role_code', OLD.owner_role_code,
            'due_type', OLD.due_type,
            'due_n', OLD.due_n,
            'how_to', OLD.how_to,
            'needs_attachment', OLD.needs_attachment,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order,
            'row_version', OLD.row_version),
        json_object(
            'template_task_id', NEW.template_task_id,
            'kind', NEW.kind,
            'check_code', NEW.check_code,
            'name', NEW.name,
            'step_code', NEW.step_code,
            'owner_user_id', NEW.owner_user_id,
            'owner_role_code', NEW.owner_role_code,
            'due_type', NEW.due_type,
            'due_n', NEW.due_n,
            'how_to', NEW.how_to,
            'needs_attachment', NEW.needs_attachment,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_template_delete
AFTER DELETE ON close_task_template
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_template', OLD.template_task_id,
        'Delete',
        json_object(
            'template_task_id', OLD.template_task_id,
            'kind', OLD.kind,
            'check_code', OLD.check_code,
            'name', OLD.name,
            'step_code', OLD.step_code,
            'owner_user_id', OLD.owner_user_id,
            'owner_role_code', OLD.owner_role_code,
            'due_type', OLD.due_type,
            'due_n', OLD.due_n,
            'how_to', OLD.how_to,
            'needs_attachment', OLD.needs_attachment,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_template_dependency_insert
AFTER INSERT ON close_task_template_dependency
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_template_dependency', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'task_id', NEW.task_id,
            'depends_on_task_id', NEW.depends_on_task_id,
            'is_builtin', NEW.is_builtin),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_template_dependency_update
AFTER UPDATE ON close_task_template_dependency
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_template_dependency', NEW.rowid,
        'Update',
        json_object(
            'task_id', OLD.task_id,
            'depends_on_task_id', OLD.depends_on_task_id,
            'is_builtin', OLD.is_builtin),
        json_object(
            'task_id', NEW.task_id,
            'depends_on_task_id', NEW.depends_on_task_id,
            'is_builtin', NEW.is_builtin),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_template_dependency_delete
AFTER DELETE ON close_task_template_dependency
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_template_dependency', OLD.rowid,
        'Delete',
        json_object(
            'task_id', OLD.task_id,
            'depends_on_task_id', OLD.depends_on_task_id,
            'is_builtin', OLD.is_builtin),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_insert
AFTER INSERT ON close_task
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task', NEW.task_id,
        'Insert',
        NULL,
        json_object(
            'task_id', NEW.task_id,
            'period_id', NEW.period_id,
            'template_task_id', NEW.template_task_id,
            'kind', NEW.kind,
            'check_code', NEW.check_code,
            'name', NEW.name,
            'step_code', NEW.step_code,
            'owner_user_id', NEW.owner_user_id,
            'owner_role_code', NEW.owner_role_code,
            'due_type', NEW.due_type,
            'due_n', NEW.due_n,
            'how_to', NEW.how_to,
            'needs_attachment', NEW.needs_attachment,
            'sort_order', NEW.sort_order,
            'area_code', NEW.area_code,
            'status', NEW.status,
            'done_by', NEW.done_by,
            'done_at', NEW.done_at,
            'done_note', NEW.done_note,
            'skip_reason', NEW.skip_reason,
            'skipped_by', NEW.skipped_by,
            'skipped_at', NEW.skipped_at,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_update
AFTER UPDATE ON close_task
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task', NEW.task_id,
        'Update',
        json_object(
            'task_id', OLD.task_id,
            'period_id', OLD.period_id,
            'template_task_id', OLD.template_task_id,
            'kind', OLD.kind,
            'check_code', OLD.check_code,
            'name', OLD.name,
            'step_code', OLD.step_code,
            'owner_user_id', OLD.owner_user_id,
            'owner_role_code', OLD.owner_role_code,
            'due_type', OLD.due_type,
            'due_n', OLD.due_n,
            'how_to', OLD.how_to,
            'needs_attachment', OLD.needs_attachment,
            'sort_order', OLD.sort_order,
            'area_code', OLD.area_code,
            'status', OLD.status,
            'done_by', OLD.done_by,
            'done_at', OLD.done_at,
            'done_note', OLD.done_note,
            'skip_reason', OLD.skip_reason,
            'skipped_by', OLD.skipped_by,
            'skipped_at', OLD.skipped_at,
            'row_version', OLD.row_version),
        json_object(
            'task_id', NEW.task_id,
            'period_id', NEW.period_id,
            'template_task_id', NEW.template_task_id,
            'kind', NEW.kind,
            'check_code', NEW.check_code,
            'name', NEW.name,
            'step_code', NEW.step_code,
            'owner_user_id', NEW.owner_user_id,
            'owner_role_code', NEW.owner_role_code,
            'due_type', NEW.due_type,
            'due_n', NEW.due_n,
            'how_to', NEW.how_to,
            'needs_attachment', NEW.needs_attachment,
            'sort_order', NEW.sort_order,
            'area_code', NEW.area_code,
            'status', NEW.status,
            'done_by', NEW.done_by,
            'done_at', NEW.done_at,
            'done_note', NEW.done_note,
            'skip_reason', NEW.skip_reason,
            'skipped_by', NEW.skipped_by,
            'skipped_at', NEW.skipped_at,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_delete
AFTER DELETE ON close_task
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task', OLD.task_id,
        'Delete',
        json_object(
            'task_id', OLD.task_id,
            'period_id', OLD.period_id,
            'template_task_id', OLD.template_task_id,
            'kind', OLD.kind,
            'check_code', OLD.check_code,
            'name', OLD.name,
            'step_code', OLD.step_code,
            'owner_user_id', OLD.owner_user_id,
            'owner_role_code', OLD.owner_role_code,
            'due_type', OLD.due_type,
            'due_n', OLD.due_n,
            'how_to', OLD.how_to,
            'needs_attachment', OLD.needs_attachment,
            'sort_order', OLD.sort_order,
            'area_code', OLD.area_code,
            'status', OLD.status,
            'done_by', OLD.done_by,
            'done_at', OLD.done_at,
            'done_note', OLD.done_note,
            'skip_reason', OLD.skip_reason,
            'skipped_by', OLD.skipped_by,
            'skipped_at', OLD.skipped_at,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_dependency_insert
AFTER INSERT ON close_task_dependency
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_dependency', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'task_id', NEW.task_id,
            'depends_on_task_id', NEW.depends_on_task_id,
            'is_builtin', NEW.is_builtin),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_dependency_update
AFTER UPDATE ON close_task_dependency
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_dependency', NEW.rowid,
        'Update',
        json_object(
            'task_id', OLD.task_id,
            'depends_on_task_id', OLD.depends_on_task_id,
            'is_builtin', OLD.is_builtin),
        json_object(
            'task_id', NEW.task_id,
            'depends_on_task_id', NEW.depends_on_task_id,
            'is_builtin', NEW.is_builtin),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_close_task_dependency_delete
AFTER DELETE ON close_task_dependency
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'close_task_dependency', OLD.rowid,
        'Delete',
        json_object(
            'task_id', OLD.task_id,
            'depends_on_task_id', OLD.depends_on_task_id,
            'is_builtin', OLD.is_builtin),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_holiday_insert
AFTER INSERT ON company_holiday
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_holiday', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'holiday_date', NEW.holiday_date,
            'name', NEW.name,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_holiday_update
AFTER UPDATE ON company_holiday
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_holiday', NEW.rowid,
        'Update',
        json_object(
            'holiday_date', OLD.holiday_date,
            'name', OLD.name,
            'row_version', OLD.row_version),
        json_object(
            'holiday_date', NEW.holiday_date,
            'name', NEW.name,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_company_holiday_delete
AFTER DELETE ON company_holiday
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'company_holiday', OLD.rowid,
        'Delete',
        json_object(
            'holiday_date', OLD.holiday_date,
            'name', OLD.name,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_period_close_snapshot_insert
AFTER INSERT ON period_close_snapshot
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'period_close_snapshot', NEW.snapshot_id,
        'Insert',
        NULL,
        json_object(
            'snapshot_id', NEW.snapshot_id,
            'period_id', NEW.period_id,
            'close_event_id', NEW.close_event_id,
            'closed_at', NEW.closed_at,
            'closed_by', NEW.closed_by,
            'as_of_date', NEW.as_of_date,
            'basis', NEW.basis,
            'ending_cash_cents', NEW.ending_cash_cents,
            'net_income_cents', NEW.net_income_cents,
            'total_assets_cents', NEW.total_assets_cents,
            'total_liabilities_cents', NEW.total_liabilities_cents,
            'total_equity_cents', NEW.total_equity_cents,
            'through_entry_number', NEW.through_entry_number),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_statement_line_insert
AFTER INSERT ON bank_statement_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_statement_line', NEW.statement_line_id,
        'Insert',
        NULL,
        json_object(
            'statement_line_id', NEW.statement_line_id,
            'bank_account_id', NEW.bank_account_id,
            'source', NEW.source,
            'import_batch_id', NEW.import_batch_id,
            'external_id', NEW.external_id,
            'posted_date', NEW.posted_date,
            'description', NEW.description,
            'amount_cents', NEW.amount_cents,
            'status', NEW.status,
            'recon_id', NEW.recon_id,
            'created_at', NEW.created_at,
            'check_number', NEW.check_number,
            'payee_text', NEW.payee_text,
            'fingerprint', NEW.fingerprint,
            'excluded_by', NEW.excluded_by,
            'excluded_at', NEW.excluded_at,
            'exclude_reason', NEW.exclude_reason,
            'posted_by', NEW.posted_by,
            'posted_at', NEW.posted_at,
            'origin', NEW.origin,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_statement_line_update
AFTER UPDATE ON bank_statement_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_statement_line', NEW.statement_line_id,
        'Update',
        json_object(
            'statement_line_id', OLD.statement_line_id,
            'bank_account_id', OLD.bank_account_id,
            'source', OLD.source,
            'import_batch_id', OLD.import_batch_id,
            'external_id', OLD.external_id,
            'posted_date', OLD.posted_date,
            'description', OLD.description,
            'amount_cents', OLD.amount_cents,
            'status', OLD.status,
            'recon_id', OLD.recon_id,
            'created_at', OLD.created_at,
            'check_number', OLD.check_number,
            'payee_text', OLD.payee_text,
            'fingerprint', OLD.fingerprint,
            'excluded_by', OLD.excluded_by,
            'excluded_at', OLD.excluded_at,
            'exclude_reason', OLD.exclude_reason,
            'posted_by', OLD.posted_by,
            'posted_at', OLD.posted_at,
            'origin', OLD.origin,
            'row_version', OLD.row_version),
        json_object(
            'statement_line_id', NEW.statement_line_id,
            'bank_account_id', NEW.bank_account_id,
            'source', NEW.source,
            'import_batch_id', NEW.import_batch_id,
            'external_id', NEW.external_id,
            'posted_date', NEW.posted_date,
            'description', NEW.description,
            'amount_cents', NEW.amount_cents,
            'status', NEW.status,
            'recon_id', NEW.recon_id,
            'created_at', NEW.created_at,
            'check_number', NEW.check_number,
            'payee_text', NEW.payee_text,
            'fingerprint', NEW.fingerprint,
            'excluded_by', NEW.excluded_by,
            'excluded_at', NEW.excluded_at,
            'exclude_reason', NEW.exclude_reason,
            'posted_by', NEW.posted_by,
            'posted_at', NEW.posted_at,
            'origin', NEW.origin,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_statement_line_delete
AFTER DELETE ON bank_statement_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_statement_line', OLD.statement_line_id,
        'Delete',
        json_object(
            'statement_line_id', OLD.statement_line_id,
            'bank_account_id', OLD.bank_account_id,
            'source', OLD.source,
            'import_batch_id', OLD.import_batch_id,
            'external_id', OLD.external_id,
            'posted_date', OLD.posted_date,
            'description', OLD.description,
            'amount_cents', OLD.amount_cents,
            'status', OLD.status,
            'recon_id', OLD.recon_id,
            'created_at', OLD.created_at,
            'check_number', OLD.check_number,
            'payee_text', OLD.payee_text,
            'fingerprint', OLD.fingerprint,
            'excluded_by', OLD.excluded_by,
            'excluded_at', OLD.excluded_at,
            'exclude_reason', OLD.exclude_reason,
            'posted_by', OLD.posted_by,
            'posted_at', OLD.posted_at,
            'origin', OLD.origin,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_statement_match_insert
AFTER INSERT ON bank_statement_match
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_statement_match', NEW.match_id,
        'Insert',
        NULL,
        json_object(
            'match_id', NEW.match_id,
            'statement_line_id', NEW.statement_line_id,
            'journal_line_id', NEW.journal_line_id,
            'record_type', NEW.record_type,
            'record_id', NEW.record_id,
            'match_kind', NEW.match_kind,
            'amount_cents', NEW.amount_cents,
            'matched_by', NEW.matched_by,
            'matched_at', NEW.matched_at,
            'released_at', NEW.released_at,
            'released_by', NEW.released_by,
            'release_reason', NEW.release_reason),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_statement_match_update
AFTER UPDATE ON bank_statement_match
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_statement_match', NEW.match_id,
        'Update',
        json_object(
            'match_id', OLD.match_id,
            'statement_line_id', OLD.statement_line_id,
            'journal_line_id', OLD.journal_line_id,
            'record_type', OLD.record_type,
            'record_id', OLD.record_id,
            'match_kind', OLD.match_kind,
            'amount_cents', OLD.amount_cents,
            'matched_by', OLD.matched_by,
            'matched_at', OLD.matched_at,
            'released_at', OLD.released_at,
            'released_by', OLD.released_by,
            'release_reason', OLD.release_reason),
        json_object(
            'match_id', NEW.match_id,
            'statement_line_id', NEW.statement_line_id,
            'journal_line_id', NEW.journal_line_id,
            'record_type', NEW.record_type,
            'record_id', NEW.record_id,
            'match_kind', NEW.match_kind,
            'amount_cents', NEW.amount_cents,
            'matched_by', NEW.matched_by,
            'matched_at', NEW.matched_at,
            'released_at', NEW.released_at,
            'released_by', NEW.released_by,
            'release_reason', NEW.release_reason),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_statement_match_delete
AFTER DELETE ON bank_statement_match
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_statement_match', OLD.match_id,
        'Delete',
        json_object(
            'match_id', OLD.match_id,
            'statement_line_id', OLD.statement_line_id,
            'journal_line_id', OLD.journal_line_id,
            'record_type', OLD.record_type,
            'record_id', OLD.record_id,
            'match_kind', OLD.match_kind,
            'amount_cents', OLD.amount_cents,
            'matched_by', OLD.matched_by,
            'matched_at', OLD.matched_at,
            'released_at', OLD.released_at,
            'released_by', OLD.released_by,
            'release_reason', OLD.release_reason),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_reconciliation_insert
AFTER INSERT ON bank_reconciliation
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_reconciliation', NEW.recon_id,
        'Insert',
        NULL,
        json_object(
            'recon_id', NEW.recon_id,
            'bank_account_id', NEW.bank_account_id,
            'beginning_balance_cents', NEW.beginning_balance_cents,
            'statement_date', NEW.statement_date,
            'statement_balance_cents', NEW.statement_balance_cents,
            'state', NEW.state,
            'finished_by', NEW.finished_by,
            'finished_at', NEW.finished_at,
            'changed_difference_cents', NEW.changed_difference_cents,
            'adjustment_entry_id', NEW.adjustment_entry_id,
            'statement_storage_key', NEW.statement_storage_key,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_reconciliation_update
AFTER UPDATE ON bank_reconciliation
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_reconciliation', NEW.recon_id,
        'Update',
        json_object(
            'recon_id', OLD.recon_id,
            'bank_account_id', OLD.bank_account_id,
            'beginning_balance_cents', OLD.beginning_balance_cents,
            'statement_date', OLD.statement_date,
            'statement_balance_cents', OLD.statement_balance_cents,
            'state', OLD.state,
            'finished_by', OLD.finished_by,
            'finished_at', OLD.finished_at,
            'changed_difference_cents', OLD.changed_difference_cents,
            'adjustment_entry_id', OLD.adjustment_entry_id,
            'statement_storage_key', OLD.statement_storage_key,
            'row_version', OLD.row_version),
        json_object(
            'recon_id', NEW.recon_id,
            'bank_account_id', NEW.bank_account_id,
            'beginning_balance_cents', NEW.beginning_balance_cents,
            'statement_date', NEW.statement_date,
            'statement_balance_cents', NEW.statement_balance_cents,
            'state', NEW.state,
            'finished_by', NEW.finished_by,
            'finished_at', NEW.finished_at,
            'changed_difference_cents', NEW.changed_difference_cents,
            'adjustment_entry_id', NEW.adjustment_entry_id,
            'statement_storage_key', NEW.statement_storage_key,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_reconciliation_delete
AFTER DELETE ON bank_reconciliation
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_reconciliation', OLD.recon_id,
        'Delete',
        json_object(
            'recon_id', OLD.recon_id,
            'bank_account_id', OLD.bank_account_id,
            'beginning_balance_cents', OLD.beginning_balance_cents,
            'statement_date', OLD.statement_date,
            'statement_balance_cents', OLD.statement_balance_cents,
            'state', OLD.state,
            'finished_by', OLD.finished_by,
            'finished_at', OLD.finished_at,
            'changed_difference_cents', OLD.changed_difference_cents,
            'adjustment_entry_id', OLD.adjustment_entry_id,
            'statement_storage_key', OLD.statement_storage_key,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_reconciliation_event_insert
AFTER INSERT ON bank_reconciliation_event
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_reconciliation_event', NEW.event_id,
        'Insert',
        NULL,
        json_object(
            'event_id', NEW.event_id,
            'recon_id', NEW.recon_id,
            'event', NEW.event,
            'difference_cents', NEW.difference_cents,
            'reason', NEW.reason,
            'user_id', NEW.user_id,
            'acted_at', NEW.acted_at,
            'period_status_history_id', NEW.period_status_history_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_line_clearing_insert
AFTER INSERT ON bank_line_clearing
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_line_clearing', NEW.journal_line_id,
        'Insert',
        NULL,
        json_object(
            'journal_line_id', NEW.journal_line_id,
            'state', NEW.state,
            'cleared_date', NEW.cleared_date,
            'cleared_via', NEW.cleared_via,
            'recon_id', NEW.recon_id,
            'changed_by', NEW.changed_by,
            'changed_at', NEW.changed_at,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_line_clearing_update
AFTER UPDATE ON bank_line_clearing
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_line_clearing', NEW.journal_line_id,
        'Update',
        json_object(
            'journal_line_id', OLD.journal_line_id,
            'state', OLD.state,
            'cleared_date', OLD.cleared_date,
            'cleared_via', OLD.cleared_via,
            'recon_id', OLD.recon_id,
            'changed_by', OLD.changed_by,
            'changed_at', OLD.changed_at,
            'row_version', OLD.row_version),
        json_object(
            'journal_line_id', NEW.journal_line_id,
            'state', NEW.state,
            'cleared_date', NEW.cleared_date,
            'cleared_via', NEW.cleared_via,
            'recon_id', NEW.recon_id,
            'changed_by', NEW.changed_by,
            'changed_at', NEW.changed_at,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_line_clearing_delete
AFTER DELETE ON bank_line_clearing
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_line_clearing', OLD.journal_line_id,
        'Delete',
        json_object(
            'journal_line_id', OLD.journal_line_id,
            'state', OLD.state,
            'cleared_date', OLD.cleared_date,
            'cleared_via', OLD.cleared_via,
            'recon_id', OLD.recon_id,
            'changed_by', OLD.changed_by,
            'changed_at', OLD.changed_at,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_rule_insert
AFTER INSERT ON bank_rule
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_rule', NEW.rule_id,
        'Insert',
        NULL,
        json_object(
            'rule_id', NEW.rule_id,
            'name', NEW.name,
            'bank_account_id', NEW.bank_account_id,
            'description_contains', NEW.description_contains,
            'amount_min_cents', NEW.amount_min_cents,
            'amount_max_cents', NEW.amount_max_cents,
            'direction', NEW.direction,
            'payee_text', NEW.payee_text,
            'account_id', NEW.account_id,
            'project_id', NEW.project_id,
            'cost_code_id', NEW.cost_code_id,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_rule_update
AFTER UPDATE ON bank_rule
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_rule', NEW.rule_id,
        'Update',
        json_object(
            'rule_id', OLD.rule_id,
            'name', OLD.name,
            'bank_account_id', OLD.bank_account_id,
            'description_contains', OLD.description_contains,
            'amount_min_cents', OLD.amount_min_cents,
            'amount_max_cents', OLD.amount_max_cents,
            'direction', OLD.direction,
            'payee_text', OLD.payee_text,
            'account_id', OLD.account_id,
            'project_id', OLD.project_id,
            'cost_code_id', OLD.cost_code_id,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order,
            'row_version', OLD.row_version),
        json_object(
            'rule_id', NEW.rule_id,
            'name', NEW.name,
            'bank_account_id', NEW.bank_account_id,
            'description_contains', NEW.description_contains,
            'amount_min_cents', NEW.amount_min_cents,
            'amount_max_cents', NEW.amount_max_cents,
            'direction', NEW.direction,
            'payee_text', NEW.payee_text,
            'account_id', NEW.account_id,
            'project_id', NEW.project_id,
            'cost_code_id', NEW.cost_code_id,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_rule_delete
AFTER DELETE ON bank_rule
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_rule', OLD.rule_id,
        'Delete',
        json_object(
            'rule_id', OLD.rule_id,
            'name', OLD.name,
            'bank_account_id', OLD.bank_account_id,
            'description_contains', OLD.description_contains,
            'amount_min_cents', OLD.amount_min_cents,
            'amount_max_cents', OLD.amount_max_cents,
            'direction', OLD.direction,
            'payee_text', OLD.payee_text,
            'account_id', OLD.account_id,
            'project_id', OLD.project_id,
            'cost_code_id', OLD.cost_code_id,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_deposit_insert
AFTER INSERT ON deposit
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'deposit', NEW.deposit_id,
        'Insert',
        NULL,
        json_object(
            'deposit_id', NEW.deposit_id,
            'deposit_number', NEW.deposit_number,
            'bank_account_id', NEW.bank_account_id,
            'deposit_date', NEW.deposit_date,
            'entry_id', NEW.entry_id,
            'total_cents', NEW.total_cents,
            'memo', NEW.memo,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'voided_by', NEW.voided_by,
            'voided_at', NEW.voided_at,
            'void_reason', NEW.void_reason,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_deposit_update
AFTER UPDATE ON deposit
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'deposit', NEW.deposit_id,
        'Update',
        json_object(
            'deposit_id', OLD.deposit_id,
            'deposit_number', OLD.deposit_number,
            'bank_account_id', OLD.bank_account_id,
            'deposit_date', OLD.deposit_date,
            'entry_id', OLD.entry_id,
            'total_cents', OLD.total_cents,
            'memo', OLD.memo,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'voided_by', OLD.voided_by,
            'voided_at', OLD.voided_at,
            'void_reason', OLD.void_reason,
            'row_version', OLD.row_version),
        json_object(
            'deposit_id', NEW.deposit_id,
            'deposit_number', NEW.deposit_number,
            'bank_account_id', NEW.bank_account_id,
            'deposit_date', NEW.deposit_date,
            'entry_id', NEW.entry_id,
            'total_cents', NEW.total_cents,
            'memo', NEW.memo,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'voided_by', NEW.voided_by,
            'voided_at', NEW.voided_at,
            'void_reason', NEW.void_reason,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_deposit_delete
AFTER DELETE ON deposit
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'deposit', OLD.deposit_id,
        'Delete',
        json_object(
            'deposit_id', OLD.deposit_id,
            'deposit_number', OLD.deposit_number,
            'bank_account_id', OLD.bank_account_id,
            'deposit_date', OLD.deposit_date,
            'entry_id', OLD.entry_id,
            'total_cents', OLD.total_cents,
            'memo', OLD.memo,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'voided_by', OLD.voided_by,
            'voided_at', OLD.voided_at,
            'void_reason', OLD.void_reason,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_deposit_line_insert
AFTER INSERT ON deposit_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'deposit_line', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'deposit_id', NEW.deposit_id,
            'payment_id', NEW.payment_id,
            'amount_cents', NEW.amount_cents),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_deposit_line_update
AFTER UPDATE ON deposit_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'deposit_line', NEW.rowid,
        'Update',
        json_object(
            'deposit_id', OLD.deposit_id,
            'payment_id', OLD.payment_id,
            'amount_cents', OLD.amount_cents),
        json_object(
            'deposit_id', NEW.deposit_id,
            'payment_id', NEW.payment_id,
            'amount_cents', NEW.amount_cents),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_deposit_line_delete
AFTER DELETE ON deposit_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'deposit_line', OLD.rowid,
        'Delete',
        json_object(
            'deposit_id', OLD.deposit_id,
            'payment_id', OLD.payment_id,
            'amount_cents', OLD.amount_cents),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- Area 12 (owner 2026-12-01 13:50): setting an import to Voided (Undo import) is logged like every other change.
CREATE TRIGGER audit_import_batch_insert
AFTER INSERT ON import_batch
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'import_batch', NEW.batch_id,
        'Insert',
        NULL,
        json_object(
            'batch_id', NEW.batch_id,
            'source_id', NEW.source_id,
            'batch_type', NEW.batch_type,
            'batch_nature', NEW.batch_nature,
            'reverses_batch_id', NEW.reverses_batch_id,
            'file_name', NEW.file_name,
            'period_start', NEW.period_start,
            'period_end', NEW.period_end,
            'imported_at', NEW.imported_at,
            'total_cents', NEW.total_cents,
            'status', NEW.status,
            'entry_id', NEW.entry_id,
            'bank_account_id', NEW.bank_account_id,
            'file_sha256', NEW.file_sha256,
            'storage_key', NEW.storage_key,
            'line_count', NEW.line_count,
            'file_format', NEW.file_format,
            'file_origin', NEW.file_origin,
            'statement_beginning_balance_cents', NEW.statement_beginning_balance_cents,
            'statement_lines_total_cents', NEW.statement_lines_total_cents,
            'statement_ending_balance_cents', NEW.statement_ending_balance_cents,
            'origin', NEW.origin),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_import_batch_update
AFTER UPDATE ON import_batch
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'import_batch', NEW.batch_id,
        'Update',
        json_object(
            'batch_id', OLD.batch_id,
            'source_id', OLD.source_id,
            'batch_type', OLD.batch_type,
            'batch_nature', OLD.batch_nature,
            'reverses_batch_id', OLD.reverses_batch_id,
            'file_name', OLD.file_name,
            'period_start', OLD.period_start,
            'period_end', OLD.period_end,
            'imported_at', OLD.imported_at,
            'total_cents', OLD.total_cents,
            'status', OLD.status,
            'entry_id', OLD.entry_id,
            'bank_account_id', OLD.bank_account_id,
            'file_sha256', OLD.file_sha256,
            'storage_key', OLD.storage_key,
            'line_count', OLD.line_count,
            'file_format', OLD.file_format,
            'file_origin', OLD.file_origin,
            'statement_beginning_balance_cents', OLD.statement_beginning_balance_cents,
            'statement_lines_total_cents', OLD.statement_lines_total_cents,
            'statement_ending_balance_cents', OLD.statement_ending_balance_cents,
            'origin', OLD.origin),
        json_object(
            'batch_id', NEW.batch_id,
            'source_id', NEW.source_id,
            'batch_type', NEW.batch_type,
            'batch_nature', NEW.batch_nature,
            'reverses_batch_id', NEW.reverses_batch_id,
            'file_name', NEW.file_name,
            'period_start', NEW.period_start,
            'period_end', NEW.period_end,
            'imported_at', NEW.imported_at,
            'total_cents', NEW.total_cents,
            'status', NEW.status,
            'entry_id', NEW.entry_id,
            'bank_account_id', NEW.bank_account_id,
            'file_sha256', NEW.file_sha256,
            'storage_key', NEW.storage_key,
            'line_count', NEW.line_count,
            'file_format', NEW.file_format,
            'file_origin', NEW.file_origin,
            'statement_beginning_balance_cents', NEW.statement_beginning_balance_cents,
            'statement_lines_total_cents', NEW.statement_lines_total_cents,
            'statement_ending_balance_cents', NEW.statement_ending_balance_cents,
            'origin', NEW.origin),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_import_batch_delete
AFTER DELETE ON import_batch
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'import_batch', OLD.batch_id,
        'Delete',
        json_object(
            'batch_id', OLD.batch_id,
            'source_id', OLD.source_id,
            'batch_type', OLD.batch_type,
            'batch_nature', OLD.batch_nature,
            'reverses_batch_id', OLD.reverses_batch_id,
            'file_name', OLD.file_name,
            'period_start', OLD.period_start,
            'period_end', OLD.period_end,
            'imported_at', OLD.imported_at,
            'total_cents', OLD.total_cents,
            'status', OLD.status,
            'entry_id', OLD.entry_id,
            'bank_account_id', OLD.bank_account_id,
            'file_sha256', OLD.file_sha256,
            'storage_key', OLD.storage_key,
            'line_count', OLD.line_count,
            'file_format', OLD.file_format,
            'file_origin', OLD.file_origin,
            'statement_beginning_balance_cents', OLD.statement_beginning_balance_cents,
            'statement_lines_total_cents', OLD.statement_lines_total_cents,
            'statement_ending_balance_cents', OLD.statement_ending_balance_cents,
            'origin', OLD.origin),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_transfer_insert
AFTER INSERT ON bank_transfer
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_transfer', NEW.transfer_id,
        'Insert',
        NULL,
        json_object(
            'transfer_id', NEW.transfer_id,
            'from_bank_account_id', NEW.from_bank_account_id,
            'to_bank_account_id', NEW.to_bank_account_id,
            'transfer_date', NEW.transfer_date,
            'amount_cents', NEW.amount_cents,
            'entry_id', NEW.entry_id,
            'memo', NEW.memo,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'voided_by', NEW.voided_by,
            'voided_at', NEW.voided_at,
            'void_reason', NEW.void_reason,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_transfer_update
AFTER UPDATE ON bank_transfer
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_transfer', NEW.transfer_id,
        'Update',
        json_object(
            'transfer_id', OLD.transfer_id,
            'from_bank_account_id', OLD.from_bank_account_id,
            'to_bank_account_id', OLD.to_bank_account_id,
            'transfer_date', OLD.transfer_date,
            'amount_cents', OLD.amount_cents,
            'entry_id', OLD.entry_id,
            'memo', OLD.memo,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'voided_by', OLD.voided_by,
            'voided_at', OLD.voided_at,
            'void_reason', OLD.void_reason,
            'row_version', OLD.row_version),
        json_object(
            'transfer_id', NEW.transfer_id,
            'from_bank_account_id', NEW.from_bank_account_id,
            'to_bank_account_id', NEW.to_bank_account_id,
            'transfer_date', NEW.transfer_date,
            'amount_cents', NEW.amount_cents,
            'entry_id', NEW.entry_id,
            'memo', NEW.memo,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'voided_by', NEW.voided_by,
            'voided_at', NEW.voided_at,
            'void_reason', NEW.void_reason,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_bank_transfer_delete
AFTER DELETE ON bank_transfer
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'bank_transfer', OLD.transfer_id,
        'Delete',
        json_object(
            'transfer_id', OLD.transfer_id,
            'from_bank_account_id', OLD.from_bank_account_id,
            'to_bank_account_id', OLD.to_bank_account_id,
            'transfer_date', OLD.transfer_date,
            'amount_cents', OLD.amount_cents,
            'entry_id', OLD.entry_id,
            'memo', OLD.memo,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'voided_by', OLD.voided_by,
            'voided_at', OLD.voided_at,
            'void_reason', OLD.void_reason,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_cost_code_insert
AFTER INSERT ON cost_code
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'cost_code', NEW.cost_code_id,
        'Insert',
        NULL,
        json_object(
            'cost_code_id', NEW.cost_code_id,
            'code', NEW.code,
            'name', NEW.name,
            'cost_type_label', NEW.cost_type_label,
            'account_id', NEW.account_id,
            'parent_id', NEW.parent_id,
            'level', NEW.level,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_cost_code_update
AFTER UPDATE ON cost_code
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'cost_code', NEW.cost_code_id,
        'Update',
        json_object(
            'cost_code_id', OLD.cost_code_id,
            'code', OLD.code,
            'name', OLD.name,
            'cost_type_label', OLD.cost_type_label,
            'account_id', OLD.account_id,
            'parent_id', OLD.parent_id,
            'level', OLD.level,
            'is_active', OLD.is_active),
        json_object(
            'cost_code_id', NEW.cost_code_id,
            'code', NEW.code,
            'name', NEW.name,
            'cost_type_label', NEW.cost_type_label,
            'account_id', NEW.account_id,
            'parent_id', NEW.parent_id,
            'level', NEW.level,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_cost_code_delete
AFTER DELETE ON cost_code
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'cost_code', OLD.cost_code_id,
        'Delete',
        json_object(
            'cost_code_id', OLD.cost_code_id,
            'code', OLD.code,
            'name', OLD.name,
            'cost_type_label', OLD.cost_type_label,
            'account_id', OLD.account_id,
            'parent_id', OLD.parent_id,
            'level', OLD.level,
            'is_active', OLD.is_active),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_service_type_insert
AFTER INSERT ON service_type
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'service_type', NEW.service_type_id,
        'Insert',
        NULL,
        json_object(
            'service_type_id', NEW.service_type_id,
            'code', NEW.code,
            'name', NEW.name,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_service_type_update
AFTER UPDATE ON service_type
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'service_type', NEW.service_type_id,
        'Update',
        json_object(
            'service_type_id', OLD.service_type_id,
            'code', OLD.code,
            'name', OLD.name,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order),
        json_object(
            'service_type_id', NEW.service_type_id,
            'code', NEW.code,
            'name', NEW.name,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_service_type_delete
AFTER DELETE ON service_type
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'service_type', OLD.service_type_id,
        'Delete',
        json_object(
            'service_type_id', OLD.service_type_id,
            'code', OLD.code,
            'name', OLD.name,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_service_stage_insert
AFTER INSERT ON service_stage
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'service_stage', NEW.stage_id,
        'Insert',
        NULL,
        json_object(
            'stage_id', NEW.stage_id,
            'service_type_id', NEW.service_type_id,
            'phase', NEW.phase,
            'name', NEW.name,
            'sort_order', NEW.sort_order,
            'allows_costs', NEW.allows_costs,
            'allows_billing', NEW.allows_billing,
            'is_closed_stage', NEW.is_closed_stage,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_service_stage_update
AFTER UPDATE ON service_stage
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'service_stage', NEW.stage_id,
        'Update',
        json_object(
            'stage_id', OLD.stage_id,
            'service_type_id', OLD.service_type_id,
            'phase', OLD.phase,
            'name', OLD.name,
            'sort_order', OLD.sort_order,
            'allows_costs', OLD.allows_costs,
            'allows_billing', OLD.allows_billing,
            'is_closed_stage', OLD.is_closed_stage,
            'is_active', OLD.is_active),
        json_object(
            'stage_id', NEW.stage_id,
            'service_type_id', NEW.service_type_id,
            'phase', NEW.phase,
            'name', NEW.name,
            'sort_order', NEW.sort_order,
            'allows_costs', NEW.allows_costs,
            'allows_billing', NEW.allows_billing,
            'is_closed_stage', NEW.is_closed_stage,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_service_stage_delete
AFTER DELETE ON service_stage
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'service_stage', OLD.stage_id,
        'Delete',
        json_object(
            'stage_id', OLD.stage_id,
            'service_type_id', OLD.service_type_id,
            'phase', OLD.phase,
            'name', OLD.name,
            'sort_order', OLD.sort_order,
            'allows_costs', OLD.allows_costs,
            'allows_billing', OLD.allows_billing,
            'is_closed_stage', OLD.is_closed_stage,
            'is_active', OLD.is_active),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_stage_trigger_insert
AFTER INSERT ON stage_trigger
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'stage_trigger', NEW.trigger_id,
        'Insert',
        NULL,
        json_object(
            'trigger_id', NEW.trigger_id,
            'stage_id', NEW.stage_id,
            'event', NEW.event,
            'action', NEW.action,
            'config_json', NEW.config_json,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_stage_trigger_update
AFTER UPDATE ON stage_trigger
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'stage_trigger', NEW.trigger_id,
        'Update',
        json_object(
            'trigger_id', OLD.trigger_id,
            'stage_id', OLD.stage_id,
            'event', OLD.event,
            'action', OLD.action,
            'config_json', OLD.config_json,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order),
        json_object(
            'trigger_id', NEW.trigger_id,
            'stage_id', NEW.stage_id,
            'event', NEW.event,
            'action', NEW.action,
            'config_json', NEW.config_json,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_stage_trigger_delete
AFTER DELETE ON stage_trigger
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'stage_trigger', OLD.trigger_id,
        'Delete',
        json_object(
            'trigger_id', OLD.trigger_id,
            'stage_id', OLD.stage_id,
            'event', OLD.event,
            'action', OLD.action,
            'config_json', OLD.config_json,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_stage_trigger_run_insert
AFTER INSERT ON stage_trigger_run
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'stage_trigger_run', NEW.run_id,
        'Insert',
        NULL,
        json_object(
            'run_id', NEW.run_id,
            'trigger_id', NEW.trigger_id,
            'record_type', NEW.record_type,
            'record_id', NEW.record_id,
            'event_key', NEW.event_key,
            'ran_at', NEW.ran_at,
            'result', NEW.result,
            'message', NEW.message),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_pay_run_insert
AFTER INSERT ON pay_run
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'pay_run', NEW.pay_run_id,
        'Insert',
        NULL,
        json_object(
            'pay_run_id', NEW.pay_run_id,
            'run_number', NEW.run_number,
            'bank_account_id', NEW.bank_account_id,
            'status', NEW.status,
            'scheduled_date', NEW.scheduled_date,
            'memo', NEW.memo,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'approved_by', NEW.approved_by,
            'approved_at', NEW.approved_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_pay_run_update
AFTER UPDATE ON pay_run
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'pay_run', NEW.pay_run_id,
        'Update',
        json_object(
            'pay_run_id', OLD.pay_run_id,
            'run_number', OLD.run_number,
            'bank_account_id', OLD.bank_account_id,
            'status', OLD.status,
            'scheduled_date', OLD.scheduled_date,
            'memo', OLD.memo,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'approved_by', OLD.approved_by,
            'approved_at', OLD.approved_at),
        json_object(
            'pay_run_id', NEW.pay_run_id,
            'run_number', NEW.run_number,
            'bank_account_id', NEW.bank_account_id,
            'status', NEW.status,
            'scheduled_date', NEW.scheduled_date,
            'memo', NEW.memo,
            'created_by', NEW.created_by,
            'created_at', NEW.created_at,
            'approved_by', NEW.approved_by,
            'approved_at', NEW.approved_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_pay_run_delete
AFTER DELETE ON pay_run
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'pay_run', OLD.pay_run_id,
        'Delete',
        json_object(
            'pay_run_id', OLD.pay_run_id,
            'run_number', OLD.run_number,
            'bank_account_id', OLD.bank_account_id,
            'status', OLD.status,
            'scheduled_date', OLD.scheduled_date,
            'memo', OLD.memo,
            'created_by', OLD.created_by,
            'created_at', OLD.created_at,
            'approved_by', OLD.approved_by,
            'approved_at', OLD.approved_at),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_pay_run_line_insert
AFTER INSERT ON pay_run_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'pay_run_line', NEW.line_id,
        'Insert',
        NULL,
        json_object(
            'line_id', NEW.line_id,
            'pay_run_id', NEW.pay_run_id,
            'invoice_id', NEW.invoice_id,
            'amount_cents', NEW.amount_cents,
            'status', NEW.status,
            'date_paid', NEW.date_paid,
            'payment_ref', NEW.payment_ref,
            'payment_id', NEW.payment_id,
            'completed_by', NEW.completed_by,
            'completed_at', NEW.completed_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_pay_run_line_update
AFTER UPDATE ON pay_run_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'pay_run_line', NEW.line_id,
        'Update',
        json_object(
            'line_id', OLD.line_id,
            'pay_run_id', OLD.pay_run_id,
            'invoice_id', OLD.invoice_id,
            'amount_cents', OLD.amount_cents,
            'status', OLD.status,
            'date_paid', OLD.date_paid,
            'payment_ref', OLD.payment_ref,
            'payment_id', OLD.payment_id,
            'completed_by', OLD.completed_by,
            'completed_at', OLD.completed_at),
        json_object(
            'line_id', NEW.line_id,
            'pay_run_id', NEW.pay_run_id,
            'invoice_id', NEW.invoice_id,
            'amount_cents', NEW.amount_cents,
            'status', NEW.status,
            'date_paid', NEW.date_paid,
            'payment_ref', NEW.payment_ref,
            'payment_id', NEW.payment_id,
            'completed_by', NEW.completed_by,
            'completed_at', NEW.completed_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_pay_run_line_delete
AFTER DELETE ON pay_run_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'pay_run_line', OLD.line_id,
        'Delete',
        json_object(
            'line_id', OLD.line_id,
            'pay_run_id', OLD.pay_run_id,
            'invoice_id', OLD.invoice_id,
            'amount_cents', OLD.amount_cents,
            'status', OLD.status,
            'date_paid', OLD.date_paid,
            'payment_ref', OLD.payment_ref,
            'payment_id', OLD.payment_id,
            'completed_by', OLD.completed_by,
            'completed_at', OLD.completed_at),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_term_insert
AFTER INSERT ON payment_term
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment_term', NEW.term_id,
        'Insert',
        NULL,
        json_object(
            'term_id', NEW.term_id,
            'name', NEW.name,
            'days_due', NEW.days_due,
            'discount_percent', NEW.discount_percent,
            'discount_days', NEW.discount_days,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_term_update
AFTER UPDATE ON payment_term
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment_term', NEW.term_id,
        'Update',
        json_object(
            'term_id', OLD.term_id,
            'name', OLD.name,
            'days_due', OLD.days_due,
            'discount_percent', OLD.discount_percent,
            'discount_days', OLD.discount_days,
            'is_active', OLD.is_active),
        json_object(
            'term_id', NEW.term_id,
            'name', NEW.name,
            'days_due', NEW.days_due,
            'discount_percent', NEW.discount_percent,
            'discount_days', NEW.discount_days,
            'is_active', NEW.is_active),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_payment_term_delete
AFTER DELETE ON payment_term
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'payment_term', OLD.term_id,
        'Delete',
        json_object(
            'term_id', OLD.term_id,
            'name', OLD.name,
            'days_due', OLD.days_due,
            'discount_percent', OLD.discount_percent,
            'discount_days', OLD.discount_days,
            'is_active', OLD.is_active),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_custom_field_def_insert
AFTER INSERT ON custom_field_def
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'custom_field_def', NEW.field_id,
        'Insert',
        NULL,
        json_object(
            'field_id', NEW.field_id,
            'record_type', NEW.record_type,
            'field_key', NEW.field_key,
            'label', NEW.label,
            'data_type', NEW.data_type,
            'choices_json', NEW.choices_json,
            'is_required', NEW.is_required,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_custom_field_def_update
AFTER UPDATE ON custom_field_def
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'custom_field_def', NEW.field_id,
        'Update',
        json_object(
            'field_id', OLD.field_id,
            'record_type', OLD.record_type,
            'field_key', OLD.field_key,
            'label', OLD.label,
            'data_type', OLD.data_type,
            'choices_json', OLD.choices_json,
            'is_required', OLD.is_required,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order),
        json_object(
            'field_id', NEW.field_id,
            'record_type', NEW.record_type,
            'field_key', NEW.field_key,
            'label', NEW.label,
            'data_type', NEW.data_type,
            'choices_json', NEW.choices_json,
            'is_required', NEW.is_required,
            'is_active', NEW.is_active,
            'sort_order', NEW.sort_order),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_custom_field_def_delete
AFTER DELETE ON custom_field_def
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'custom_field_def', OLD.field_id,
        'Delete',
        json_object(
            'field_id', OLD.field_id,
            'record_type', OLD.record_type,
            'field_key', OLD.field_key,
            'label', OLD.label,
            'data_type', OLD.data_type,
            'choices_json', OLD.choices_json,
            'is_required', OLD.is_required,
            'is_active', OLD.is_active,
            'sort_order', OLD.sort_order),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_custom_field_value_insert
AFTER INSERT ON custom_field_value
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'custom_field_value', NEW.value_id,
        'Insert',
        NULL,
        json_object(
            'value_id', NEW.value_id,
            'field_id', NEW.field_id,
            'record_id', NEW.record_id,
            'value_text', NEW.value_text,
            'value_number', NEW.value_number,
            'value_cents', NEW.value_cents,
            'value_date', NEW.value_date,
            'value_bool', NEW.value_bool),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_custom_field_value_update
AFTER UPDATE ON custom_field_value
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'custom_field_value', NEW.value_id,
        'Update',
        json_object(
            'value_id', OLD.value_id,
            'field_id', OLD.field_id,
            'record_id', OLD.record_id,
            'value_text', OLD.value_text,
            'value_number', OLD.value_number,
            'value_cents', OLD.value_cents,
            'value_date', OLD.value_date,
            'value_bool', OLD.value_bool),
        json_object(
            'value_id', NEW.value_id,
            'field_id', NEW.field_id,
            'record_id', NEW.record_id,
            'value_text', NEW.value_text,
            'value_number', NEW.value_number,
            'value_cents', NEW.value_cents,
            'value_date', NEW.value_date,
            'value_bool', NEW.value_bool),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_custom_field_value_delete
AFTER DELETE ON custom_field_value
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'custom_field_value', OLD.value_id,
        'Delete',
        json_object(
            'value_id', OLD.value_id,
            'field_id', OLD.field_id,
            'record_id', OLD.record_id,
            'value_text', OLD.value_text,
            'value_number', OLD.value_number,
            'value_cents', OLD.value_cents,
            'value_date', OLD.value_date,
            'value_bool', OLD.value_bool),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_user_list_pref_insert
AFTER INSERT ON user_list_pref
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'user_list_pref', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'user_id', NEW.user_id,
            'list_key', NEW.list_key,
            'columns_json', NEW.columns_json,
            'sort_json', NEW.sort_json,
            'page_size', NEW.page_size),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_user_list_pref_update
AFTER UPDATE ON user_list_pref
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'user_list_pref', NEW.rowid,
        'Update',
        json_object(
            'user_id', OLD.user_id,
            'list_key', OLD.list_key,
            'columns_json', OLD.columns_json,
            'sort_json', OLD.sort_json,
            'page_size', OLD.page_size),
        json_object(
            'user_id', NEW.user_id,
            'list_key', NEW.list_key,
            'columns_json', NEW.columns_json,
            'sort_json', NEW.sort_json,
            'page_size', NEW.page_size),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_user_list_pref_delete
AFTER DELETE ON user_list_pref
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'user_list_pref', OLD.rowid,
        'Delete',
        json_object(
            'user_id', OLD.user_id,
            'list_key', OLD.list_key,
            'columns_json', OLD.columns_json,
            'sort_json', OLD.sort_json,
            'page_size', OLD.page_size),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_saved_view_insert
AFTER INSERT ON saved_view
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'saved_view', NEW.view_id,
        'Insert',
        NULL,
        json_object(
            'view_id', NEW.view_id,
            'user_id', NEW.user_id,
            'list_key', NEW.list_key,
            'name', NEW.name,
            'filters_json', NEW.filters_json,
            'is_default', NEW.is_default),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_saved_view_update
AFTER UPDATE ON saved_view
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'saved_view', NEW.view_id,
        'Update',
        json_object(
            'view_id', OLD.view_id,
            'user_id', OLD.user_id,
            'list_key', OLD.list_key,
            'name', OLD.name,
            'filters_json', OLD.filters_json,
            'is_default', OLD.is_default),
        json_object(
            'view_id', NEW.view_id,
            'user_id', NEW.user_id,
            'list_key', NEW.list_key,
            'name', NEW.name,
            'filters_json', NEW.filters_json,
            'is_default', NEW.is_default),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_saved_view_delete
AFTER DELETE ON saved_view
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'saved_view', OLD.view_id,
        'Delete',
        json_object(
            'view_id', OLD.view_id,
            'user_id', OLD.user_id,
            'list_key', OLD.list_key,
            'name', OLD.name,
            'filters_json', OLD.filters_json,
            'is_default', OLD.is_default),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_alert_dismissal_insert
AFTER INSERT ON alert_dismissal
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'alert_dismissal', NEW.rowid,
        'Insert',
        NULL,
        json_object(
            'user_id', NEW.user_id,
            'alert_key', NEW.alert_key,
            'dismissed_at', NEW.dismissed_at,
            'until_at', NEW.until_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_alert_dismissal_update
AFTER UPDATE ON alert_dismissal
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'alert_dismissal', NEW.rowid,
        'Update',
        json_object(
            'user_id', OLD.user_id,
            'alert_key', OLD.alert_key,
            'dismissed_at', OLD.dismissed_at,
            'until_at', OLD.until_at),
        json_object(
            'user_id', NEW.user_id,
            'alert_key', NEW.alert_key,
            'dismissed_at', NEW.dismissed_at,
            'until_at', NEW.until_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_alert_dismissal_delete
AFTER DELETE ON alert_dismissal
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'alert_dismissal', OLD.rowid,
        'Delete',
        json_object(
            'user_id', OLD.user_id,
            'alert_key', OLD.alert_key,
            'dismissed_at', OLD.dismissed_at,
            'until_at', OLD.until_at),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_project_insert
AFTER INSERT ON project
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'project', NEW.project_id,
        'Insert',
        NULL,
        json_object(
            'project_id', NEW.project_id,
            'project_number', NEW.project_number,
            'name', NEW.name,
            'contact_id', NEW.contact_id,
            'source_estimate_id', NEW.source_estimate_id,
            'assigned_pm_id', NEW.assigned_pm_id,
            'original_budget_cents', NEW.original_budget_cents,
            'revised_budget_cents', NEW.revised_budget_cents,
            'status', NEW.status,
            'created_at', NEW.created_at,
            'service_type_id', NEW.service_type_id,
            'service_stage_id', NEW.service_stage_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_project_update
AFTER UPDATE ON project
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'project', NEW.project_id,
        'Update',
        json_object(
            'project_id', OLD.project_id,
            'project_number', OLD.project_number,
            'name', OLD.name,
            'contact_id', OLD.contact_id,
            'source_estimate_id', OLD.source_estimate_id,
            'assigned_pm_id', OLD.assigned_pm_id,
            'original_budget_cents', OLD.original_budget_cents,
            'revised_budget_cents', OLD.revised_budget_cents,
            'status', OLD.status,
            'created_at', OLD.created_at,
            'service_type_id', OLD.service_type_id,
            'service_stage_id', OLD.service_stage_id),
        json_object(
            'project_id', NEW.project_id,
            'project_number', NEW.project_number,
            'name', NEW.name,
            'contact_id', NEW.contact_id,
            'source_estimate_id', NEW.source_estimate_id,
            'assigned_pm_id', NEW.assigned_pm_id,
            'original_budget_cents', NEW.original_budget_cents,
            'revised_budget_cents', NEW.revised_budget_cents,
            'status', NEW.status,
            'created_at', NEW.created_at,
            'service_type_id', NEW.service_type_id,
            'service_stage_id', NEW.service_stage_id),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_project_delete
AFTER DELETE ON project
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'project', OLD.project_id,
        'Delete',
        json_object(
            'project_id', OLD.project_id,
            'project_number', OLD.project_number,
            'name', OLD.name,
            'contact_id', OLD.contact_id,
            'source_estimate_id', OLD.source_estimate_id,
            'assigned_pm_id', OLD.assigned_pm_id,
            'original_budget_cents', OLD.original_budget_cents,
            'revised_budget_cents', OLD.revised_budget_cents,
            'status', OLD.status,
            'created_at', OLD.created_at,
            'service_type_id', OLD.service_type_id,
            'service_stage_id', OLD.service_stage_id),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- Every foreign key column is indexed (tests/test_schema_replan.py).
-- Full indexes for the three columns that had only a partial one.
CREATE INDEX idx_bank_statement_line_bank_account_id ON bank_statement_line (bank_account_id);
CREATE INDEX idx_journal_entry_reverses_entry_id ON journal_entry (reverses_entry_id);
CREATE INDEX idx_journal_line_account_id ON journal_line (account_id);
CREATE INDEX idx_account_parent_id ON account (parent_id);
CREATE INDEX idx_account_type_id ON account (type_id);
CREATE INDEX idx_approval_request_project_id ON approval_request (project_id);
CREATE INDEX idx_approval_request_policy_id ON approval_request (policy_id);
CREATE INDEX idx_approval_step_role_code ON approval_step (role_code);
CREATE INDEX idx_bank_reconciliation_adjustment_entry_id ON bank_reconciliation (adjustment_entry_id);
CREATE INDEX idx_bank_reconciliation_event_recon_id ON bank_reconciliation_event (recon_id);
CREATE INDEX idx_bank_reconciliation_event_history_id ON bank_reconciliation_event (period_status_history_id);
CREATE INDEX idx_bank_statement_line_recon_id ON bank_statement_line (recon_id);
CREATE INDEX idx_bank_statement_line_import_batch_id ON bank_statement_line (import_batch_id);
CREATE INDEX idx_bank_statement_match_journal_line_id ON bank_statement_match (journal_line_id);
CREATE INDEX idx_bank_statement_match_statement_line_id ON bank_statement_match (statement_line_id);
CREATE INDEX idx_change_order_contract_id ON change_order (contract_id);
CREATE INDEX idx_change_order_project_id ON change_order (project_id);
CREATE INDEX idx_change_order_line_sov_line_id ON change_order_line (sov_line_id);
CREATE INDEX idx_change_order_line_cost_code_id ON change_order_line (cost_code_id);
CREATE INDEX idx_change_order_line_co_id ON change_order_line (co_id);
CREATE INDEX idx_close_task_period_id ON close_task (period_id);
CREATE INDEX idx_close_task_dependency_depends_on_task_id ON close_task_dependency (depends_on_task_id);
CREATE INDEX idx_company_entity_parent_entity_id ON company_entity (parent_entity_id);
CREATE INDEX idx_company_settings_rounding_variance_acct_id ON company_settings (rounding_variance_acct_id);
CREATE INDEX idx_company_settings_interest_expense_acct_id ON company_settings (interest_expense_acct_id);
CREATE INDEX idx_company_settings_gain_loss_disposal_acct_id ON company_settings (gain_loss_disposal_acct_id);
CREATE INDEX idx_company_settings_interest_income_acct_id ON company_settings (interest_income_acct_id);
CREATE INDEX idx_company_settings_bank_charges_acct_id ON company_settings (bank_charges_acct_id);
CREATE INDEX idx_company_settings_inventory_adjustments_acct_id ON company_settings (inventory_adjustments_acct_id);
CREATE INDEX idx_company_settings_equipment_recovery_acct_id ON company_settings (equipment_recovery_acct_id);
CREATE INDEX idx_company_settings_customer_deposits_acct_id ON company_settings (customer_deposits_acct_id);
CREATE INDEX idx_company_settings_unearned_revenue_acct_id ON company_settings (unearned_revenue_acct_id);
CREATE INDEX idx_company_settings_use_tax_payable_acct_id ON company_settings (use_tax_payable_acct_id);
CREATE INDEX idx_company_settings_credit_card_clearing_acct_id ON company_settings (credit_card_clearing_acct_id);
CREATE INDEX idx_company_settings_grni_acct_id ON company_settings (grni_acct_id);
CREATE INDEX idx_company_settings_prepaid_expenses_acct_id ON company_settings (prepaid_expenses_acct_id);
CREATE INDEX idx_company_settings_employee_advances_acct_id ON company_settings (employee_advances_acct_id);
CREATE INDEX idx_company_settings_retainage_payable_acct_id ON company_settings (retainage_payable_acct_id);
CREATE INDEX idx_company_settings_retainage_receivable_acct_id ON company_settings (retainage_receivable_acct_id);
CREATE INDEX idx_company_settings_undeposited_funds_acct_id ON company_settings (undeposited_funds_acct_id);
CREATE INDEX idx_company_settings_opening_balance_equity_acct_id ON company_settings (opening_balance_equity_acct_id);
CREATE INDEX idx_company_settings_retained_earnings_acct_id ON company_settings (retained_earnings_acct_id);
CREATE INDEX idx_company_settings_default_bank_acct_id ON company_settings (default_bank_acct_id);
CREATE INDEX idx_company_settings_sales_tax_payable_acct_id ON company_settings (sales_tax_payable_acct_id);
CREATE INDEX idx_company_settings_ap_acct_id ON company_settings (ap_acct_id);
CREATE INDEX idx_company_settings_ar_acct_id ON company_settings (ar_acct_id);
CREATE INDEX idx_contact_payment_term_id ON contact (payment_term_id);
CREATE INDEX idx_contact_site_contact_id ON contact_site (contact_id);
CREATE INDEX idx_contract_contact_id ON contract (contact_id);
CREATE INDEX idx_contract_project_id ON contract (project_id);
CREATE INDEX idx_contract_line_cost_code_id ON contract_line (cost_code_id);
CREATE INDEX idx_contract_line_contract_id ON contract_line (contract_id);
CREATE INDEX idx_cost_code_parent_id ON cost_code (parent_id);
CREATE INDEX idx_deferral_supersedes_id ON deferral (supersedes_id);
CREATE INDEX idx_deferral_recognition_account_id ON deferral (recognition_account_id);
CREATE INDEX idx_deferral_deferral_account_id ON deferral (deferral_account_id);
CREATE INDEX idx_deferral_payment_id ON deferral (payment_id);
CREATE INDEX idx_deferral_invoice_line_id ON deferral (invoice_line_id);
CREATE INDEX idx_deferral_invoice_id ON deferral (invoice_id);
CREATE INDEX idx_deferral_contact_id ON deferral (contact_id);
CREATE INDEX idx_deferral_schedule_line_period_id ON deferral_schedule_line (period_id);
CREATE INDEX idx_dimension_value_parent_value_id ON dimension_value (parent_value_id);
CREATE INDEX idx_dimension_value_dimension_type_id ON dimension_value (dimension_type_id);
CREATE INDEX idx_estimate_contact_id ON estimate (contact_id);
CREATE INDEX idx_estimate_line_cost_code_id ON estimate_line (cost_code_id);
CREATE INDEX idx_estimate_line_estimate_id ON estimate_line (estimate_id);
CREATE INDEX idx_import_batch_entry_id ON import_batch (entry_id);
CREATE INDEX idx_import_batch_reverses_batch_id ON import_batch (reverses_batch_id);
CREATE INDEX idx_import_batch_source_id ON import_batch (source_id);
CREATE INDEX idx_import_mapping_contact_id ON import_mapping (contact_id);
CREATE INDEX idx_import_mapping_account_id ON import_mapping (account_id);
CREATE INDEX idx_import_mapping_source_id ON import_mapping (source_id);
CREATE INDEX idx_invoice_payment_term_id ON invoice (payment_term_id);
CREATE INDEX idx_invoice_supersedes_id ON invoice (supersedes_id);
CREATE INDEX idx_invoice_batch_id ON invoice (batch_id);
CREATE INDEX idx_invoice_subscription_id ON invoice (subscription_id);
CREATE INDEX idx_invoice_project_id ON invoice (project_id);
CREATE INDEX idx_invoice_contact_id ON invoice (contact_id);
CREATE INDEX idx_invoice_line_cost_code_id ON invoice_line (cost_code_id);
CREATE INDEX idx_invoice_line_tax_rate_id ON invoice_line (tax_rate_id);
CREATE INDEX idx_invoice_line_account_id ON invoice_line (account_id);
CREATE INDEX idx_invoice_line_invoice_id ON invoice_line (invoice_id);
CREATE INDEX idx_invoice_line_dimension_dimension_value_id ON invoice_line_dimension (dimension_value_id);
CREATE INDEX idx_invoice_line_dimension_dimension_type_id ON invoice_line_dimension (dimension_type_id);
CREATE INDEX idx_journal_entry_chain_key_id ON journal_entry (chain_key_id);
CREATE INDEX idx_journal_entry_period_id ON journal_entry (period_id);
CREATE INDEX idx_journal_line_entity_id ON journal_line (entity_id);
CREATE INDEX idx_journal_line_batch_id ON journal_line (batch_id);
CREATE INDEX idx_journal_line_deferral_id ON journal_line (deferral_id);
CREATE INDEX idx_journal_line_cost_code_id ON journal_line (cost_code_id);
CREATE INDEX idx_journal_line_project_id ON journal_line (project_id);
CREATE INDEX idx_journal_line_contact_id ON journal_line (contact_id);
CREATE INDEX idx_journal_line_entry_id ON journal_line (entry_id);
CREATE INDEX idx_journal_line_dimension_dimension_value_id ON journal_line_dimension (dimension_value_id);
CREATE INDEX idx_journal_line_dimension_dimension_type_id ON journal_line_dimension (dimension_type_id);
CREATE INDEX idx_ledger_checkpoint_key_id ON ledger_checkpoint (key_id);
CREATE INDEX idx_pay_run_bank_account_id ON pay_run (bank_account_id);
CREATE INDEX idx_pay_run_line_payment_id ON pay_run_line (payment_id);
CREATE INDEX idx_pay_run_line_invoice_id ON pay_run_line (invoice_id);
CREATE INDEX idx_payment_bank_account_id ON payment (bank_account_id);
CREATE INDEX idx_payment_contact_id ON payment (contact_id);
CREATE INDEX idx_payment_allocation_credit_memo_id ON payment_allocation (credit_memo_id);
CREATE INDEX idx_payment_allocation_invoice_id ON payment_allocation (invoice_id);
CREATE INDEX idx_payment_allocation_payment_id ON payment_allocation (payment_id);
CREATE INDEX idx_period_status_history_year_id ON period_status_history (year_id);
CREATE INDEX idx_period_status_history_period_id ON period_status_history (period_id);
CREATE INDEX idx_poc_snapshot_period_id ON poc_snapshot (period_id);
CREATE INDEX idx_progress_billing_application_invoice_id ON progress_billing_application (invoice_id);
CREATE INDEX idx_progress_billing_application_contract_id ON progress_billing_application (contract_id);
CREATE INDEX idx_project_service_stage_id ON project (service_stage_id);
CREATE INDEX idx_project_service_type_id ON project (service_type_id);
CREATE INDEX idx_project_source_estimate_id ON project (source_estimate_id);
CREATE INDEX idx_project_contact_id ON project (contact_id);
CREATE INDEX idx_project_budget_co_line_id ON project_budget (co_line_id);
CREATE INDEX idx_project_budget_estimate_line_id ON project_budget (estimate_line_id);
CREATE INDEX idx_project_budget_cost_code_id ON project_budget (cost_code_id);
CREATE INDEX idx_project_budget_project_id ON project_budget (project_id);
CREATE INDEX idx_role_permission_permission_code ON role_permission (permission_code);
CREATE INDEX idx_saas_usage_telemetry_subscription_id ON saas_usage_telemetry (subscription_id);
CREATE INDEX idx_stage_trigger_stage_id ON stage_trigger (stage_id);
CREATE INDEX idx_staged_line_account_id ON staged_line (account_id);
CREATE INDEX idx_staged_line_stage_id ON staged_line (stage_id);
CREATE INDEX idx_staged_transaction_entry_id ON staged_transaction (entry_id);
CREATE INDEX idx_staged_transaction_payment_id ON staged_transaction (payment_id);
CREATE INDEX idx_staged_transaction_invoice_id ON staged_transaction (invoice_id);
CREATE INDEX idx_staged_transaction_matched_invoice_id ON staged_transaction (matched_invoice_id);
CREATE INDEX idx_staged_transaction_contact_id ON staged_transaction (contact_id);
CREATE INDEX idx_staged_transaction_reverses_stage_id ON staged_transaction (reverses_stage_id);
CREATE INDEX idx_staged_transaction_batch_id ON staged_transaction (batch_id);
CREATE INDEX idx_subscription_contact_id ON subscription (contact_id);
CREATE INDEX idx_tax_rate_tax_account_id ON tax_rate (tax_account_id);
CREATE INDEX idx_time_entry_source_batch_id ON time_entry (source_batch_id);
CREATE INDEX idx_time_entry_cost_code_id ON time_entry (cost_code_id);
CREATE INDEX idx_time_entry_project_id ON time_entry (project_id);
CREATE INDEX idx_time_entry_contact_id ON time_entry (contact_id);
CREATE INDEX idx_user_project_scope_project_id ON user_project_scope (project_id);

-- ai_usage is insert-only (AG8).
CREATE TRIGGER ai_usage_no_update
BEFORE UPDATE ON ai_usage
BEGIN
    SELECT RAISE(ABORT, 'AI usage rows are never changed');
END;

CREATE TRIGGER ai_usage_no_delete
BEFORE DELETE ON ai_usage
BEGIN
    SELECT RAISE(ABORT, 'AI usage rows are never deleted');
END;

-- Audit triggers for the part 1 tables (Area 18 section 1.2 pattern).
CREATE TRIGGER audit_ai_setting_insert
AFTER INSERT ON ai_setting
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_setting', NEW.id,
        'Insert',
        NULL,
        json_object(
            'id', NEW.id,
            'enabled', NEW.enabled,
            'provider', NEW.provider,
            'model_tier', NEW.model_tier,
            'paid_plan_confirmed', NEW.paid_plan_confirmed,
            'who_may_use', NEW.who_may_use,
            'monthly_cap_cents', NEW.monthly_cap_cents,
            'per_person_cap_cents', NEW.per_person_cap_cents,
            'merchant_lookup_on', NEW.merchant_lookup_on,
            'read_company_records', NEW.read_company_records,
            'block_post_while_amber', NEW.block_post_while_amber,
            'assistant_auto_post', NEW.assistant_auto_post,
            'assistant_auto_post_limit_cents', NEW.assistant_auto_post_limit_cents,
            'warning_acknowledged_by', NEW.warning_acknowledged_by,
            'warning_acknowledged_at', NEW.warning_acknowledged_at,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_setting_update
AFTER UPDATE ON ai_setting
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_setting', NEW.id,
        'Update',
        json_object(
            'id', OLD.id,
            'enabled', OLD.enabled,
            'provider', OLD.provider,
            'model_tier', OLD.model_tier,
            'paid_plan_confirmed', OLD.paid_plan_confirmed,
            'who_may_use', OLD.who_may_use,
            'monthly_cap_cents', OLD.monthly_cap_cents,
            'per_person_cap_cents', OLD.per_person_cap_cents,
            'merchant_lookup_on', OLD.merchant_lookup_on,
            'read_company_records', OLD.read_company_records,
            'block_post_while_amber', OLD.block_post_while_amber,
            'assistant_auto_post', OLD.assistant_auto_post,
            'assistant_auto_post_limit_cents', OLD.assistant_auto_post_limit_cents,
            'warning_acknowledged_by', OLD.warning_acknowledged_by,
            'warning_acknowledged_at', OLD.warning_acknowledged_at,
            'row_version', OLD.row_version),
        json_object(
            'id', NEW.id,
            'enabled', NEW.enabled,
            'provider', NEW.provider,
            'model_tier', NEW.model_tier,
            'paid_plan_confirmed', NEW.paid_plan_confirmed,
            'who_may_use', NEW.who_may_use,
            'monthly_cap_cents', NEW.monthly_cap_cents,
            'per_person_cap_cents', NEW.per_person_cap_cents,
            'merchant_lookup_on', NEW.merchant_lookup_on,
            'read_company_records', NEW.read_company_records,
            'block_post_while_amber', NEW.block_post_while_amber,
            'assistant_auto_post', NEW.assistant_auto_post,
            'assistant_auto_post_limit_cents', NEW.assistant_auto_post_limit_cents,
            'warning_acknowledged_by', NEW.warning_acknowledged_by,
            'warning_acknowledged_at', NEW.warning_acknowledged_at,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_setting_delete
AFTER DELETE ON ai_setting
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_setting', OLD.id,
        'Delete',
        json_object(
            'id', OLD.id,
            'enabled', OLD.enabled,
            'provider', OLD.provider,
            'model_tier', OLD.model_tier,
            'paid_plan_confirmed', OLD.paid_plan_confirmed,
            'who_may_use', OLD.who_may_use,
            'monthly_cap_cents', OLD.monthly_cap_cents,
            'per_person_cap_cents', OLD.per_person_cap_cents,
            'merchant_lookup_on', OLD.merchant_lookup_on,
            'read_company_records', OLD.read_company_records,
            'block_post_while_amber', OLD.block_post_while_amber,
            'assistant_auto_post', OLD.assistant_auto_post,
            'assistant_auto_post_limit_cents', OLD.assistant_auto_post_limit_cents,
            'warning_acknowledged_by', OLD.warning_acknowledged_by,
            'warning_acknowledged_at', OLD.warning_acknowledged_at,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_removal_term_insert
AFTER INSERT ON ai_removal_term
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_removal_term', NEW.term_id,
        'Insert',
        NULL,
        json_object(
            'term_id', NEW.term_id,
            'term', NEW.term,
            'added_by', NEW.added_by,
            'added_at', NEW.added_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_removal_term_update
AFTER UPDATE ON ai_removal_term
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_removal_term', NEW.term_id,
        'Update',
        json_object(
            'term_id', OLD.term_id,
            'term', OLD.term,
            'added_by', OLD.added_by,
            'added_at', OLD.added_at),
        json_object(
            'term_id', NEW.term_id,
            'term', NEW.term,
            'added_by', NEW.added_by,
            'added_at', NEW.added_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_removal_term_delete
AFTER DELETE ON ai_removal_term
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_removal_term', OLD.term_id,
        'Delete',
        json_object(
            'term_id', OLD.term_id,
            'term', OLD.term,
            'added_by', OLD.added_by,
            'added_at', OLD.added_at),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_agent_run_insert
AFTER INSERT ON agent_run
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'agent_run', NEW.run_id,
        'Insert',
        NULL,
        json_object(
            'run_id', NEW.run_id,
            'user_id', NEW.user_id,
            'kind', NEW.kind,
            'started_at', NEW.started_at,
            'finished_at', NEW.finished_at,
            'status', NEW.status,
            'model', NEW.model,
            'agent_version', NEW.agent_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_agent_run_update
AFTER UPDATE ON agent_run
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'agent_run', NEW.run_id,
        'Update',
        json_object(
            'run_id', OLD.run_id,
            'user_id', OLD.user_id,
            'kind', OLD.kind,
            'started_at', OLD.started_at,
            'finished_at', OLD.finished_at,
            'status', OLD.status,
            'model', OLD.model,
            'agent_version', OLD.agent_version),
        json_object(
            'run_id', NEW.run_id,
            'user_id', NEW.user_id,
            'kind', NEW.kind,
            'started_at', NEW.started_at,
            'finished_at', NEW.finished_at,
            'status', NEW.status,
            'model', NEW.model,
            'agent_version', NEW.agent_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_agent_run_delete
AFTER DELETE ON agent_run
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'agent_run', OLD.run_id,
        'Delete',
        json_object(
            'run_id', OLD.run_id,
            'user_id', OLD.user_id,
            'kind', OLD.kind,
            'started_at', OLD.started_at,
            'finished_at', OLD.finished_at,
            'status', OLD.status,
            'model', OLD.model,
            'agent_version', OLD.agent_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_agent_suggestion_insert
AFTER INSERT ON agent_suggestion
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'agent_suggestion', NEW.suggestion_id,
        'Insert',
        NULL,
        json_object(
            'suggestion_id', NEW.suggestion_id,
            'run_id', NEW.run_id,
            'record_type', NEW.record_type,
            'record_id', NEW.record_id,
            'rationale', NEW.rationale,
            'rule_citations', NEW.rule_citations,
            'agent_version', NEW.agent_version,
            'status', NEW.status,
            'decided_by', NEW.decided_by,
            'decided_at', NEW.decided_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_agent_suggestion_update
AFTER UPDATE ON agent_suggestion
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'agent_suggestion', NEW.suggestion_id,
        'Update',
        json_object(
            'suggestion_id', OLD.suggestion_id,
            'run_id', OLD.run_id,
            'record_type', OLD.record_type,
            'record_id', OLD.record_id,
            'rationale', OLD.rationale,
            'rule_citations', OLD.rule_citations,
            'agent_version', OLD.agent_version,
            'status', OLD.status,
            'decided_by', OLD.decided_by,
            'decided_at', OLD.decided_at),
        json_object(
            'suggestion_id', NEW.suggestion_id,
            'run_id', NEW.run_id,
            'record_type', NEW.record_type,
            'record_id', NEW.record_id,
            'rationale', NEW.rationale,
            'rule_citations', NEW.rule_citations,
            'agent_version', NEW.agent_version,
            'status', NEW.status,
            'decided_by', NEW.decided_by,
            'decided_at', NEW.decided_at),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_agent_suggestion_delete
AFTER DELETE ON agent_suggestion
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'agent_suggestion', OLD.suggestion_id,
        'Delete',
        json_object(
            'suggestion_id', OLD.suggestion_id,
            'run_id', OLD.run_id,
            'record_type', OLD.record_type,
            'record_id', OLD.record_id,
            'rationale', OLD.rationale,
            'rule_citations', OLD.rule_citations,
            'agent_version', OLD.agent_version,
            'status', OLD.status,
            'decided_by', OLD.decided_by,
            'decided_at', OLD.decided_at),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_usage_insert
AFTER INSERT ON ai_usage
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_usage', NEW.usage_id,
        'Insert',
        NULL,
        json_object(
            'usage_id', NEW.usage_id,
            'used_at', NEW.used_at,
            'usage_month', NEW.usage_month,
            'user_id', NEW.user_id,
            'agent_run_id', NEW.agent_run_id,
            'provider', NEW.provider,
            'model', NEW.model,
            'form_code', NEW.form_code,
            'input_tokens', NEW.input_tokens,
            'output_tokens', NEW.output_tokens,
            'cost_millicents', NEW.cost_millicents,
            'outcome', NEW.outcome),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_model_price_insert
AFTER INSERT ON ai_model_price
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_model_price', NEW.price_id,
        'Insert',
        NULL,
        json_object(
            'price_id', NEW.price_id,
            'provider', NEW.provider,
            'model', NEW.model,
            'input_millicents_per_million', NEW.input_millicents_per_million,
            'output_millicents_per_million', NEW.output_millicents_per_million,
            'as_of', NEW.as_of,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_model_price_update
AFTER UPDATE ON ai_model_price
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_model_price', NEW.price_id,
        'Update',
        json_object(
            'price_id', OLD.price_id,
            'provider', OLD.provider,
            'model', OLD.model,
            'input_millicents_per_million', OLD.input_millicents_per_million,
            'output_millicents_per_million', OLD.output_millicents_per_million,
            'as_of', OLD.as_of,
            'row_version', OLD.row_version),
        json_object(
            'price_id', NEW.price_id,
            'provider', NEW.provider,
            'model', NEW.model,
            'input_millicents_per_million', NEW.input_millicents_per_million,
            'output_millicents_per_million', NEW.output_millicents_per_million,
            'as_of', NEW.as_of,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_ai_model_price_delete
AFTER DELETE ON ai_model_price
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'ai_model_price', OLD.price_id,
        'Delete',
        json_object(
            'price_id', OLD.price_id,
            'provider', OLD.provider,
            'model', OLD.model,
            'input_millicents_per_million', OLD.input_millicents_per_million,
            'output_millicents_per_million', OLD.output_millicents_per_million,
            'as_of', OLD.as_of,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_merchant_lookup_insert
AFTER INSERT ON merchant_lookup
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'merchant_lookup', NEW.merchant_id,
        'Insert',
        NULL,
        json_object(
            'merchant_id', NEW.merchant_id,
            'merchant_name', NEW.merchant_name,
            'summary', NEW.summary,
            'looked_up_at', NEW.looked_up_at,
            'looked_up_by', NEW.looked_up_by),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_merchant_lookup_update
AFTER UPDATE ON merchant_lookup
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'merchant_lookup', NEW.merchant_id,
        'Update',
        json_object(
            'merchant_id', OLD.merchant_id,
            'merchant_name', OLD.merchant_name,
            'summary', OLD.summary,
            'looked_up_at', OLD.looked_up_at,
            'looked_up_by', OLD.looked_up_by),
        json_object(
            'merchant_id', NEW.merchant_id,
            'merchant_name', NEW.merchant_name,
            'summary', NEW.summary,
            'looked_up_at', NEW.looked_up_at,
            'looked_up_by', NEW.looked_up_by),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_merchant_lookup_delete
AFTER DELETE ON merchant_lookup
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'merchant_lookup', OLD.merchant_id,
        'Delete',
        json_object(
            'merchant_id', OLD.merchant_id,
            'merchant_name', OLD.merchant_name,
            'summary', OLD.summary,
            'looked_up_at', OLD.looked_up_at,
            'looked_up_by', OLD.looked_up_by),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_address_insert
AFTER INSERT ON capture_address
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_address', NEW.address_id,
        'Insert',
        NULL,
        json_object(
            'address_id', NEW.address_id,
            'address', NEW.address,
            'item_type', NEW.item_type,
            'allowed_senders', NEW.allowed_senders,
            'is_active', NEW.is_active,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_address_update
AFTER UPDATE ON capture_address
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_address', NEW.address_id,
        'Update',
        json_object(
            'address_id', OLD.address_id,
            'address', OLD.address,
            'item_type', OLD.item_type,
            'allowed_senders', OLD.allowed_senders,
            'is_active', OLD.is_active,
            'row_version', OLD.row_version),
        json_object(
            'address_id', NEW.address_id,
            'address', NEW.address,
            'item_type', NEW.item_type,
            'allowed_senders', NEW.allowed_senders,
            'is_active', NEW.is_active,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_address_delete
AFTER DELETE ON capture_address
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_address', OLD.address_id,
        'Delete',
        json_object(
            'address_id', OLD.address_id,
            'address', OLD.address,
            'item_type', OLD.item_type,
            'allowed_senders', OLD.allowed_senders,
            'is_active', OLD.is_active,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_message_insert
AFTER INSERT ON capture_message
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_message', NEW.message_id,
        'Insert',
        NULL,
        json_object(
            'message_id', NEW.message_id,
            'source', NEW.source,
            'address_id', NEW.address_id,
            'provider_message_id', NEW.provider_message_id,
            'from_address', CASE WHEN NEW.from_address IS NULL THEN NULL ELSE '(removed)' END,
            'from_user_id', NEW.from_user_id,
            'from_contact_id', NEW.from_contact_id,
            'uploaded_by_user_id', NEW.uploaded_by_user_id,
            'received_at', NEW.received_at,
            'item_type', NEW.item_type,
            'project_id', NEW.project_id,
            'match_method', NEW.match_method,
            'status', NEW.status,
            'discard_reason_code', NEW.discard_reason_code,
            'discard_reason_text', NEW.discard_reason_text,
            'content_fingerprint', NEW.content_fingerprint,
            'run_id', NEW.run_id,
            'purge_after', NEW.purge_after,
            'reprocess_count', NEW.reprocess_count,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_message_update
AFTER UPDATE ON capture_message
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_message', NEW.message_id,
        'Update',
        json_object(
            'message_id', OLD.message_id,
            'source', OLD.source,
            'address_id', OLD.address_id,
            'provider_message_id', OLD.provider_message_id,
            'from_address', CASE WHEN OLD.from_address IS NULL THEN NULL ELSE '(removed)' END,
            'from_user_id', OLD.from_user_id,
            'from_contact_id', OLD.from_contact_id,
            'uploaded_by_user_id', OLD.uploaded_by_user_id,
            'received_at', OLD.received_at,
            'item_type', OLD.item_type,
            'project_id', OLD.project_id,
            'match_method', OLD.match_method,
            'status', OLD.status,
            'discard_reason_code', OLD.discard_reason_code,
            'discard_reason_text', OLD.discard_reason_text,
            'content_fingerprint', OLD.content_fingerprint,
            'run_id', OLD.run_id,
            'purge_after', OLD.purge_after,
            'reprocess_count', OLD.reprocess_count,
            'row_version', OLD.row_version),
        json_object(
            'message_id', NEW.message_id,
            'source', NEW.source,
            'address_id', NEW.address_id,
            'provider_message_id', NEW.provider_message_id,
            'from_address', CASE WHEN NEW.from_address IS NULL THEN NULL ELSE '(removed)' END,
            'from_user_id', NEW.from_user_id,
            'from_contact_id', NEW.from_contact_id,
            'uploaded_by_user_id', NEW.uploaded_by_user_id,
            'received_at', NEW.received_at,
            'item_type', NEW.item_type,
            'project_id', NEW.project_id,
            'match_method', NEW.match_method,
            'status', NEW.status,
            'discard_reason_code', NEW.discard_reason_code,
            'discard_reason_text', NEW.discard_reason_text,
            'content_fingerprint', NEW.content_fingerprint,
            'run_id', NEW.run_id,
            'purge_after', NEW.purge_after,
            'reprocess_count', NEW.reprocess_count,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_message_delete
AFTER DELETE ON capture_message
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_message', OLD.message_id,
        'Delete',
        json_object(
            'message_id', OLD.message_id,
            'source', OLD.source,
            'address_id', OLD.address_id,
            'provider_message_id', OLD.provider_message_id,
            'from_address', CASE WHEN OLD.from_address IS NULL THEN NULL ELSE '(removed)' END,
            'from_user_id', OLD.from_user_id,
            'from_contact_id', OLD.from_contact_id,
            'uploaded_by_user_id', OLD.uploaded_by_user_id,
            'received_at', OLD.received_at,
            'item_type', OLD.item_type,
            'project_id', OLD.project_id,
            'match_method', OLD.match_method,
            'status', OLD.status,
            'discard_reason_code', OLD.discard_reason_code,
            'discard_reason_text', OLD.discard_reason_text,
            'content_fingerprint', OLD.content_fingerprint,
            'run_id', OLD.run_id,
            'purge_after', OLD.purge_after,
            'reprocess_count', OLD.reprocess_count,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_draft_insert
AFTER INSERT ON capture_draft
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_draft', NEW.draft_id,
        'Insert',
        NULL,
        json_object(
            'draft_id', NEW.draft_id,
            'message_id', NEW.message_id,
            'target_type', NEW.target_type,
            'fields_json', NEW.fields_json,
            'origin', NEW.origin,
            'run_id', NEW.run_id,
            'confirmed_by', NEW.confirmed_by,
            'confirmed_at', NEW.confirmed_at,
            'target_id', NEW.target_id,
            'question_for_user_id', NEW.question_for_user_id,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_draft_update
AFTER UPDATE ON capture_draft
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_draft', NEW.draft_id,
        'Update',
        json_object(
            'draft_id', OLD.draft_id,
            'message_id', OLD.message_id,
            'target_type', OLD.target_type,
            'fields_json', OLD.fields_json,
            'origin', OLD.origin,
            'run_id', OLD.run_id,
            'confirmed_by', OLD.confirmed_by,
            'confirmed_at', OLD.confirmed_at,
            'target_id', OLD.target_id,
            'question_for_user_id', OLD.question_for_user_id,
            'row_version', OLD.row_version),
        json_object(
            'draft_id', NEW.draft_id,
            'message_id', NEW.message_id,
            'target_type', NEW.target_type,
            'fields_json', NEW.fields_json,
            'origin', NEW.origin,
            'run_id', NEW.run_id,
            'confirmed_by', NEW.confirmed_by,
            'confirmed_at', NEW.confirmed_at,
            'target_id', NEW.target_id,
            'question_for_user_id', NEW.question_for_user_id,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_capture_draft_delete
AFTER DELETE ON capture_draft
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'capture_draft', OLD.draft_id,
        'Delete',
        json_object(
            'draft_id', OLD.draft_id,
            'message_id', OLD.message_id,
            'target_type', OLD.target_type,
            'fields_json', OLD.fields_json,
            'origin', OLD.origin,
            'run_id', OLD.run_id,
            'confirmed_by', OLD.confirmed_by,
            'confirmed_at', OLD.confirmed_at,
            'target_id', OLD.target_id,
            'question_for_user_id', OLD.question_for_user_id,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- "AI and vendor enablers" part 2 (owner 2026-12-01 20:40; 2026-12-02 00:55): the assistant auto-post guards, like
-- the 'Rule' guards. An entry with origin 'Agent' posts only with the assistant auto-post control on and within the
-- per-entry limit when the assistant posts it by itself (the writer in audit_context is 'Agent'); a person posting an
-- 'Agent' entry after their OK on the preview is the approval path (O5), not auto-post. The open, unlocked period rule
-- is Area 13's, for every entry; "never when the approval matrix would
-- require approval" stays in the service. Its origin is fixed from creation, so the post guards read OLD.origin (a
-- 'Rule' entry relabelled while posting meets the Rule guard alone). The assistant never pays or approves
-- (it is the writer named in audit_context, set by tx.py), and a bank or card line never posts as the assistant's: a
-- guess waits for a person (owner 12/01 23:50).
CREATE TRIGGER journal_entry_post_agent_control_off
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND OLD.origin = 'Agent'
 AND (SELECT active FROM agent_writer)   -- the assistant posting by itself (tx.py)
 AND COALESCE((SELECT assistant_auto_post FROM ai_setting WHERE id = 1), 0) = 0
BEGIN
    SELECT RAISE(ABORT, 'Cannot post by assistant: the assistant auto-post control is off');
END;

CREATE TRIGGER journal_entry_post_agent_over_limit
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND OLD.origin = 'Agent'
 AND (SELECT active FROM agent_writer)   -- the assistant posting by itself (tx.py)
 AND (SELECT COALESCE(SUM(debit_cents), 0) FROM journal_line WHERE entry_id = NEW.entry_id)
     > COALESCE((SELECT assistant_auto_post_limit_cents FROM ai_setting WHERE id = 1), 0)
BEGIN
    SELECT RAISE(ABORT, 'Cannot post by assistant: the entry is over the auto-post limit');
END;

CREATE TRIGGER journal_entry_post_agent_bank_account
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0 AND OLD.origin = 'Agent'
 AND (SELECT active FROM agent_writer)   -- automatic only (owner 12/02 07:15)
 AND EXISTS (SELECT 1 FROM journal_line AS l JOIN bank_account AS b ON b.account_id = l.account_id
             WHERE l.entry_id = NEW.entry_id)
BEGIN
    SELECT RAISE(ABORT, 'A bank or card line never posts as the assistant''s');
END;

CREATE TRIGGER journal_entry_agent_origin_frozen
BEFORE UPDATE OF origin ON journal_entry
WHEN NEW.origin IS NOT OLD.origin AND (OLD.origin = 'Agent' OR NEW.origin = 'Agent')
 AND OLD.origin IS NOT 'Rule'   -- a 'Rule' entry is already fixed by journal_entry_rule_origin_frozen
BEGIN
    SELECT RAISE(ABORT, 'An entry made by the assistant keeps its origin, and no entry becomes the assistant''s later');
END;

CREATE TRIGGER journal_entry_agent_never_a_payment_insert
BEFORE INSERT ON journal_entry
WHEN NEW.origin = 'Agent' AND NEW.source = 'Payment'
BEGIN
    SELECT RAISE(ABORT, 'The assistant never pays or records a pay run');
END;

CREATE TRIGGER journal_entry_agent_never_a_payment_update
BEFORE UPDATE OF source, origin ON journal_entry
WHEN NEW.origin = 'Agent' AND NEW.source = 'Payment'
BEGIN
    SELECT RAISE(ABORT, 'The assistant never pays or records a pay run');
END;

CREATE TRIGGER payment_never_by_agent_insert
BEFORE INSERT ON payment
WHEN (SELECT active FROM agent_writer)
BEGIN
    SELECT RAISE(ABORT, 'The assistant never pays or records a pay run');
END;

CREATE TRIGGER payment_never_by_agent_update
BEFORE UPDATE ON payment
WHEN (SELECT active FROM agent_writer)
BEGIN
    SELECT RAISE(ABORT, 'The assistant never pays or records a pay run');
END;

CREATE TRIGGER pay_run_never_by_agent_insert
BEFORE INSERT ON pay_run
WHEN (SELECT active FROM agent_writer)
BEGIN
    SELECT RAISE(ABORT, 'The assistant never pays or records a pay run');
END;

CREATE TRIGGER pay_run_never_by_agent_update
BEFORE UPDATE ON pay_run
WHEN (SELECT active FROM agent_writer)
BEGIN
    SELECT RAISE(ABORT, 'The assistant never pays or records a pay run');
END;

CREATE TRIGGER approval_action_never_by_agent
BEFORE INSERT ON approval_action
WHEN (SELECT active FROM agent_writer)
BEGIN
    SELECT RAISE(ABORT, 'The assistant never approves');
END;

-- Owner 12/02 07:15: only the assistant's own match is refused; a person may match a line to a reviewed 'Agent' entry.
CREATE TRIGGER bank_statement_match_never_agent
BEFORE INSERT ON bank_statement_match
WHEN (SELECT active FROM agent_writer)
BEGIN
    SELECT RAISE(ABORT, 'A bank or card line never posts as the assistant''s');
END;

-- Verifier findings on 579beba (owner 12/02 09:10), from rules already decided.
-- 1. A replace write (INSERT OR REPLACE, UPDATE OR REPLACE) removes the row it collides with without the delete or
-- lock guards firing (recursive_triggers is off), so it could relabel an entry's origin or turn a posted entry back
-- into a draft. A write that would collide with another entry, on any of its unique keys, is refused (the
-- statement-line approach).
CREATE TRIGGER journal_entry_no_replace_insert
BEFORE INSERT ON journal_entry
WHEN EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = NEW.entry_id)
  OR (NEW.reverses_entry_id IS NOT NULL
      AND EXISTS (SELECT 1 FROM journal_entry AS r
                  WHERE r.reverses_entry_id = NEW.reverses_entry_id
                    AND ((NEW.reversal_reason IN ('Void', 'Correction') AND r.reversal_reason IN ('Void', 'Correction'))
                         OR (NEW.reversal_reason = 'Accrual reversal' AND r.reversal_reason = 'Accrual reversal'))))
BEGIN
    SELECT RAISE(ABORT, 'A journal entry cannot replace another entry; post a reversing entry');
END;

CREATE TRIGGER journal_entry_no_replace_update
BEFORE UPDATE OF entry_id, entry_number, chain_hash, reverses_entry_id, reversal_reason ON journal_entry
WHEN (NEW.entry_id IS NOT OLD.entry_id
      AND EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = NEW.entry_id))
  OR (NEW.entry_number IS NOT NULL
      AND EXISTS (SELECT 1 FROM journal_entry WHERE entry_number = NEW.entry_number AND entry_id IS NOT OLD.entry_id))
  OR (NEW.chain_hash IS NOT NULL
      AND EXISTS (SELECT 1 FROM journal_entry WHERE chain_hash = NEW.chain_hash AND entry_id IS NOT OLD.entry_id))
  OR (NEW.reverses_entry_id IS NOT NULL
      AND EXISTS (SELECT 1 FROM journal_entry AS r
                  WHERE r.reverses_entry_id = NEW.reverses_entry_id AND r.entry_id IS NOT OLD.entry_id
                    AND ((NEW.reversal_reason IN ('Void', 'Correction') AND r.reversal_reason IN ('Void', 'Correction'))
                         OR (NEW.reversal_reason = 'Accrual reversal' AND r.reversal_reason = 'Accrual reversal'))))
BEGIN
    SELECT RAISE(ABORT, 'A journal entry cannot replace another entry; post a reversing entry');
END;

-- 2. The assistant's writer (audit_context.origin 'Agent', set by tx.py) makes and posts only its own entries: a
-- Human-origin entry, or a payment's, never posts under it.
CREATE TRIGGER journal_entry_agent_writer_insert
BEFORE INSERT ON journal_entry
WHEN (SELECT active FROM agent_writer) AND NEW.origin IS NOT 'Agent'
BEGIN
    SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries');
END;

CREATE TRIGGER journal_entry_agent_writer_post
BEFORE UPDATE OF is_posted ON journal_entry
WHEN NEW.is_posted = 1 AND OLD.is_posted = 0
 AND (SELECT active FROM agent_writer)
 AND (OLD.origin IS NOT 'Agent' OR NEW.origin IS NOT 'Agent')   -- an 'Agent' entry is never a payment's (below)
BEGIN
    SELECT CASE WHEN OLD.source IS 'Payment' OR NEW.source IS 'Payment'
        THEN RAISE(ABORT, 'The assistant never pays or records a pay run') END;
    SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries');
END;

-- 3. The assistant's writer never changes the AI settings, roles, role permissions, approval limits or a user's
-- project scope (roles_permissions_design.md section 8: settings, role or user permissions are not delegable).
CREATE TRIGGER ai_setting_never_by_agent_insert
BEFORE INSERT ON ai_setting WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER ai_setting_never_by_agent_update
BEFORE UPDATE ON ai_setting WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER ai_setting_never_by_agent_delete
BEFORE DELETE ON ai_setting WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER role_never_by_agent_insert
BEFORE INSERT ON role WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER role_never_by_agent_update
BEFORE UPDATE ON role WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER role_never_by_agent_delete
BEFORE DELETE ON role WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER role_permission_never_by_agent_insert
BEFORE INSERT ON role_permission WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER role_permission_never_by_agent_update
BEFORE UPDATE ON role_permission WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER role_permission_never_by_agent_delete
BEFORE DELETE ON role_permission WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER approval_limit_never_by_agent_insert
BEFORE INSERT ON approval_limit WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER approval_limit_never_by_agent_update
BEFORE UPDATE ON approval_limit WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER approval_limit_never_by_agent_delete
BEFORE DELETE ON approval_limit WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER user_project_scope_never_by_agent_insert
BEFORE INSERT ON user_project_scope WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER user_project_scope_never_by_agent_update
BEFORE UPDATE ON user_project_scope WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER user_project_scope_never_by_agent_delete
BEFORE DELETE ON user_project_scope WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

-- 4. The assistant never pays or approves: its writer never touches a pay run line or a payment application, and
-- never changes or removes an approval decision or a statement-line match (the inserts are refused above).
CREATE TRIGGER pay_run_line_never_by_agent_insert
BEFORE INSERT ON pay_run_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

CREATE TRIGGER pay_run_line_never_by_agent_update
BEFORE UPDATE ON pay_run_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

CREATE TRIGGER pay_run_line_never_by_agent_delete
BEFORE DELETE ON pay_run_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

CREATE TRIGGER payment_allocation_never_by_agent_insert
BEFORE INSERT ON payment_allocation WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

CREATE TRIGGER payment_allocation_never_by_agent_update
BEFORE UPDATE ON payment_allocation WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

CREATE TRIGGER payment_allocation_never_by_agent_delete
BEFORE DELETE ON payment_allocation WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

CREATE TRIGGER approval_action_never_by_agent_update
BEFORE UPDATE ON approval_action WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never approves'); END;

CREATE TRIGGER approval_action_never_by_agent_delete
BEFORE DELETE ON approval_action WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never approves'); END;

CREATE TRIGGER bank_statement_match_never_agent_update
BEFORE UPDATE ON bank_statement_match WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'A bank or card line never posts as the assistant''s'); END;

CREATE TRIGGER bank_statement_match_never_agent_delete
BEFORE DELETE ON bank_statement_match WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'A bank or card line never posts as the assistant''s'); END;

-- 5. ai_usage is insert-only (AG8): a replace write onto an existing row is an update by another name.
CREATE TRIGGER ai_usage_no_replace
BEFORE INSERT ON ai_usage
WHEN EXISTS (SELECT 1 FROM ai_usage WHERE usage_id = NEW.usage_id)
BEGIN
    SELECT RAISE(ABORT, 'AI usage rows are never changed');
END;

-- 6. A model's price is changed in place, so the audit log keeps the old price; a replace write would drop the old
-- row with no audit row.
CREATE TRIGGER ai_model_price_no_replace_insert
BEFORE INSERT ON ai_model_price
WHEN EXISTS (SELECT 1 FROM ai_model_price
             WHERE price_id = NEW.price_id OR (provider = NEW.provider AND model = NEW.model))
BEGIN
    SELECT RAISE(ABORT, 'A model price cannot replace another; change the price in place');
END;

CREATE TRIGGER ai_model_price_no_replace_update
BEFORE UPDATE OF price_id, provider, model ON ai_model_price
WHEN EXISTS (SELECT 1 FROM ai_model_price
             WHERE price_id IS NOT OLD.price_id
               AND (price_id = NEW.price_id OR (provider = NEW.provider AND model = NEW.model)))
BEGIN
    SELECT RAISE(ABORT, 'A model price cannot replace another; change the price in place');
END;

-- Owner answers 2026-12-02 10:15 (the three OWNER? items of ae25bcb). The assistant's insert and update guards on
-- payment, pay_run and ai_removal_term also refuse its replace writes (a replace is an insert or an update first).
-- 1. The assistant never deletes a payment or a pay run.
CREATE TRIGGER payment_never_by_agent_delete
BEFORE DELETE ON payment WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

CREATE TRIGGER pay_run_never_by_agent_delete
BEFORE DELETE ON pay_run WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never pays or records a pay run'); END;

-- 2. An approval request's status changes only by a person's decision: the assistant submits a request only as
-- 'Pending' and never approves, rejects or reopens one. It may only cancel a pending or approved one, as the service
-- does when the assistant edits its own entry at its user's request (owner 2026-12-02 11:25, R15: the edit goes
-- through approval again). Every other column is read-only under the assistant's writer (owner 11:25): a changed
-- amount cancels the request and raises a new one, never edits the old one.
-- A request is never replaced (by anyone): a replace would delete it without approval_request_no_delete firing, and
-- could turn a decided request back into a pending one.
CREATE TRIGGER approval_request_pending_by_agent_insert
BEFORE INSERT ON approval_request
WHEN (SELECT active FROM agent_writer) AND NEW.status IS NOT 'Pending'
BEGIN SELECT RAISE(ABORT, 'The assistant never approves'); END;

CREATE TRIGGER approval_request_status_never_by_agent
BEFORE UPDATE OF status ON approval_request
WHEN (SELECT active FROM agent_writer) AND NEW.status IS NOT OLD.status
 AND NOT (NEW.status IS 'Cancelled' AND OLD.status IN ('Pending', 'Approved'))
BEGIN SELECT RAISE(ABORT, 'The assistant never approves'); END;

-- A filed request's proposed change and the run that filed it are fixed for every writer, people included (owner
-- 2026-12-02 22:00): to change a request, cancel it and file a new one. Cancelling, approving and rejecting move only
-- the status columns, so they still work. It is made before the
-- assistant's column lock so that lock (made later, so fired first) still gives the assistant its own message.
CREATE TRIGGER approval_request_change_fixed
BEFORE UPDATE OF change_json, agent_run_id ON approval_request
WHEN NEW.change_json IS NOT OLD.change_json OR NEW.agent_run_id IS NOT OLD.agent_run_id
BEGIN SELECT RAISE(ABORT, 'A filed request''s change and run never change; cancel it and file a new one'); END;

CREATE TRIGGER approval_request_columns_never_by_agent
BEFORE UPDATE ON approval_request
WHEN (SELECT active FROM agent_writer)
 AND (NEW.request_id IS NOT OLD.request_id OR NEW.document_type IS NOT OLD.document_type
      OR NEW.record_type IS NOT OLD.record_type OR NEW.record_id IS NOT OLD.record_id
      OR NEW.amount_cents IS NOT OLD.amount_cents OR NEW.policy_id IS NOT OLD.policy_id
      OR NEW.created_by IS NOT OLD.created_by OR NEW.project_id IS NOT OLD.project_id
      OR NEW.chain_json IS NOT OLD.chain_json OR NEW.submitted_by IS NOT OLD.submitted_by
      OR NEW.submitted_at IS NOT OLD.submitted_at OR NEW.document_digest IS NOT OLD.document_digest
      OR NEW.change_json IS NOT OLD.change_json OR NEW.agent_run_id IS NOT OLD.agent_run_id
      OR (NEW.completed_at IS NOT OLD.completed_at AND NOT (NEW.status IS 'Cancelled' AND OLD.status IS NOT 'Cancelled')))
BEGIN SELECT RAISE(ABORT, 'The assistant never changes an approval request; cancel it and submit a new one'); END;

CREATE TRIGGER approval_request_no_replace_insert
BEFORE INSERT ON approval_request
WHEN EXISTS (SELECT 1 FROM approval_request WHERE request_id = NEW.request_id)
BEGIN SELECT RAISE(ABORT, 'An approval request cannot replace another'); END;

CREATE TRIGGER approval_request_no_replace_update
BEFORE UPDATE OF request_id ON approval_request
WHEN EXISTS (SELECT 1 FROM approval_request WHERE request_id = NEW.request_id AND request_id IS NOT OLD.request_id)
BEGIN SELECT RAISE(ABORT, 'An approval request cannot replace another'); END;

-- 3. Only people (admins, through the service) keep the AI removal terms.
CREATE TRIGGER ai_removal_term_never_by_agent_insert
BEFORE INSERT ON ai_removal_term WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER ai_removal_term_never_by_agent_update
BEFORE UPDATE ON ai_removal_term WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

CREATE TRIGGER ai_removal_term_never_by_agent_delete
BEFORE DELETE ON ai_removal_term WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes AI settings, roles or permissions'); END;

-- The assistant's second wall (owner 2026-12-02 12:35, decisions v174).
-- 1. Every assistant guard keys on agent_writer, so while the stamp is the assistant's nobody changes who is writing:
-- the origin, user, agent run, terminal and software version stay as tx.py stamped them (G5, owner 2026-12-02 17:58).
-- The one change allowed inside the transaction is tx.py's own clear before COMMIT, which empties the origin, user,
-- terminal and version in one statement and keeps the run id, so agent_writer still names the assistant (G4). The
-- next transaction's stamp is the first change on its new connection (total_changes() = 0), which the assistant's SQL
-- inside a transaction can never be. The stamp row is never replaced (it is inserted once, above).
CREATE TRIGGER audit_context_agent_stamp_locked
BEFORE UPDATE ON audit_context
WHEN (OLD.origin IS 'Agent' OR (OLD.origin IS NULL AND OLD.agent_run_id IS NOT NULL))
 AND total_changes() > 0
 AND (NEW.origin IS NOT OLD.origin OR NEW.user_id IS NOT OLD.user_id OR NEW.agent_run_id IS NOT OLD.agent_run_id
      OR NEW.id IS NOT OLD.id OR NEW.terminal_id IS NOT OLD.terminal_id
      OR NEW.software_version_tag IS NOT OLD.software_version_tag)
 AND NOT (OLD.origin IS 'Agent' AND NEW.id IS OLD.id AND NEW.agent_run_id IS OLD.agent_run_id AND NEW.origin IS NULL
          AND NEW.user_id IS NULL AND NEW.terminal_id IS NULL AND NEW.software_version_tag IS NULL)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes who is writing'); END;

CREATE TRIGGER audit_context_no_replace
BEFORE INSERT ON audit_context
WHEN EXISTS (SELECT 1 FROM audit_context)
BEGIN SELECT RAISE(ABORT, 'audit_context has one row; it is never replaced'); END;

-- 2. The assistant's writer never changes the company's controls: settings, approval policies, periods and their
-- history, bank accounts and chain keys (a replace write is an insert or an update first, so it is refused too).
CREATE TRIGGER company_settings_never_by_agent_insert
BEFORE INSERT ON company_settings WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER company_settings_never_by_agent_update
BEFORE UPDATE ON company_settings WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER company_settings_never_by_agent_delete
BEFORE DELETE ON company_settings WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER approval_policy_never_by_agent_insert
BEFORE INSERT ON approval_policy WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER approval_policy_never_by_agent_update
BEFORE UPDATE ON approval_policy WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER approval_policy_never_by_agent_delete
BEFORE DELETE ON approval_policy WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER fiscal_period_never_by_agent_insert
BEFORE INSERT ON fiscal_period WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER fiscal_period_never_by_agent_update
BEFORE UPDATE ON fiscal_period WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER fiscal_period_never_by_agent_delete
BEFORE DELETE ON fiscal_period WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER period_status_history_never_by_agent_insert
BEFORE INSERT ON period_status_history WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER period_status_history_never_by_agent_update
BEFORE UPDATE ON period_status_history WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER period_status_history_never_by_agent_delete
BEFORE DELETE ON period_status_history WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER bank_account_never_by_agent_insert
BEFORE INSERT ON bank_account WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER bank_account_never_by_agent_update
BEFORE UPDATE ON bank_account WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER bank_account_never_by_agent_delete
BEFORE DELETE ON bank_account WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER ledger_chain_key_never_by_agent_insert
BEFORE INSERT ON ledger_chain_key WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER ledger_chain_key_never_by_agent_update
BEFORE UPDATE ON ledger_chain_key WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER ledger_chain_key_never_by_agent_delete
BEFORE DELETE ON ledger_chain_key WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

-- 3. The assistant's writer writes journal lines only on its own draft entries (origin 'Agent', not posted): never
-- on a person's entry, and never on a posted one (the posted-line locks refuse that for everyone). It never changes a
-- line id; an insert onto an existing line id is refused for everyone (journal_line_no_replace_insert, below).
CREATE TRIGGER journal_line_agent_own_draft_insert
BEFORE INSERT ON journal_line WHEN (SELECT active FROM agent_writer)
 AND NOT EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = NEW.entry_id AND origin = 'Agent' AND is_posted = 0)
BEGIN SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries'); END;

CREATE TRIGGER journal_line_agent_own_draft_update
BEFORE UPDATE ON journal_line WHEN (SELECT active FROM agent_writer)
 AND (NOT EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = OLD.entry_id AND origin = 'Agent' AND is_posted = 0)
      OR NOT EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = NEW.entry_id AND origin = 'Agent' AND is_posted = 0)
      OR NEW.line_id IS NOT OLD.line_id)
BEGIN SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries'); END;

CREATE TRIGGER journal_line_agent_own_draft_delete
BEFORE DELETE ON journal_line WHEN (SELECT active FROM agent_writer)
 AND NOT EXISTS (SELECT 1 FROM journal_entry WHERE entry_id = OLD.entry_id AND origin = 'Agent' AND is_posted = 0)
BEGIN SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries'); END;

-- Owner 2026-12-02 (decisions v175). 1. A journal line is never replaced, by anyone: an INSERT OR REPLACE onto an
-- existing line id, or an UPDATE OR REPLACE moving a line onto one, would delete that line without the posted-line
-- locks firing (the journal_entry approach of ae25bcb). A posted line stays append-only.
CREATE TRIGGER journal_line_no_replace_insert
BEFORE INSERT ON journal_line
WHEN EXISTS (SELECT 1 FROM journal_line WHERE line_id = NEW.line_id)
BEGIN SELECT RAISE(ABORT, 'A journal line cannot replace another line'); END;

CREATE TRIGGER journal_line_no_replace_update
BEFORE UPDATE OF line_id ON journal_line
WHEN NEW.line_id IS NOT OLD.line_id AND EXISTS (SELECT 1 FROM journal_line WHERE line_id = NEW.line_id)
BEGIN SELECT RAISE(ABORT, 'A journal line cannot replace another line'); END;

-- 2. The assistant's writer never changes the fiscal years or the approval steps either (replace writes included).
CREATE TRIGGER fiscal_year_never_by_agent_insert
BEFORE INSERT ON fiscal_year WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER fiscal_year_never_by_agent_update
BEFORE UPDATE ON fiscal_year WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER fiscal_year_never_by_agent_delete
BEFORE DELETE ON fiscal_year WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER approval_step_never_by_agent_insert
BEFORE INSERT ON approval_step WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER approval_step_never_by_agent_update
BEFORE UPDATE ON approval_step WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

CREATE TRIGGER approval_step_never_by_agent_delete
BEFORE DELETE ON approval_step WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant never changes company settings, periods, bank accounts or chain keys'); END;

-- The Agent writer's allowed tables (owner 2026-12-02 14:40 and 14:55, owner_decisions v177): deny by default. Under
-- the Agent stamp every table not on the list below refuses INSERT, UPDATE and DELETE (`*_agent_denied_*`, or an
-- older unconditional `*_never_by_agent_*` guard); tests/test_assistant_connection.py fails for a new table until
-- it is placed. The list: journal_entry, journal_line and journal_line_dimension (its own unposted drafts, the
-- older guards kept); entry_number_sequence (UPDATE by exactly one, for the approved auto-post); capture_message,
-- capture_draft; agent_run, agent_suggestion; ai_usage (insert only); merchant_lookup; approval_request (as
-- guarded above); the import staging tables import_batch, staged_transaction, staged_line and bank_statement_line
-- (review statuses only); audit_log (INSERT by the audit triggers; UPDATE and DELETE refused for everyone);
-- audit_context (the writer stamp: audit_context_agent_stamp_locked lets tx.py only clear it whole).

-- entry_number_sequence: the assistant only steps the counter by one when its entry auto-posts.
CREATE TRIGGER entry_number_sequence_agent_step
BEFORE UPDATE ON entry_number_sequence WHEN (SELECT active FROM agent_writer)
 AND (NEW.id IS NOT OLD.id OR NEW.last_number IS NOT OLD.last_number + 1)
BEGIN SELECT RAISE(ABORT, 'The assistant moves the entry number counter forward by exactly one'); END;

-- G6 (owner 2026-12-02 17:58, a planning reading the owner may change): one assistant run steps the counter at most
-- 500 times, so it cannot burn entry numbers. Each step it makes is logged (the audit log is never changed or
-- deleted); a new run starts again from zero.
CREATE TRIGGER entry_number_sequence_agent_cap
BEFORE UPDATE ON entry_number_sequence WHEN (SELECT active FROM agent_writer)
 AND (SELECT COUNT(*) FROM audit_log WHERE table_name = 'entry_number_sequence' AND action = 'Update' AND agent_run_id IS (SELECT agent_run_id FROM agent_writer)) >= 500
BEGIN SELECT RAISE(ABORT, 'The assistant has used 500 entry numbers in this run; a new run starts again from zero'); END;

CREATE TRIGGER entry_number_sequence_agent_step_logged
AFTER UPDATE ON entry_number_sequence WHEN (SELECT active FROM agent_writer)
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'entry_number_sequence', NEW.id, 'Update', json_object('last_number', OLD.last_number),
        json_object('last_number', NEW.last_number),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE INDEX audit_log_agent_counter_steps ON audit_log (agent_run_id)
WHERE table_name = 'entry_number_sequence' AND action = 'Update';

CREATE TRIGGER entry_number_sequence_agent_denied_insert
BEFORE INSERT ON entry_number_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER entry_number_sequence_agent_denied_delete
BEFORE DELETE ON entry_number_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

-- journal_line_dimension: only on the lines of the assistant's own unposted drafts.
CREATE TRIGGER journal_line_dimension_agent_own_draft_insert
BEFORE INSERT ON journal_line_dimension WHEN (SELECT active FROM agent_writer)
 AND (NOT EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id WHERE l.line_id = NEW.line_id AND e.origin = 'Agent' AND e.is_posted = 0))
BEGIN SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries'); END;

CREATE TRIGGER journal_line_dimension_agent_own_draft_update
BEFORE UPDATE ON journal_line_dimension WHEN (SELECT active FROM agent_writer)
 AND (NOT EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id WHERE l.line_id = OLD.line_id AND e.origin = 'Agent' AND e.is_posted = 0) OR NOT EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id WHERE l.line_id = NEW.line_id AND e.origin = 'Agent' AND e.is_posted = 0))
BEGIN SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries'); END;

CREATE TRIGGER journal_line_dimension_agent_own_draft_delete
BEFORE DELETE ON journal_line_dimension WHEN (SELECT active FROM agent_writer)
 AND (NOT EXISTS (SELECT 1 FROM journal_line AS l JOIN journal_entry AS e ON e.entry_id = l.entry_id WHERE l.line_id = OLD.line_id AND e.origin = 'Agent' AND e.is_posted = 0))
BEGIN SELECT RAISE(ABORT, 'The assistant makes and posts only its own entries'); END;

-- Import staging: an import the assistant starts stops at review (review statuses only; no approval, posting,
-- exclusion or reconciliation link).
CREATE TRIGGER import_batch_agent_review_only_insert
BEFORE INSERT ON import_batch WHEN (SELECT active FROM agent_writer)
 AND ((NEW.status IS NOT NULL AND NEW.status NOT IN ('Imported', 'In review')) OR NEW.entry_id IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'An import the assistant starts stops at review; a person approves and posts it'); END;

CREATE TRIGGER import_batch_agent_review_only_update
BEFORE UPDATE ON import_batch WHEN (SELECT active FROM agent_writer)
 AND ((NEW.status IS NOT NULL AND NEW.status NOT IN ('Imported', 'In review')) OR NEW.entry_id IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'An import the assistant starts stops at review; a person approves and posts it'); END;

CREATE TRIGGER staged_transaction_agent_review_only_insert
BEFORE INSERT ON staged_transaction WHEN (SELECT active FROM agent_writer)
 AND ((NEW.status IS NOT NULL AND NEW.status NOT IN ('New', 'Coded', 'Matched')) OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL OR NEW.invoice_id IS NOT NULL OR NEW.payment_id IS NOT NULL OR NEW.entry_id IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'An import the assistant starts stops at review; a person approves and posts it'); END;

CREATE TRIGGER staged_transaction_agent_review_only_update
BEFORE UPDATE ON staged_transaction WHEN (SELECT active FROM agent_writer)
 AND ((NEW.status IS NOT NULL AND NEW.status NOT IN ('New', 'Coded', 'Matched')) OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL OR NEW.invoice_id IS NOT NULL OR NEW.payment_id IS NOT NULL OR NEW.entry_id IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'An import the assistant starts stops at review; a person approves and posts it'); END;

CREATE TRIGGER bank_statement_line_agent_review_only_insert
BEFORE INSERT ON bank_statement_line WHEN (SELECT active FROM agent_writer)
 AND (NEW.status IS NOT 'For review' OR NEW.recon_id IS NOT NULL OR NEW.excluded_by IS NOT NULL OR NEW.excluded_at IS NOT NULL OR NEW.posted_by IS NOT NULL OR NEW.posted_at IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'An import the assistant starts stops at review; a person approves and posts it'); END;

CREATE TRIGGER bank_statement_line_agent_review_only_update
BEFORE UPDATE ON bank_statement_line WHEN (SELECT active FROM agent_writer)
 AND (NEW.status IS NOT 'For review' OR NEW.recon_id IS NOT NULL OR NEW.excluded_by IS NOT NULL OR NEW.excluded_at IS NOT NULL OR NEW.posted_by IS NOT NULL OR NEW.posted_at IS NOT NULL)
BEGIN SELECT RAISE(ABORT, 'An import the assistant starts stops at review; a person approves and posts it'); END;

-- G2 and G3 (owner 2026-12-02 17:58): who made a staged row or bank line. origin 'Agent' is set only by the Agent
-- writer (and always by it) and never changes, for everyone.
CREATE TRIGGER bank_statement_line_agent_mark_insert
BEFORE INSERT ON bank_statement_line
WHEN (NEW.origin IS 'Agent') IS NOT (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

CREATE TRIGGER bank_statement_line_agent_mark_fixed
BEFORE UPDATE OF origin ON bank_statement_line
WHEN NEW.origin IS NOT OLD.origin
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

CREATE TRIGGER import_batch_agent_mark_insert
BEFORE INSERT ON import_batch
WHEN (NEW.origin IS 'Agent') IS NOT (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

CREATE TRIGGER import_batch_agent_mark_fixed
BEFORE UPDATE OF origin ON import_batch
WHEN NEW.origin IS NOT OLD.origin
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

CREATE TRIGGER staged_transaction_agent_mark_insert
BEFORE INSERT ON staged_transaction
WHEN (NEW.origin IS 'Agent') IS NOT (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

CREATE TRIGGER staged_transaction_agent_mark_fixed
BEFORE UPDATE OF origin ON staged_transaction
WHEN NEW.origin IS NOT OLD.origin
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

CREATE TRIGGER staged_line_agent_mark_insert
BEFORE INSERT ON staged_line
WHEN (NEW.origin IS 'Agent') IS NOT (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

CREATE TRIGGER staged_line_agent_mark_fixed
BEFORE UPDATE OF origin ON staged_line
WHEN NEW.origin IS NOT OLD.origin
BEGIN SELECT RAISE(ABORT, 'Only the assistant''s own writer marks a row as the assistant''s, and the mark never changes'); END;

-- G2: a bank line a person imported changes only through that person's approval; the assistant's own lines only
-- while in review (the review guards above still refuse Posted, Excluded and any recon or posting field).
CREATE TRIGGER bank_statement_line_agent_own_update
BEFORE UPDATE ON bank_statement_line WHEN (SELECT active FROM agent_writer)
 AND (OLD.origin IS NOT 'Agent' OR OLD.status IS NOT 'For review')
BEGIN SELECT RAISE(ABORT, 'The assistant edits or deletes only its own bank lines while they are in review; a person approves any other change'); END;

CREATE TRIGGER bank_statement_line_agent_own_delete
BEFORE DELETE ON bank_statement_line WHEN (SELECT active FROM agent_writer)
 AND (OLD.origin IS NOT 'Agent' OR OLD.status IS NOT 'For review')
BEGIN SELECT RAISE(ABORT, 'The assistant edits or deletes only its own bank lines while they are in review; a person approves any other change'); END;

-- G3: the assistant deletes only staged rows it made, and never moves a reviewed import or row back.
CREATE TRIGGER import_batch_agent_own_delete
BEFORE DELETE ON import_batch WHEN (SELECT active FROM agent_writer) AND OLD.origin IS NOT 'Agent'
BEGIN SELECT RAISE(ABORT, 'The assistant deletes only the staged rows it made'); END;

CREATE TRIGGER staged_transaction_agent_own_delete
BEFORE DELETE ON staged_transaction WHEN (SELECT active FROM agent_writer) AND OLD.origin IS NOT 'Agent'
BEGIN SELECT RAISE(ABORT, 'The assistant deletes only the staged rows it made'); END;

CREATE TRIGGER staged_line_agent_own_delete
BEFORE DELETE ON staged_line WHEN (SELECT active FROM agent_writer) AND OLD.origin IS NOT 'Agent'
BEGIN SELECT RAISE(ABORT, 'The assistant deletes only the staged rows it made'); END;

CREATE TRIGGER import_batch_agent_reviewed_fixed
BEFORE UPDATE ON import_batch WHEN (SELECT active FROM agent_writer) AND OLD.status IN ('Approved', 'Posted', 'Voided')
BEGIN SELECT RAISE(ABORT, 'The assistant never moves a reviewed import back; a person decides it'); END;

CREATE TRIGGER staged_transaction_agent_reviewed_fixed
BEFORE UPDATE ON staged_transaction WHEN (SELECT active FROM agent_writer) AND OLD.status IN ('Approved', 'Posted', 'Rejected')
BEGIN SELECT RAISE(ABORT, 'The assistant never moves a reviewed import back; a person decides it'); END;

-- G2: an assistant approval request names the run that filed it.
CREATE TRIGGER approval_request_agent_names_its_run
BEFORE INSERT ON approval_request WHEN (SELECT active FROM agent_writer)
 AND NEW.agent_run_id IS NOT (SELECT agent_run_id FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'An assistant request names the run that filed it'); END;

-- Every other table: denied to the Agent writer (unless an older unconditional guard already denies it).
CREATE TRIGGER access_event_agent_denied_insert
BEFORE INSERT ON access_event WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER access_event_agent_denied_update
BEFORE UPDATE ON access_event WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER access_event_agent_denied_delete
BEFORE DELETE ON access_event WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER account_agent_denied_insert
BEFORE INSERT ON account WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER account_agent_denied_update
BEFORE UPDATE ON account WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER account_agent_denied_delete
BEFORE DELETE ON account WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER account_type_agent_denied_insert
BEFORE INSERT ON account_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER account_type_agent_denied_update
BEFORE UPDATE ON account_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER account_type_agent_denied_delete
BEFORE DELETE ON account_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER addon_schema_version_agent_denied_insert
BEFORE INSERT ON addon_schema_version WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER addon_schema_version_agent_denied_update
BEFORE UPDATE ON addon_schema_version WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER addon_schema_version_agent_denied_delete
BEFORE DELETE ON addon_schema_version WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ai_model_price_agent_denied_insert
BEFORE INSERT ON ai_model_price WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ai_model_price_agent_denied_update
BEFORE UPDATE ON ai_model_price WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ai_model_price_agent_denied_delete
BEFORE DELETE ON ai_model_price WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER alert_dismissal_agent_denied_insert
BEFORE INSERT ON alert_dismissal WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER alert_dismissal_agent_denied_update
BEFORE UPDATE ON alert_dismissal WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER alert_dismissal_agent_denied_delete
BEFORE DELETE ON alert_dismissal WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_line_clearing_agent_denied_insert
BEFORE INSERT ON bank_line_clearing WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_line_clearing_agent_denied_update
BEFORE UPDATE ON bank_line_clearing WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_line_clearing_agent_denied_delete
BEFORE DELETE ON bank_line_clearing WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_reconciliation_agent_denied_insert
BEFORE INSERT ON bank_reconciliation WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_reconciliation_agent_denied_update
BEFORE UPDATE ON bank_reconciliation WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_reconciliation_agent_denied_delete
BEFORE DELETE ON bank_reconciliation WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_reconciliation_event_agent_denied_insert
BEFORE INSERT ON bank_reconciliation_event WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_reconciliation_event_agent_denied_update
BEFORE UPDATE ON bank_reconciliation_event WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_reconciliation_event_agent_denied_delete
BEFORE DELETE ON bank_reconciliation_event WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_rule_agent_denied_insert
BEFORE INSERT ON bank_rule WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_rule_agent_denied_update
BEFORE UPDATE ON bank_rule WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_rule_agent_denied_delete
BEFORE DELETE ON bank_rule WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_transfer_agent_denied_insert
BEFORE INSERT ON bank_transfer WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_transfer_agent_denied_update
BEFORE UPDATE ON bank_transfer WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER bank_transfer_agent_denied_delete
BEFORE DELETE ON bank_transfer WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER capture_address_agent_denied_insert
BEFORE INSERT ON capture_address WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER capture_address_agent_denied_update
BEFORE UPDATE ON capture_address WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER capture_address_agent_denied_delete
BEFORE DELETE ON capture_address WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER change_order_agent_denied_insert
BEFORE INSERT ON change_order WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER change_order_agent_denied_update
BEFORE UPDATE ON change_order WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER change_order_agent_denied_delete
BEFORE DELETE ON change_order WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER change_order_line_agent_denied_insert
BEFORE INSERT ON change_order_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER change_order_line_agent_denied_update
BEFORE UPDATE ON change_order_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER change_order_line_agent_denied_delete
BEFORE DELETE ON change_order_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_step_agent_denied_insert
BEFORE INSERT ON close_step WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_step_agent_denied_update
BEFORE UPDATE ON close_step WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_step_agent_denied_delete
BEFORE DELETE ON close_step WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_agent_denied_insert
BEFORE INSERT ON close_task WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_agent_denied_update
BEFORE UPDATE ON close_task WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_agent_denied_delete
BEFORE DELETE ON close_task WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_dependency_agent_denied_insert
BEFORE INSERT ON close_task_dependency WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_dependency_agent_denied_update
BEFORE UPDATE ON close_task_dependency WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_dependency_agent_denied_delete
BEFORE DELETE ON close_task_dependency WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_template_agent_denied_insert
BEFORE INSERT ON close_task_template WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_template_agent_denied_update
BEFORE UPDATE ON close_task_template WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_template_agent_denied_delete
BEFORE DELETE ON close_task_template WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_template_dependency_agent_denied_insert
BEFORE INSERT ON close_task_template_dependency WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_template_dependency_agent_denied_update
BEFORE UPDATE ON close_task_template_dependency WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER close_task_template_dependency_agent_denied_delete
BEFORE DELETE ON close_task_template_dependency WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_addon_agent_denied_insert
BEFORE INSERT ON company_addon WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_addon_agent_denied_update
BEFORE UPDATE ON company_addon WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_addon_agent_denied_delete
BEFORE DELETE ON company_addon WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_entity_agent_denied_insert
BEFORE INSERT ON company_entity WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_entity_agent_denied_update
BEFORE UPDATE ON company_entity WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_entity_agent_denied_delete
BEFORE DELETE ON company_entity WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_holiday_agent_denied_insert
BEFORE INSERT ON company_holiday WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_holiday_agent_denied_update
BEFORE UPDATE ON company_holiday WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER company_holiday_agent_denied_delete
BEFORE DELETE ON company_holiday WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contact_agent_denied_insert
BEFORE INSERT ON contact WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contact_agent_denied_update
BEFORE UPDATE ON contact WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contact_agent_denied_delete
BEFORE DELETE ON contact WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contact_site_agent_denied_insert
BEFORE INSERT ON contact_site WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contact_site_agent_denied_update
BEFORE UPDATE ON contact_site WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contact_site_agent_denied_delete
BEFORE DELETE ON contact_site WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contract_agent_denied_insert
BEFORE INSERT ON contract WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contract_agent_denied_update
BEFORE UPDATE ON contract WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contract_agent_denied_delete
BEFORE DELETE ON contract WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contract_line_agent_denied_insert
BEFORE INSERT ON contract_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contract_line_agent_denied_update
BEFORE UPDATE ON contract_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER contract_line_agent_denied_delete
BEFORE DELETE ON contract_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER cost_code_agent_denied_insert
BEFORE INSERT ON cost_code WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER cost_code_agent_denied_update
BEFORE UPDATE ON cost_code WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER cost_code_agent_denied_delete
BEFORE DELETE ON cost_code WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER custom_field_def_agent_denied_insert
BEFORE INSERT ON custom_field_def WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER custom_field_def_agent_denied_update
BEFORE UPDATE ON custom_field_def WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER custom_field_def_agent_denied_delete
BEFORE DELETE ON custom_field_def WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER custom_field_value_agent_denied_insert
BEFORE INSERT ON custom_field_value WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER custom_field_value_agent_denied_update
BEFORE UPDATE ON custom_field_value WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER custom_field_value_agent_denied_delete
BEFORE DELETE ON custom_field_value WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER customer_number_agent_denied_insert
BEFORE INSERT ON customer_number WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER customer_number_agent_denied_update
BEFORE UPDATE ON customer_number WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER customer_number_agent_denied_delete
BEFORE DELETE ON customer_number WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deferral_agent_denied_insert
BEFORE INSERT ON deferral WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deferral_agent_denied_update
BEFORE UPDATE ON deferral WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deferral_agent_denied_delete
BEFORE DELETE ON deferral WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deferral_schedule_line_agent_denied_insert
BEFORE INSERT ON deferral_schedule_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deferral_schedule_line_agent_denied_update
BEFORE UPDATE ON deferral_schedule_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deferral_schedule_line_agent_denied_delete
BEFORE DELETE ON deferral_schedule_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_agent_denied_insert
BEFORE INSERT ON deposit WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_agent_denied_update
BEFORE UPDATE ON deposit WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_agent_denied_delete
BEFORE DELETE ON deposit WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_line_agent_denied_insert
BEFORE INSERT ON deposit_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_line_agent_denied_update
BEFORE UPDATE ON deposit_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_line_agent_denied_delete
BEFORE DELETE ON deposit_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_sequence_agent_denied_insert
BEFORE INSERT ON deposit_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_sequence_agent_denied_update
BEFORE UPDATE ON deposit_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER deposit_sequence_agent_denied_delete
BEFORE DELETE ON deposit_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER dimension_type_agent_denied_insert
BEFORE INSERT ON dimension_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER dimension_type_agent_denied_update
BEFORE UPDATE ON dimension_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER dimension_type_agent_denied_delete
BEFORE DELETE ON dimension_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER dimension_value_agent_denied_insert
BEFORE INSERT ON dimension_value WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER dimension_value_agent_denied_update
BEFORE UPDATE ON dimension_value WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER dimension_value_agent_denied_delete
BEFORE DELETE ON dimension_value WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER document_approval_setting_agent_denied_insert
BEFORE INSERT ON document_approval_setting WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER document_approval_setting_agent_denied_update
BEFORE UPDATE ON document_approval_setting WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER document_approval_setting_agent_denied_delete
BEFORE DELETE ON document_approval_setting WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER estimate_agent_denied_insert
BEFORE INSERT ON estimate WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER estimate_agent_denied_update
BEFORE UPDATE ON estimate WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER estimate_agent_denied_delete
BEFORE DELETE ON estimate WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER estimate_line_agent_denied_insert
BEFORE INSERT ON estimate_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER estimate_line_agent_denied_update
BEFORE UPDATE ON estimate_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER estimate_line_agent_denied_delete
BEFORE DELETE ON estimate_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER file_attachment_agent_denied_insert
BEFORE INSERT ON file_attachment WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER file_attachment_agent_denied_update
BEFORE UPDATE ON file_attachment WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER file_attachment_agent_denied_delete
BEFORE DELETE ON file_attachment WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER form_1099_threshold_agent_denied_insert
BEFORE INSERT ON form_1099_threshold WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER form_1099_threshold_agent_denied_update
BEFORE UPDATE ON form_1099_threshold WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER form_1099_threshold_agent_denied_delete
BEFORE DELETE ON form_1099_threshold WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER goods_receipt_agent_denied_insert
BEFORE INSERT ON goods_receipt WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER goods_receipt_agent_denied_update
BEFORE UPDATE ON goods_receipt WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER goods_receipt_agent_denied_delete
BEFORE DELETE ON goods_receipt WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER goods_receipt_line_agent_denied_insert
BEFORE INSERT ON goods_receipt_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER goods_receipt_line_agent_denied_update
BEFORE UPDATE ON goods_receipt_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER goods_receipt_line_agent_denied_delete
BEFORE DELETE ON goods_receipt_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER import_mapping_agent_denied_insert
BEFORE INSERT ON import_mapping WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER import_mapping_agent_denied_update
BEFORE UPDATE ON import_mapping WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER import_mapping_agent_denied_delete
BEFORE DELETE ON import_mapping WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER import_source_agent_denied_insert
BEFORE INSERT ON import_source WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER import_source_agent_denied_update
BEFORE UPDATE ON import_source WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER import_source_agent_denied_delete
BEFORE DELETE ON import_source WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_agent_denied_insert
BEFORE INSERT ON invoice WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_agent_denied_update
BEFORE UPDATE ON invoice WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_agent_denied_delete
BEFORE DELETE ON invoice WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_line_agent_denied_insert
BEFORE INSERT ON invoice_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_line_agent_denied_update
BEFORE UPDATE ON invoice_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_line_agent_denied_delete
BEFORE DELETE ON invoice_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_line_dimension_agent_denied_insert
BEFORE INSERT ON invoice_line_dimension WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_line_dimension_agent_denied_update
BEFORE UPDATE ON invoice_line_dimension WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_line_dimension_agent_denied_delete
BEFORE DELETE ON invoice_line_dimension WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_series_agent_denied_insert
BEFORE INSERT ON invoice_series WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_series_agent_denied_update
BEFORE UPDATE ON invoice_series WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER invoice_series_agent_denied_delete
BEFORE DELETE ON invoice_series WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ledger_checkpoint_agent_denied_insert
BEFORE INSERT ON ledger_checkpoint WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ledger_checkpoint_agent_denied_update
BEFORE UPDATE ON ledger_checkpoint WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ledger_checkpoint_agent_denied_delete
BEFORE DELETE ON ledger_checkpoint WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ledger_period_balance_agent_denied_insert
BEFORE INSERT ON ledger_period_balance WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ledger_period_balance_agent_denied_update
BEFORE UPDATE ON ledger_period_balance WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER ledger_period_balance_agent_denied_delete
BEFORE DELETE ON ledger_period_balance WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER lock_area_agent_denied_insert
BEFORE INSERT ON lock_area WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER lock_area_agent_denied_update
BEFORE UPDATE ON lock_area WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER lock_area_agent_denied_delete
BEFORE DELETE ON lock_area WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER material_code_agent_denied_insert
BEFORE INSERT ON material_code WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER material_code_agent_denied_update
BEFORE UPDATE ON material_code WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER material_code_agent_denied_delete
BEFORE DELETE ON material_code WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER payment_term_agent_denied_insert
BEFORE INSERT ON payment_term WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER payment_term_agent_denied_update
BEFORE UPDATE ON payment_term WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER payment_term_agent_denied_delete
BEFORE DELETE ON payment_term WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_close_check_agent_denied_insert
BEFORE INSERT ON period_close_check WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_close_check_agent_denied_update
BEFORE UPDATE ON period_close_check WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_close_check_agent_denied_delete
BEFORE DELETE ON period_close_check WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_close_snapshot_agent_denied_insert
BEFORE INSERT ON period_close_snapshot WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_close_snapshot_agent_denied_update
BEFORE UPDATE ON period_close_snapshot WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_close_snapshot_agent_denied_delete
BEFORE DELETE ON period_close_snapshot WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_lock_agent_denied_insert
BEFORE INSERT ON period_lock WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_lock_agent_denied_update
BEFORE UPDATE ON period_lock WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER period_lock_agent_denied_delete
BEFORE DELETE ON period_lock WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER permission_agent_denied_insert
BEFORE INSERT ON permission WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER permission_agent_denied_update
BEFORE UPDATE ON permission WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER permission_agent_denied_delete
BEFORE DELETE ON permission WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER poc_snapshot_agent_denied_insert
BEFORE INSERT ON poc_snapshot WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER poc_snapshot_agent_denied_update
BEFORE UPDATE ON poc_snapshot WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER poc_snapshot_agent_denied_delete
BEFORE DELETE ON poc_snapshot WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER progress_billing_application_agent_denied_insert
BEFORE INSERT ON progress_billing_application WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER progress_billing_application_agent_denied_update
BEFORE UPDATE ON progress_billing_application WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER progress_billing_application_agent_denied_delete
BEFORE DELETE ON progress_billing_application WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER project_agent_denied_insert
BEFORE INSERT ON project WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER project_agent_denied_update
BEFORE UPDATE ON project WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER project_agent_denied_delete
BEFORE DELETE ON project WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER project_budget_agent_denied_insert
BEFORE INSERT ON project_budget WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER project_budget_agent_denied_update
BEFORE UPDATE ON project_budget WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER project_budget_agent_denied_delete
BEFORE DELETE ON project_budget WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER purchase_order_agent_denied_insert
BEFORE INSERT ON purchase_order WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER purchase_order_agent_denied_update
BEFORE UPDATE ON purchase_order WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER purchase_order_agent_denied_delete
BEFORE DELETE ON purchase_order WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER purchase_order_line_agent_denied_insert
BEFORE INSERT ON purchase_order_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER purchase_order_line_agent_denied_update
BEFORE UPDATE ON purchase_order_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER purchase_order_line_agent_denied_delete
BEFORE DELETE ON purchase_order_line WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saas_subscription_agent_denied_insert
BEFORE INSERT ON saas_subscription WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saas_subscription_agent_denied_update
BEFORE UPDATE ON saas_subscription WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saas_subscription_agent_denied_delete
BEFORE DELETE ON saas_subscription WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saas_usage_telemetry_agent_denied_insert
BEFORE INSERT ON saas_usage_telemetry WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saas_usage_telemetry_agent_denied_update
BEFORE UPDATE ON saas_usage_telemetry WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saas_usage_telemetry_agent_denied_delete
BEFORE DELETE ON saas_usage_telemetry WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saved_view_agent_denied_insert
BEFORE INSERT ON saved_view WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saved_view_agent_denied_update
BEFORE UPDATE ON saved_view WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER saved_view_agent_denied_delete
BEFORE DELETE ON saved_view WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER service_stage_agent_denied_insert
BEFORE INSERT ON service_stage WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER service_stage_agent_denied_update
BEFORE UPDATE ON service_stage WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER service_stage_agent_denied_delete
BEFORE DELETE ON service_stage WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER service_type_agent_denied_insert
BEFORE INSERT ON service_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER service_type_agent_denied_update
BEFORE UPDATE ON service_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER service_type_agent_denied_delete
BEFORE DELETE ON service_type WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER stage_trigger_agent_denied_insert
BEFORE INSERT ON stage_trigger WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER stage_trigger_agent_denied_update
BEFORE UPDATE ON stage_trigger WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER stage_trigger_agent_denied_delete
BEFORE DELETE ON stage_trigger WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER stage_trigger_run_agent_denied_insert
BEFORE INSERT ON stage_trigger_run WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER stage_trigger_run_agent_denied_update
BEFORE UPDATE ON stage_trigger_run WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER stage_trigger_run_agent_denied_delete
BEFORE DELETE ON stage_trigger_run WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER subscription_agent_denied_insert
BEFORE INSERT ON subscription WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER subscription_agent_denied_update
BEFORE UPDATE ON subscription WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER subscription_agent_denied_delete
BEFORE DELETE ON subscription WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER tax_rate_agent_denied_insert
BEFORE INSERT ON tax_rate WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER tax_rate_agent_denied_update
BEFORE UPDATE ON tax_rate WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER tax_rate_agent_denied_delete
BEFORE DELETE ON tax_rate WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER time_entry_agent_denied_insert
BEFORE INSERT ON time_entry WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER time_entry_agent_denied_update
BEFORE UPDATE ON time_entry WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER time_entry_agent_denied_delete
BEFORE DELETE ON time_entry WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER unit_of_measure_agent_denied_insert
BEFORE INSERT ON unit_of_measure WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER unit_of_measure_agent_denied_update
BEFORE UPDATE ON unit_of_measure WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER unit_of_measure_agent_denied_delete
BEFORE DELETE ON unit_of_measure WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER user_list_pref_agent_denied_insert
BEFORE INSERT ON user_list_pref WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER user_list_pref_agent_denied_update
BEFORE UPDATE ON user_list_pref WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER user_list_pref_agent_denied_delete
BEFORE DELETE ON user_list_pref WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER vendor_number_agent_denied_insert
BEFORE INSERT ON vendor_number WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER vendor_number_agent_denied_update
BEFORE UPDATE ON vendor_number WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER vendor_number_agent_denied_delete
BEFORE DELETE ON vendor_number WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER voucher_sequence_agent_denied_insert
BEFORE INSERT ON voucher_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER voucher_sequence_agent_denied_update
BEFORE UPDATE ON voucher_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

CREATE TRIGGER voucher_sequence_agent_denied_delete
BEFORE DELETE ON voucher_sequence WHEN (SELECT active FROM agent_writer)
BEGIN SELECT RAISE(ABORT, 'The assistant can''t change this; it may prepare a draft for a person to accept'); END;

-- Area 9: units and material codes are never deleted, only made inactive (integrity, like approval_request's).
CREATE TRIGGER unit_of_measure_no_delete
BEFORE DELETE ON unit_of_measure
BEGIN
    SELECT RAISE(ABORT, 'A unit is never deleted; make it inactive');
END;

CREATE TRIGGER material_code_no_delete
BEFORE DELETE ON material_code
BEGIN
    SELECT RAISE(ABORT, 'A material code is never deleted; make it inactive');
END;

-- Audit triggers for the part 3 tables (Area 18 section 1.2 pattern).
CREATE TRIGGER audit_unit_of_measure_insert
AFTER INSERT ON unit_of_measure
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'unit_of_measure', NEW.unit_id,
        'Insert',
        NULL,
        json_object(
            'unit_id', NEW.unit_id,
            'code', NEW.code,
            'is_active', NEW.is_active,
            'is_shipped', NEW.is_shipped,
            'sort_order', NEW.sort_order,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_unit_of_measure_update
AFTER UPDATE ON unit_of_measure
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'unit_of_measure', NEW.unit_id,
        'Update',
        json_object(
            'unit_id', OLD.unit_id,
            'code', OLD.code,
            'is_active', OLD.is_active,
            'is_shipped', OLD.is_shipped,
            'sort_order', OLD.sort_order,
            'row_version', OLD.row_version),
        json_object(
            'unit_id', NEW.unit_id,
            'code', NEW.code,
            'is_active', NEW.is_active,
            'is_shipped', NEW.is_shipped,
            'sort_order', NEW.sort_order,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_unit_of_measure_delete
AFTER DELETE ON unit_of_measure
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'unit_of_measure', OLD.unit_id,
        'Delete',
        json_object(
            'unit_id', OLD.unit_id,
            'code', OLD.code,
            'is_active', OLD.is_active,
            'is_shipped', OLD.is_shipped,
            'sort_order', OLD.sort_order,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_material_code_insert
AFTER INSERT ON material_code
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'material_code', NEW.material_id,
        'Insert',
        NULL,
        json_object(
            'material_id', NEW.material_id,
            'code', NEW.code,
            'description', NEW.description,
            'vendor_id', NEW.vendor_id,
            'vendor_sku', NEW.vendor_sku,
            'item_sku', NEW.item_sku,
            'reorder_point', NEW.reorder_point,
            'is_service', NEW.is_service,
            'unit_id', NEW.unit_id,
            'cost_code_id', NEW.cost_code_id,
            'default_unit_cost_cents', NEW.default_unit_cost_cents,
            'is_stocked', NEW.is_stocked,
            'is_active', NEW.is_active,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_material_code_update
AFTER UPDATE ON material_code
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'material_code', NEW.material_id,
        'Update',
        json_object(
            'material_id', OLD.material_id,
            'code', OLD.code,
            'description', OLD.description,
            'vendor_id', OLD.vendor_id,
            'vendor_sku', OLD.vendor_sku,
            'item_sku', OLD.item_sku,
            'reorder_point', OLD.reorder_point,
            'is_service', OLD.is_service,
            'unit_id', OLD.unit_id,
            'cost_code_id', OLD.cost_code_id,
            'default_unit_cost_cents', OLD.default_unit_cost_cents,
            'is_stocked', OLD.is_stocked,
            'is_active', OLD.is_active,
            'row_version', OLD.row_version),
        json_object(
            'material_id', NEW.material_id,
            'code', NEW.code,
            'description', NEW.description,
            'vendor_id', NEW.vendor_id,
            'vendor_sku', NEW.vendor_sku,
            'item_sku', NEW.item_sku,
            'reorder_point', NEW.reorder_point,
            'is_service', NEW.is_service,
            'unit_id', NEW.unit_id,
            'cost_code_id', NEW.cost_code_id,
            'default_unit_cost_cents', NEW.default_unit_cost_cents,
            'is_stocked', NEW.is_stocked,
            'is_active', NEW.is_active,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_material_code_delete
AFTER DELETE ON material_code
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'material_code', OLD.material_id,
        'Delete',
        json_object(
            'material_id', OLD.material_id,
            'code', OLD.code,
            'description', OLD.description,
            'vendor_id', OLD.vendor_id,
            'vendor_sku', OLD.vendor_sku,
            'item_sku', OLD.item_sku,
            'reorder_point', OLD.reorder_point,
            'is_service', OLD.is_service,
            'unit_id', OLD.unit_id,
            'cost_code_id', OLD.cost_code_id,
            'default_unit_cost_cents', OLD.default_unit_cost_cents,
            'is_stocked', OLD.is_stocked,
            'is_active', OLD.is_active,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_purchase_order_insert
AFTER INSERT ON purchase_order
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'purchase_order', NEW.po_id,
        'Insert',
        NULL,
        json_object(
            'po_id', NEW.po_id,
            'po_number', NEW.po_number,
            'po_type', NEW.po_type,
            'vendor_id', NEW.vendor_id,
            'project_id', NEW.project_id,
            'contract_id', NEW.contract_id,
            'issue_date', NEW.issue_date,
            'expected_on', NEW.expected_on,
            'status', NEW.status,
            'committed_at', NEW.committed_at,
            'sent_method', NEW.sent_method,
            'sent_by', NEW.sent_by,
            'sent_at', NEW.sent_at,
            'retainage_pct', NEW.retainage_pct,
            'revision_no', NEW.revision_no,
            'approval_request_id', NEW.approval_request_id,
            'terms', NEW.terms,
            'closed_at', NEW.closed_at,
            'close_reason_code', NEW.close_reason_code,
            'close_reason_text', NEW.close_reason_text,
            'origin', NEW.origin,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_purchase_order_update
AFTER UPDATE ON purchase_order
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'purchase_order', NEW.po_id,
        'Update',
        json_object(
            'po_id', OLD.po_id,
            'po_number', OLD.po_number,
            'po_type', OLD.po_type,
            'vendor_id', OLD.vendor_id,
            'project_id', OLD.project_id,
            'contract_id', OLD.contract_id,
            'issue_date', OLD.issue_date,
            'expected_on', OLD.expected_on,
            'status', OLD.status,
            'committed_at', OLD.committed_at,
            'sent_method', OLD.sent_method,
            'sent_by', OLD.sent_by,
            'sent_at', OLD.sent_at,
            'retainage_pct', OLD.retainage_pct,
            'revision_no', OLD.revision_no,
            'approval_request_id', OLD.approval_request_id,
            'terms', OLD.terms,
            'closed_at', OLD.closed_at,
            'close_reason_code', OLD.close_reason_code,
            'close_reason_text', OLD.close_reason_text,
            'origin', OLD.origin,
            'row_version', OLD.row_version),
        json_object(
            'po_id', NEW.po_id,
            'po_number', NEW.po_number,
            'po_type', NEW.po_type,
            'vendor_id', NEW.vendor_id,
            'project_id', NEW.project_id,
            'contract_id', NEW.contract_id,
            'issue_date', NEW.issue_date,
            'expected_on', NEW.expected_on,
            'status', NEW.status,
            'committed_at', NEW.committed_at,
            'sent_method', NEW.sent_method,
            'sent_by', NEW.sent_by,
            'sent_at', NEW.sent_at,
            'retainage_pct', NEW.retainage_pct,
            'revision_no', NEW.revision_no,
            'approval_request_id', NEW.approval_request_id,
            'terms', NEW.terms,
            'closed_at', NEW.closed_at,
            'close_reason_code', NEW.close_reason_code,
            'close_reason_text', NEW.close_reason_text,
            'origin', NEW.origin,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_purchase_order_delete
AFTER DELETE ON purchase_order
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'purchase_order', OLD.po_id,
        'Delete',
        json_object(
            'po_id', OLD.po_id,
            'po_number', OLD.po_number,
            'po_type', OLD.po_type,
            'vendor_id', OLD.vendor_id,
            'project_id', OLD.project_id,
            'contract_id', OLD.contract_id,
            'issue_date', OLD.issue_date,
            'expected_on', OLD.expected_on,
            'status', OLD.status,
            'committed_at', OLD.committed_at,
            'sent_method', OLD.sent_method,
            'sent_by', OLD.sent_by,
            'sent_at', OLD.sent_at,
            'retainage_pct', OLD.retainage_pct,
            'revision_no', OLD.revision_no,
            'approval_request_id', OLD.approval_request_id,
            'terms', OLD.terms,
            'closed_at', OLD.closed_at,
            'close_reason_code', OLD.close_reason_code,
            'close_reason_text', OLD.close_reason_text,
            'origin', OLD.origin,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_purchase_order_line_insert
AFTER INSERT ON purchase_order_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'purchase_order_line', NEW.po_line_id,
        'Insert',
        NULL,
        json_object(
            'po_line_id', NEW.po_line_id,
            'po_id', NEW.po_id,
            'line_no', NEW.line_no,
            'line_type', NEW.line_type,
            'material_id', NEW.material_id,
            'description', NEW.description,
            'quantity', NEW.quantity,
            'unit_id', NEW.unit_id,
            'unit_cost_hundredth_cents', NEW.unit_cost_hundredth_cents,
            'amount_cents', NEW.amount_cents,
            'project_id', NEW.project_id,
            'cost_code_id', NEW.cost_code_id,
            'account_id', NEW.account_id,
            'expected_on', NEW.expected_on,
            'match_type', NEW.match_type,
            'tax_rate_id', NEW.tax_rate_id,
            'scheduled_value_cents', NEW.scheduled_value_cents,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_purchase_order_line_update
AFTER UPDATE ON purchase_order_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'purchase_order_line', NEW.po_line_id,
        'Update',
        json_object(
            'po_line_id', OLD.po_line_id,
            'po_id', OLD.po_id,
            'line_no', OLD.line_no,
            'line_type', OLD.line_type,
            'material_id', OLD.material_id,
            'description', OLD.description,
            'quantity', OLD.quantity,
            'unit_id', OLD.unit_id,
            'unit_cost_hundredth_cents', OLD.unit_cost_hundredth_cents,
            'amount_cents', OLD.amount_cents,
            'project_id', OLD.project_id,
            'cost_code_id', OLD.cost_code_id,
            'account_id', OLD.account_id,
            'expected_on', OLD.expected_on,
            'match_type', OLD.match_type,
            'tax_rate_id', OLD.tax_rate_id,
            'scheduled_value_cents', OLD.scheduled_value_cents,
            'row_version', OLD.row_version),
        json_object(
            'po_line_id', NEW.po_line_id,
            'po_id', NEW.po_id,
            'line_no', NEW.line_no,
            'line_type', NEW.line_type,
            'material_id', NEW.material_id,
            'description', NEW.description,
            'quantity', NEW.quantity,
            'unit_id', NEW.unit_id,
            'unit_cost_hundredth_cents', NEW.unit_cost_hundredth_cents,
            'amount_cents', NEW.amount_cents,
            'project_id', NEW.project_id,
            'cost_code_id', NEW.cost_code_id,
            'account_id', NEW.account_id,
            'expected_on', NEW.expected_on,
            'match_type', NEW.match_type,
            'tax_rate_id', NEW.tax_rate_id,
            'scheduled_value_cents', NEW.scheduled_value_cents,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_purchase_order_line_delete
AFTER DELETE ON purchase_order_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'purchase_order_line', OLD.po_line_id,
        'Delete',
        json_object(
            'po_line_id', OLD.po_line_id,
            'po_id', OLD.po_id,
            'line_no', OLD.line_no,
            'line_type', OLD.line_type,
            'material_id', OLD.material_id,
            'description', OLD.description,
            'quantity', OLD.quantity,
            'unit_id', OLD.unit_id,
            'unit_cost_hundredth_cents', OLD.unit_cost_hundredth_cents,
            'amount_cents', OLD.amount_cents,
            'project_id', OLD.project_id,
            'cost_code_id', OLD.cost_code_id,
            'account_id', OLD.account_id,
            'expected_on', OLD.expected_on,
            'match_type', OLD.match_type,
            'tax_rate_id', OLD.tax_rate_id,
            'scheduled_value_cents', OLD.scheduled_value_cents,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_goods_receipt_insert
AFTER INSERT ON goods_receipt
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'goods_receipt', NEW.receipt_id,
        'Insert',
        NULL,
        json_object(
            'receipt_id', NEW.receipt_id,
            'receipt_no', NEW.receipt_no,
            'po_id', NEW.po_id,
            'kind', NEW.kind,
            'project_id', NEW.project_id,
            'received_on', NEW.received_on,
            'received_by', NEW.received_by,
            'status', NEW.status,
            'entry_id', NEW.entry_id,
            'operation_id', NEW.operation_id,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_goods_receipt_update
AFTER UPDATE ON goods_receipt
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'goods_receipt', NEW.receipt_id,
        'Update',
        json_object(
            'receipt_id', OLD.receipt_id,
            'receipt_no', OLD.receipt_no,
            'po_id', OLD.po_id,
            'kind', OLD.kind,
            'project_id', OLD.project_id,
            'received_on', OLD.received_on,
            'received_by', OLD.received_by,
            'status', OLD.status,
            'entry_id', OLD.entry_id,
            'operation_id', OLD.operation_id,
            'row_version', OLD.row_version),
        json_object(
            'receipt_id', NEW.receipt_id,
            'receipt_no', NEW.receipt_no,
            'po_id', NEW.po_id,
            'kind', NEW.kind,
            'project_id', NEW.project_id,
            'received_on', NEW.received_on,
            'received_by', NEW.received_by,
            'status', NEW.status,
            'entry_id', NEW.entry_id,
            'operation_id', NEW.operation_id,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_goods_receipt_delete
AFTER DELETE ON goods_receipt
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'goods_receipt', OLD.receipt_id,
        'Delete',
        json_object(
            'receipt_id', OLD.receipt_id,
            'receipt_no', OLD.receipt_no,
            'po_id', OLD.po_id,
            'kind', OLD.kind,
            'project_id', OLD.project_id,
            'received_on', OLD.received_on,
            'received_by', OLD.received_by,
            'status', OLD.status,
            'entry_id', OLD.entry_id,
            'operation_id', OLD.operation_id,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_goods_receipt_line_insert
AFTER INSERT ON goods_receipt_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'goods_receipt_line', NEW.receipt_line_id,
        'Insert',
        NULL,
        json_object(
            'receipt_line_id', NEW.receipt_line_id,
            'receipt_id', NEW.receipt_id,
            'po_line_id', NEW.po_line_id,
            'quantity', NEW.quantity,
            'unit_cost_hundredth_cents', NEW.unit_cost_hundredth_cents,
            'amount_cents', NEW.amount_cents),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_goods_receipt_line_update
AFTER UPDATE ON goods_receipt_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'goods_receipt_line', NEW.receipt_line_id,
        'Update',
        json_object(
            'receipt_line_id', OLD.receipt_line_id,
            'receipt_id', OLD.receipt_id,
            'po_line_id', OLD.po_line_id,
            'quantity', OLD.quantity,
            'unit_cost_hundredth_cents', OLD.unit_cost_hundredth_cents,
            'amount_cents', OLD.amount_cents),
        json_object(
            'receipt_line_id', NEW.receipt_line_id,
            'receipt_id', NEW.receipt_id,
            'po_line_id', NEW.po_line_id,
            'quantity', NEW.quantity,
            'unit_cost_hundredth_cents', NEW.unit_cost_hundredth_cents,
            'amount_cents', NEW.amount_cents),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_goods_receipt_line_delete
AFTER DELETE ON goods_receipt_line
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'goods_receipt_line', OLD.receipt_line_id,
        'Delete',
        json_object(
            'receipt_line_id', OLD.receipt_line_id,
            'receipt_id', OLD.receipt_id,
            'po_line_id', OLD.po_line_id,
            'quantity', OLD.quantity,
            'unit_cost_hundredth_cents', OLD.unit_cost_hundredth_cents,
            'amount_cents', OLD.amount_cents),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

-- Audit triggers for form_1099_threshold (owner 12/02 07:15).
CREATE TRIGGER audit_form_1099_threshold_insert
AFTER INSERT ON form_1099_threshold
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'form_1099_threshold', NEW.tax_year,
        'Insert',
        NULL,
        json_object(
            'tax_year', NEW.tax_year,
            'threshold_cents', NEW.threshold_cents,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_form_1099_threshold_update
AFTER UPDATE ON form_1099_threshold
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'form_1099_threshold', NEW.tax_year,
        'Update',
        json_object(
            'tax_year', OLD.tax_year,
            'threshold_cents', OLD.threshold_cents,
            'row_version', OLD.row_version),
        json_object(
            'tax_year', NEW.tax_year,
            'threshold_cents', NEW.threshold_cents,
            'row_version', NEW.row_version),
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;

CREATE TRIGGER audit_form_1099_threshold_delete
AFTER DELETE ON form_1099_threshold
BEGIN
    INSERT INTO audit_log (user_id, table_name, record_id, action, old_value, new_value,
                           software_version_tag, terminal_id, origin, agent_run_id)
    SELECT ctx.user_id, 'form_1099_threshold', OLD.tax_year,
        'Delete',
        json_object(
            'tax_year', OLD.tax_year,
            'threshold_cents', OLD.threshold_cents,
            'row_version', OLD.row_version),
        NULL,
        ctx.software_version_tag, ctx.terminal_id, ctx.origin, ctx.agent_run_id
    FROM (SELECT 1) LEFT JOIN audit_context AS ctx ON ctx.id = 1;
END;
