# Services-only boundary: map of what exists (Part A of build prompt B1)

Written 2026-12-03 on branch `phase6/services-boundary`, from `main` `fc95fe2`. Read-only survey: nothing in `modules/` was
changed for this map. Plan: owner decisions entry 2026-12-03 18:05 (Strata_Teams\docs\owner_decisions_2026-11-22.md).
"Tests pass" means the full suite (`python -m pytest -q -n 4`, own basetemp) was green on this commit, before Part B
(7296 passed, 2 skipped). The baseline files in `migrations/` are the merged 2.9 schema.

## 1. Every module under modules/services/

`authorize` column: how many calls the file makes to `authorize`, `check_approval_limit` or `deny` (a count, not a
promise that every public function is covered). `write` = opens `tx.write_transaction`.

| Module | What it saves | authorize? | Tests (merged 2.9 schema) |
|---|---|---|---|
| `accounts.py` | chart of accounts: create, edit, deactivate | yes (10) | pass: test_accounts_service |
| `addons.py` | add-on registry: turn on and off, versions | yes (3) | pass: test_addons, test_addon_* |
| `approvals.py` | approval policies, steps, requests, actions, cancel on edit | yes (11) | pass: test_approvals |
| `auth.py` | first Master, login, throttling, password change, Master recovery | no: pre-sign-in by design (`require_master` for the Master-only calls); rule 13 | pass: test_auth |
| `authz.py` | nothing (the permission check; writes only `access_event` on a denial) | is the check | pass: test_authz, test_authz_multi_role |
| `backup_codes.py` | personal backup codes (master file) | no `authorize`; checks the session as Admin or Master itself (`issue_set_for`), recovery is pre-sign-in | pass (test_auth, test_users_access) |
| `bank_accounts.py` | bank routing and account numbers (decision C4) | yes (2) | pass: test_bank_accounts |
| `chart_templates.py` | nothing (reads templates and CSV) | n/a | pass: test_chart_templates |
| `clock.py`, `csv_table.py`, `money.py`, `paths.py`, `storage.py`, `logging_setup.py`, `errors.py` | nothing (helpers; `errors.DeferredDenialError.log_denial` writes one `access_event`) | n/a | pass |
| `companies.py` | create, archive, restore, export a company; opens a company (the only way to get a context) | yes (1, `company.create`); the others use `auth.require_master` / session | pass: test_companies via first-run and new-company tests |
| `company_settings.py` | company settings and the Controls page | yes (6) | pass: test_company_settings |
| `contacts.py` | customers, vendors, employees and their codes | yes (9) | pass: test_contacts* |
| `context.py` | nothing (`ServiceContext`, `as_agent`) | n/a | pass |
| `custom_fields.py` | custom field definitions and values | yes (7) | pass: test_custom_fields |
| `hooks.py` | nothing (hook events for add-ons) | n/a | pass |
| `installation_keys.py` | replacing the lost installation key (master and every company) | no `authorize`: `auth.require_master` on the session | pass |
| `key_store.py`, `key_wrap.py`, `keys.py` | local key store, wrapping, key provider (files and the master, no company table) | n/a | pass: test_key_store |
| `ledger.py` | journal entries: draft, edit, delete draft, post, reverse, void, document entries | yes (10) | pass: test_ledger_* (11 files) |
| `ledger_chain.py` | nothing (canonical form, seal, verify math) | n/a | pass |
| `ledger_keys.py` | rotate the chain key, new key epoch (master and company) | no `authorize`: `auth.require_master` | pass |
| `ledger_verify.py` | verification checkpoints, key-lost checkpoints | yes (2); `verify_ledger` needs `ledger.verify` | pass: test_ledger_verify |
| `passwords.py` | nothing (scrypt hashing) | n/a | pass: test_passwords |
| `payments.py` | payment and credit allocation, release | yes (5) | pass: test_payments |
| `periods.py` | fiscal years and periods: create, close, reopen, checklist | yes (11) | pass: test_periods |
| `permissions.py` | nothing (the registry) | n/a | pass: test_permissions_registry |
| `role_templates.py` | starter roles seeded at company creation | n/a (called from `create_company`) | pass: test_role_templates |
| `sequences.py` | voucher, invoice and credit memo numbers (inside the caller's transaction) | n/a (the caller authorized) | pass: test_sequences |
| `time_entries.py` | time entries with wages | yes (3) | pass |
| `tx.py` | nothing of its own (`write_transaction`, `read_connection`, `open_assistant_connection`, the audit stamp) | n/a | pass: test_assistant_connection and others |
| `users.py` | users, access rows, roles per company, project scope | yes (7) | pass: test_users_access |

Not under `modules/services/` at all, so no service exists for it: bills, vendor credits, invoices, credit memos
(only the document-entry helper in `ledger`), purchase orders, receipts and delivery tickets, inventory, projects and
jobs, estimates, pay applications, bank lines and bank rules, imports and staging, Capture inbox, Playbook, reports,
AI settings, waivers, sub draws, vendor documents. The baseline already has tables for several of these
(`bank_statement_line`, `bank_rule`, `capture_message`, `capture_draft`, `ai_setting`, `agent_run`, `ai_usage`,
`import_*`), with their Agent guards, but no service writes them.

## 2. Writes to the database outside a service (modules/, UI, app)

Searched `modules/` (not `services/`, not `database.py`), `app_strata.pyw` and `modules/ai/` for connections, `INSERT`,
`UPDATE`, `DELETE`, DDL, `commit` and `executescript`. `modules/ai/` has none.

| Where | What | Kind |
|---|---|---|
| `modules/views_first_run.py:170` | `database.ensure_master_database(path)`: builds or upgrades `system_master.db` | write (schema runner), first run only |
| `app_strata.pyw:109`, `:121-125`, `:357` | `initialize_master_database` and `initialize_company_database` (the same runners) when the app starts and when a file is chosen | write (schema runner) |
| `app_strata.pyw:162` | `sqlite3.connect(self.master_db_path)` and a `SELECT` from `company_registry` for the launcher list | read, no permission check, before login; on `CONNECT_ALLOW_LIST` |
| `modules/views_new_user.py:16-20` | `database.get_readonly_connection(master)` for the staff picker, before login | read; on `VIEW_CONNECTION_ALLOW_LIST` |

No screen runs `INSERT`, `UPDATE` or `DELETE`. `views_payroll`, `views_registry`, `views_new_company`, `views_new_user`
and `views_first_run` all save through services. `scripts/` and `tools/` open connections by design (CLAUDE.md rule 11).
`modules/database.py` is not a service: it runs the baseline, the hash guard and the add-on migration runner.
Inside `modules/services/` no function runs `CREATE`, `DROP` or `ALTER` (none found), which Part B turns into a static rule.

## 3. The assistant's stand-ins (modules/ai/) and the real service each needs

On `main` the stand-ins are the permission codes the cards and menu check and the in-memory ports they call.

| Stand-in | Where | What it stands for | The real service it needs |
|---|---|---|---|
| `import.run` for the bank-line card | `cards.py:110` ("Apply change", `change_bank_line`) | editing or deleting an imported bank line | a bank-import service: edit and delete a `bank_statement_line` as the person, from an approved `change_json` request. New code `bank.import_edit` (Part B). |
| `import.run` for the Capture inbox | `cards.py:90` and `:99` (`send_to_capture_inbox`) | sending a file or note to the Capture inbox | a Capture inbox service on `capture_message` and `capture_draft`. Same code (Part B). |
| `ai.use` for Playbook | `menu.py:168` (`read_playbook_page`) | reading published Playbook pages | a Playbook read service. New code `playbook.view` (Part B). |
| `bill.create` for a draft bill | `cards.py:83` (`save_draft_bill`) | saving a draft bill | a bill service (none). `bill.create` is the correct code here and stays. |
| `bill.create` for waivers and sub draws | not on `main`: wave 1 cards are on `ai/step7-wave1` (`propose_waiver`, `propose_sub_draw`) | saving a lien waiver or a sub draw | waiver and sub-draw services (none). New code `waiver.save` (Part B). |
| `vendor.manage` for a vendor | `cards.py:96` (`save_vendor`) | creating a vendor | `contacts.create_contact(is_vendor=True)` exists. `vendor.manage` is the right code and stays. |
| `vendor.manage` for vendor documents | not on `main`: `propose_vendor_document` is on `ai/step7-wave1` | saving an insurance certificate, licence or W-9 | a vendor-document service (none). New code `vendor_document.save` (Part B). |
| `receiving.jobsite` for Confirm receipt | `cards.py:88` (`confirm_receipt`) | confirming a delivery ticket | a receiving service (none). Code is right. |
| `RULES` marker (no code) for Save rule | `cards.py:74`, `:103` (`save_rule`) | creating a bank rule | a bank-rule service on `bank_rule` (none). New code `bank.rule_create` (Part B). |
| `InMemoryMoneyAccess` | `menu_ports.py:122` | the report contract's `money.view` | the permission itself (Part B), read through `authz.is_allowed`; the port stays until the app is wired. |
| menu ports: `InMemoryRead`, `InMemoryHelp`, `InMemoryPlaybook`, report list, jobs, bills, invoices, POs, documents, uncleared payments, unmatched bank lines | `menu_ports.py` | the 15 menu items | read services for each (section 4). Real now: `PeriodsService` (periods) and `CustomersService` (contacts, no balances). |
| the stand-in books | `menu_ports.py:168` `demo_ports`, `tools/ai_chat_smoke.py` | a made-up company for tests and the offline smoke tool | real read services over the ledger, bills, invoices, POs and jobs |
| `ai_ports` settings, Codex approval, usage rows | `ports.py` (several "Stand-in only") | AI settings, the Codex approval and its audit-logged clear, `ai_usage` | an AI settings service on `ai_setting` and `ai_usage` (tables exist, no service) |

## 4. The B2 and B3 lists (plan entry 2026-12-03 18:05)

Exists / partly / not.

### B2: posting and approvals as the person

| Item | Status | Notes |
|---|---|---|
| Six auto-post checks inside the posting service, no dollar limit when approvals are off | not exist | `ledger.post_journal_entry` exists (the posting service); no `auto_post` code, setting or check anywhere in `modules/services/`. `agent_writer`, the +1 `entry_number_sequence` guard and `as_agent` exist. |
| Assistant-started import stops at review; the person's accept runs as that person | not exist | no import service. Baseline: `import_batch`, `staged_*` with review-only Agent guards; `import.run` and `import.approve` codes; `Import batch` is an approval document type. |
| Approved bank-line change applied by the approving person from `change_json` | not exist | baseline has `change_json` on the approval request (CHECK requires it for `bank_statement_line`); no service writes or applies it. |
| Delivery-ticket confirm runs as the person | not exist | no receiving or delivery service; `receiving.jobsite` and `receiving.stock` codes only. |
| Editing a draft whose request is Approved forces a cancel | partly | done for journal entries (`ledger.update_entry`, `approvals.cancel_in_transaction`, R21). Bills and the other document types have no service. |
| Codex approval clear through the AI settings service, audit-logged | not exist | `ai_setting` table and its audit triggers exist; the only code is the stand-in port in `modules/ai/ports.py`. |

### B3: the services behind the cards and the menu

| Item | Status | Notes |
|---|---|---|
| Card service: bill draft | not exist | no bill service |
| Card service: receipt | not exist | no receiving service |
| Card service: Capture inbox | not exist | tables exist, no service |
| Card service: bank rule | not exist | `bank_rule` table exists, no service |
| Card service: bank-import edit | not exist | `bank_statement_line` exists, no service |
| Card service: Save vendor | partly | `contacts.create_contact(is_vendor=True)` and `find_duplicates` exist; the card still needs a thin entry that takes the card's fields (never a tax ID) |
| Card services: waiver, sub draw, vendor document | not exist | wave 1 is on `ai/step7-wave1`, against stand-in books |
| Bill's open amount by job | not exist | no bill service; `payments.open_item` handles one item from a connection |
| Chat menu read services | partly | real: `periods.list_periods` and `close_checks`, `contacts.list_customers` (no search, no balances), `ledger.get_entry` and `list_entries`. Missing: help text, reports, vendors, jobs, open bills and invoices, POs, documents, uncleared payments, unmatched bank lines, Playbook |
| Payroll totals from the ledger under `report.financial` | not exist | no report service; `ledger.list_entries` is the only ledger read |
| Masking long digit runs in bank-line text sent to the model | not exist in services | `modules/ai/banklines.py` has pattern masks for card digits and mixed letter-digit runs on the AI side; no service-side mask |
| Menu injection rules | not exist in services | the AI side holds its own rules (`menu.py`, `chat.py`); nothing in a service |

## 5. Notes for the step that wires the assistant to the app

- `modules/ai/gate.assigned_jobs_only` limits a person only when they hold `project.view` but not for every job. A person
  whose roles are all Assigned and who holds no `project.view` is not limited there. `authz.job_scope(context)` (Part B)
  limits anyone whose roles are all Assigned; the wiring step should make `gate.assigned_jobs_only` and the menu's
  "only their jobs" lists call it. B1 does not change `modules/ai/` beyond the permission strings.
- `InMemoryMoneyAccess` (`menu_ports.py`) stays until wiring; the real answer is `authz.is_allowed(context, "money.view")`
  read for the person the assistant runs as (`money.view` is on `AGENT_ALLOWED`, so an Agent context can ask).
- `tools/hand_check_step4.py` and `hand_check_step6.py` still grant `import.run` in their sample role; that code still
  exists for imports into staging, so they were left alone.
- The wave 1 cards (waiver, sub draw, vendor document) live on `ai/step7-wave1`. When that branch merges, its stand-ins
  move to `waiver.save` and `vendor_document.save` (registered by B1) in the same way the cards on `main` moved.

## 6. B2 built (build prompt B2, branch `phase6/services-b2` from `c45e1ba`)

Plan: owner decisions entries 12/01 20:40, 12/02 14:40, 12/03 03:05, 18:05, 20:00 (open item 7), 23:40 and 23:55.
Tests: `tests/test_services_b2.py`.

| Item | Where | Notes |
|---|---|---|
| Agent write connection allow-list | `modules/database.py` (`_refuse_ddl_authorizer`, `AGENT_WRITE_*`) | ATTACH and DETACH refused; only the read-only connection's PRAGMA lists (without `schema_version`), names compared without case, no PRAGMA that sets a value; no write naming `sqlite_sequence` or the schema tables; `load_extension` refused. A full-suite probe found no PRAGMA the app runs on that connection after it opens. |
| Six auto-post checks inside the posting service | `ledger.auto_post_entry`, `auto_post_refusal`, `assistant_review_list`; `authz.authorize(..., agent_auto_post=True)` | Agent context only; the person's own roles must hold `je.post`. A refusal raises `AutoPostRefusedError`; the entry stays a draft and the review list names why. An enabled add-on refuses too (add-ons never run for the assistant, HA1). |
| Import stops at review; accept as the person | new `modules/services/imports.py` | `stage_import` (staging only, 'In review'), `accept_import` (Human only, `import.approve`, approved_by the person). Bank statement files are not staged here. |
| Approved bank-line change applied by the approver | new `modules/services/bank_lines.py`; `approvals.approve(on_approved=...)`, `submit_in_transaction(change_json=...)` | `request_line_change` files {"old","new"}; `approve_line_change` (Human, `bank.import_edit`) applies it in the approval's own transaction; a line changed since is refused. |
| Delivery-ticket confirm as the person | new `modules/services/receiving.py` | `confirm_delivery_ticket`: Human, `receiving.jobsite` for the job; Job site goods receipt, received_by the person. No journal entry or PO status yet. |
| Edit of an approved draft cancels it | `ledger.update_entry` | Returns `{'approval_cancelled', 'message'}`; `APPROVAL_CANCELLED_BY_EDIT` holds the sentences. |
| Codex approval clear | new `modules/services/ai_settings.py`; `ServiceContext.as_system_for_fail_safe` | Clears `ai_setting.warning_acknowledged_by/_at` (stand-in for the Codex tick until the schema lane's columns), audit-logged; from the assistant's run it is written with origin System, the person and the run id. |
| `CLAUDE.md` section 0 bullet | `CLAUDE.md` line 31 | "An agent-origin entry that does not auto-post (above) needs one person's OK ..." |
