# Phase 3 page-to-action map, section B (repo copy)

**Change note 2026-12-05 (placements; owner 12/05 12:50).** Section B changed as follows: 18 permission code
corrections and 13 single-code fixes; 21 list exports and prints moved to the page's view code;
2 capture codes; 1 row split (`bank_account.details` into `details_get` and `details_set`);
1 row replaced (`company.backup_all` on company-group.html is `backup.run` on the group file; the Master-only
`company.backup_all` stays on console-backups.html); 3 rows added (`period.reopen` and `period.unlock_area` on
period-lock.html, `job.update` on jobs.html); 42 rows marked as links to a later area. New tables: Non-product pages
that carry rows, API-layer actions, Placements (the page and action moves). Open until the company group merge: `report.consolidated`
(`company.group_overview`), `user.revoke_access` (replaces `user.deny_access`), the per-company launcher. The repo copy is the source of
truth; the converter reads it.


Copied on 2026-12-05 from section B of `C:\Users\marka\Strata_Teams\docs\phase3_page_action_map_2026-12-03.md` (lines 184-1718 of that file; sections A and C-H stay in the planning folder). **This repo copy is now the source of truth** for `scripts/convert_page_map.py` and `modules/api/planned_actions.py` (owner v319, item 4); edit it here and keep the planning copy in step. `STRATALEDGER_PAGE_MAP` overrides the path.

## B. Actions per product page

Rows are grouped by wave. A page named in two waves in the plan (for example `capture-inbox.html`: manual capture in 3, AI in 9) is listed once in its first wave.

**Placement rules (2026-12-05, owner 12/05 12:50).** An action belongs to its area's sub-phase (`AREA_SUB_PHASE` in
scripts/convert_page_map.py), not to the earliest page that shows a button for it. A row marked `(link, hidden until X)`
is a button on an earlier page for a later area's action: it is a link that opens the owning page with details
prefilled, hidden until that area is live, and it never calls the action (owner answer 1). A list export or print
uses the page's own view code, with money columns hidden without `money.view`; `report.export` stays on report pages
only (owner answer 5). `capture.confirm` and `capture.attach_to` take the target document's create code and are
refused for the assistant (owner answer 4). A permission is one code or one of `-`, `signed_in`, `own`, `master`,
`per_document`.

### Wave 0 Foundation

#### companies.html: Company launcher
_Known issue: launcher shows archived companies; "Open Existing Ledger File" cannot work._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `company.list` | signed_in | companies.list_companies (archived hidden by flag) | exists | companies.html:12:119 |
| `company.open` | signed_in | companies.open_company; the per-company grant is checked in open_company | exists | companies.html:12:200 |
| `company.create` | company.create | companies.create_company (today: require_master only); a new group file is Master-only, checked in the service (owner 12/03 answer 9) | partly exists | companies.html:12:493 |

#### first-run.html: First-run: create Master and first company
_Recovery code Download/Copy comes from the same create call._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `session.first_run_master` | - | auth.create_first_master, auth.master_setup_state | exists | first-run.html:4:4112 |
| `company.creation_options` | signed_in | companies.creation_options | exists | first-run.html:4:6026 |
| `company.create` | company.create | companies.create_company (today: require_master only); a new group file is Master-only, checked in the service (owner 12/03 answer 9) | partly exists | first-run.html:4:6949 |

#### login.html: Sign in

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `session.signin` | - | auth.login | exists | login.html:4:1111 |
| `session.recover_master` | - | auth.recover_master | exists | login.html:4:2670 |

#### new-company.html: New company

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `company.creation_options` | signed_in | companies.creation_options | exists | new-company.html:28:385 |
| `company.create` | company.create | companies.create_company (today: require_master only); a new group file is Master-only, checked in the service (owner 12/03 answer 9) | partly exists | new-company.html:28:10830 |
| `company.create_sample` (link, hidden until 3.9) | company.create | NEW sample_company.build (owner 12/03 item 3) | missing | cg-r35.js:68:3; no page opens it yet |

#### profile.html: My profile (password, recovery code, backup codes)
_Change Master password has no screen; this page is the planned home (CLAUDE.md known issue)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `session.profile_get` | own | users.own_profile | exists | profile.html:12:204 |
| `session.profile_save` | own | users.update_own_profile | exists | profile.html:12:1983 |
| `session.change_password` | own | auth.change_password | exists | profile.html:12:3747 |
| `session.change_master_password` | master | auth.change_master_password | exists | profile.html:12:3747 |
| `session.issue_recovery_code` | master | auth.issue_recovery_code | exists | profile.html:12:3079 |
| `session.backup_codes` | own | backup_codes.issue_own_set / status | exists | profile.html:12:12130 |
| `session.preferences_save` (link, hidden until 3.2) | own | NEW users.save_preferences (theme, density, email choices) | missing | profile.html:12:5169; no page opens it yet |
| `session.signout` | - | API layer drops the session (no auth function) | partly exists | profile.html:12:389 |

### Wave 1 Setup and records

#### approvers.html: Approvers

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `approver.list` | company.settings | approvals.request_state reads one record; NEW approvals.list_policies | partly exists | approvers.html:18:32 |
| `approver.save_policy` | company.roles.manage | approvals.create_policy | exists | approvers.html:18:25682 |
| `approver.toggle_policy` | company.roles.manage | approvals.deactivate_policy (reactivate missing) | partly exists | approvers.html:18:124 |
| `approver.set_limit` | company.roles.manage | approvals.set_approval_limit | exists | pages/approvers.js:157:70 |
| `approval.export` | per_document | NEW exports.render_table | missing | approvers.html:18:1835 |

#### audit-log.html: Audit log

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `audit.list` | audit.view | NEW audit.list_events (written by triggers; nothing reads it) | missing | audit-log.html:17:113 |
| `audit.export` | audit.view | NEW exports.render_table; export follows the page's view code (owner answer 5) | missing | audit-log.html:17:250 |

#### backups.html: Company backups

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `backup.list` | company.backup | NEW backups.list_backups | missing | backups.html:14:110 |
| `backup.run` | company.backup | NEW backups.run_backup | missing | backups.html:14:1780 |
| `backup.export_all` | company.backup | companies.export_company (Master only) | partly exists | backups.html:14:2033 |
| `backup.test_restore` | company.backup | NEW backups.test_restore | missing | backups.html:14:2111 |
| `backup.restore` | company.restore (sensitive) | NEW backups.restore_backup | missing | backups.html:14:185 |
| `backup.settings_save` | company.backup | NEW backups.save_schedule | missing | backups.html:14:933 |

#### chart-of-accounts.html: Chart of accounts

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `account.list` | ledger.view | accounts.list_accounts (balances missing) | partly exists | chart-of-accounts.html:34:32 |
| `account.create` | account.manage | accounts.create_account (+ suggest_account_number) | exists | chart-of-accounts.html:34:337 |
| `account.update` | account.manage | accounts.rename_account / renumber_account / set_normal_balance / set_postable | exists | chart-of-accounts.html:34:1356 |
| `account.deactivate` | account.manage | accounts.deactivate_account / reactivate_account | exists | pages/owner-account-status.js:15:28 |
| `account.import_csv` | account.manage | chart_templates.parse_chart + validate_chart; NEW accounts.import_chart | partly exists | chart-of-accounts.html:34:194 |
| `account.export` | ledger.view | NEW exports.render_table | missing | chart-of-accounts.html:45:2075 |

#### company-group.html: Company group overview
_Needs consolidation (planned, not built)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `company.group_overview` | ledger.view | NEW consolidation.group_summary (consolidation is planned, not built) | missing | company-group.html:12:207 |
| `backup.run` | company.backup | NEW backups.run_backup, on the group file (after the company group merge) | missing | company-group.html:12:477 |

#### company.html: Company details

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `settings.get` | company.settings | company_settings.get_settings | exists | company.html:31:75 |
| `settings.save` | company.settings | company_settings.update_setting | exists | company.html:31:329 |
| `settings.signer_save` | company.settings | NEW company_settings.save_signer | missing | company.html:31:4210 |

#### connections.html: Connections (email, keys, feeds)
_Holds the AI key rows; their wiring is wave 9._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `connection.list` | company.settings | NEW connections.list_connections | missing | connections.html:27:32 |
| `connection.connect` | company.settings | NEW connections.connect (email, bank feeds, Gusto, Ramp) | missing | connections.html:27:6347 |
| `connection.disconnect` | company.settings | NEW connections.disconnect | missing | connections.html:27:2123 |
| `connection.test_key` | ai.settings | ai.ports.AiSettings (in-memory stand-in); NEW ai_settings service | partly exists | connections.html:27:1875 |
| `connection.save` | company.settings | NEW connections.save | missing | connections.html:37:645 |

#### console-backups.html: All-company backups
_Master console; Master-only._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `backup.settings_save` | company.backup | NEW backups.save_schedule | missing | console-backups.html:12:349 |
| `company.backup_all` | master | NEW backups.run_all; Master only (all companies) | missing | console-backups.html:12:528 |

#### csv-import.html: Import hub (ten import types)
_Imports stop at review (B2)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `import.types` | import.run | NEW imports.list_types | missing | csv-import.html:12:601 |
| `import.template` | import.run | NEW imports.template_file | missing | csv-import.html:12:1685 |
| `import.preview` | import.run | csv_table.parse_table + NEW imports.stage_rows | partly exists | csv-import.html:12:523 |

#### customer-detail.html: Customer
_"Customer Details" card also on invoice and receive payment (owner 12/03)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `customer.get` | ar.view | NEW contacts.get_contact (customer card + balances) | missing | pages/customer-detail.js:48:111 |
| `customer.note_add` | customer.manage | NEW contacts.add_note | missing | customer-detail.html:12:1157 |
| `customer.update` | customer.manage | contacts.update_contact | exists | customer-detail.html:24:2631 |
| `invoice.save_draft` (link, hidden until 3.6) | invoice.create | NEW invoices.save_draft | missing | customer-detail.html:24:221; opens invoice.html |

#### customer-intake.html: New customer

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `customer.create` | customer.manage | contacts.create_contact (is_customer=True) | exists | customer-intake.html:25:7391 |
| `customer.update` | customer.manage | contacts.update_contact | exists | customer-intake.html:25:535 |
| `customer.find_duplicates` | customer.manage | contacts.find_duplicates | exists | pages/customer-intake-duplicates.js:19:67 |
| `customer.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | customer-intake.html:25:424 |

#### customers.html: Customers

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `customer.list` | ar.view | contacts.list_customers (no balance, no filters) | partly exists | customers.html:12:199 |
| `customer.create` | customer.manage | contacts.create_contact (is_customer=True) | exists | customers.html (built by script; no label text found) |
| `customer.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | customers.html:12:321 |
| `customer.export` | ar.view | NEW exports.render_table | missing | customers.html:12:1855 |
| `customer.print_statements` (link, hidden until 3.6) | ar.view | NEW statements.build_batch + documents.render_pdf | missing | customers.html:12:3148; opens statement.html |
| `invoice.save_draft` (link, hidden until 3.6) | invoice.create | NEW invoices.save_draft | missing | customers.html:12:4345; opens invoice.html |
| `receipt.record` (link, hidden until 3.6) | payment.receive | NEW receipts.record_payment (payments.allocate allocates) | partly exists | customers.html:12:4759; opens receive-payment.html |
| `estimate.create` (link, hidden until 3.12b) | estimate.create | NEW estimates.create_estimate / request_estimate | missing | customers.html:12:4889; opens estimate-new.html |

#### dimensions.html: Dimensions

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `dimension.list` | ledger.view | NEW dimensions.list_dimensions | missing | dimensions.html:67:406 |
| `dimension.save` | company.settings | NEW dimensions.save_dimension / save_value | missing | dimensions.html:67:694 |
| `dimension.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | dimensions.html:15:89 |

#### erp-settings.html: ERP settings

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `settings.get` | company.settings | company_settings.get_settings | exists | erp-settings.html:27:75 |
| `settings.save` | company.settings | company_settings.update_setting | exists | erp-settings.html:27:318 |
| `settings.rate_card_save` | company.settings | NEW rate_cards.save | missing | erp-settings.html:27:12625 |

#### import-wizard.html: Import wizard
_Imports stop at review (B2)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `import.types` | import.run | NEW imports.list_types | missing | import-wizard.html:12:606 |
| `import.template` | import.run | NEW imports.template_file | missing | import-wizard.html:12:1281 |
| `import.preview` | import.run | csv_table.parse_table + NEW imports.stage_rows | partly exists | import-wizard.html:12:528 |
| `import.review` | import.approve (sensitive) | NEW imports.approve_batch (B2: imports stop at review) | missing | import-wizard.html:12:332 |
| `import.errors_file` | import.run | NEW imports.error_list_file | missing | import-wizard.html:12:2630 |

#### inventory-item.html: Inventory item

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `item.get` | inventory.view | NEW inventory.get_item (ledger, locations) | missing | inventory-item.html:66:1107 |
| `item.adjust` | inventory.adjust | NEW inventory.adjust_quantity (posts via ledger) | missing | inventory-item.html:66:1950 |
| `item.count` | inventory.count | NEW inventory.record_count | missing | inventory-item.html:66:2070 |
| `item.transfer` | inventory.adjust | NEW inventory.transfer_between_locations | missing | inventory-item.html:66:1770 |
| `item.receive` | receiving.stock | NEW deliveries.receive | missing | inventory-item.html:66:1339 |
| `item.pull` | inventory.pull | NEW pull_tickets.create_ticket | missing | inventory-item.html:66:1411 |
| `item.create_po` | po.create | NEW purchase_orders.create_from_shortage | missing | inventory-item.html:66:2146 |
| `item.labels` | inventory.view | NEW documents.render_labels | missing | inventory-item.html:66:2254 |
| `item.export_ledger` | inventory.view | NEW exports.render_table | missing | inventory-item.html:66:2337 |
| `item.attach` | inventory.adjust | NEW attachments.add | missing | inventory-item.html:66:4055 |

#### inventory.html: Inventory items
_Item master in wave 1 (plan: items and units); receiving and pulls belong to wave 3._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `item.list` | inventory.view | NEW inventory.list_items | missing | inventory.html:51:32 |
| `item.save` | inventory.adjust | NEW inventory.save_item | missing | inventory.html:36:3797 |
| `item.import` | import.run | NEW imports.stage_rows | partly exists | inventory.html:51:214 |
| `item.material_code_save` | inventory.adjust | NEW inventory.save_material_code | missing | inventory.html:51:464 |
| `item.create_po` (link, hidden until 3.11) | po.create | NEW purchase_orders.create_from_shortage | missing | inventory.html:51:3033; opens inventory-item.html |
| `item.receive` (link, hidden until 3.11) | receiving.stock | NEW deliveries.receive | missing | inventory.html:51:4615; opens inventory-item.html |
| `item.pull` (link, hidden until 3.11) | inventory.pull | NEW pull_tickets.create_ticket | missing | inventory.html:51:4683; opens inventory-item.html |

#### lists.html: Lists (hub of payment terms, units, tax rates)
_Hub of links._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `settings.index` | - | session.capabilities only (hub page) | partly exists | lists.html:23:32 |

#### payment-terms.html: Payment terms
_Falls back to Due on receipt (owner 12/03)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `payment_term.list` | company.settings | NEW payment_terms.list_terms | missing | payment-terms.html:27:32 |
| `payment_term.save` | company.settings | NEW payment_terms.save_term | missing | payment-terms.html:39:1297 |
| `payment_term.set_default` | company.settings | NEW payment_terms.set_default (falls back to Due on receipt) | missing | payment-terms.html:27:580 |

#### settings-index.html: All settings (hub)
_Hub of links._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `settings.index` | - | session.capabilities only (hub page) | partly exists | settings-index.html:16:76 |

#### settings.html: Company controls
_Every Control is a setting with a permissive default (rule 0); only document approvals have a setter today._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `settings.controls_get` | company.settings | company_settings.get_document_approvals (other Controls toggles have no reader yet) | partly exists | settings.html:27:75 |
| `settings.control_set` | company.settings | company_settings.set_document_approval (approvals only; separation, locks, tolerances have no setter) | partly exists | settings.html:27:350 |
| `approver.list` | company.settings | approvals.request_state reads one record; NEW approvals.list_policies | partly exists | settings.html:27:75 |

#### system-accounts.html: System accounts
_Locked pair is 1110 and 2010 in the repo templates (decisions file, planning reading)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `settings.system_accounts_get` | company.settings | company_settings.get_system_accounts | exists | system-accounts.html:27:75 |
| `settings.system_account_set` | company.settings | company_settings.set_system_account | exists | system-accounts.html:27:311 |

#### tax-rates.html: Tax rates

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `tax_rate.list` | company.settings | NEW tax_rates.list_rates | missing | tax-rates.html:27:32 |
| `tax_rate.save` | company.settings | NEW tax_rates.save_rate | missing | tax-rates.html:27:263 |
| `tax_rate.schedule` | company.settings | NEW tax_rates.schedule_change | missing | tax-rates.html:27:906 |
| `tax_rate.close` | company.settings | NEW tax_rates.close_rate | missing | tax-rates.html:38:2983 |

#### units.html: Units
_Add-only in the mockup; the owner rule is an editable list (11/24)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `unit.list` | company.settings | NEW units.list_units | missing | units.html:27:32 |
| `unit.add` | company.settings | NEW units.save_unit (owner: editable list, 11/24) | missing | units.html:27:1296 |

#### users.html: Users and roles
_Today users.* is Master-only; the page needs company.users.manage._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `user.list` | company.users.manage | NEW users.list_users (no list function) | missing | users.html:21:32 |
| `user.create` | company.users.manage | users.create_user (today: require_master only) | partly exists | users.html:21:275 |
| `user.deactivate` | company.users.manage | users.deactivate_user (today: require_master only) | partly exists | users.html:21:731 |
| `user.reset_password` | user.reset_password | users.reset_password | exists | users.html:21:40011 |
| `user.grant_access` | company.users.manage | users.grant_access | exists | users.html:21:2232 |
| `user.set_role` | company.users.manage | users.set_role | exists | users.html:12:349 |
| `user.deny_access` | company.users.manage | users.deny_access | exists | users.html:21:39741 |
| `user.role_list` | company.roles.manage | NEW roles.list_roles (role_templates seeds only) | missing | users.html:12:349 |
| `user.role_save` | company.roles.manage | NEW roles.save_role (roles an Admin creates get capture.draft) | missing | users.html:21:40627 |
| `user.email_connect` | company.settings | NEW connections.connect_email | missing | users.html:21:41051 |
| `user.print` | company.users.manage | NEW documents.render_pdf | missing | users.html:21:40726 |

#### vendor-detail.html: Vendor

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `vendor.get` | ap.view | NEW contacts.get_contact (vendor card + open bills) | missing | vendor-detail.html:33:137 |
| `vendor.update` | vendor.manage | contacts.update_contact | exists | vendor-detail.html:33:4076 |
| `vendor.bank_payee_change` | view.bank_details (sensitive) | NEW contacts.set_bank_payee (design: bank_payee_id, no bank numbers stored) | missing | vendor-detail.html:33:4158 |
| `vendor.certificate_add` | vendor_document.save | NEW vendor_documents.add (insurance, W-9, lien waiver terms) | missing | vendor-detail.html:33:968 |
| `vendor.certificate_verify` | vendor_document.save | NEW vendor_documents.mark_verified | missing | vendor-detail.html:33:1346 |
| `vendor.request_refund` (link, hidden until 3.5) | payment.make | NEW vendor_refunds.request_refund | missing | vendor-detail.html:33:10031; opens vendor-refund.html |
| `pay_run.release_retainage` (link, hidden until 3.10b) | retainage.release | NEW retainage.release_vendor | missing | vendor-detail.html:33:8435; opens payapp-new.html |

#### vendor-new.html: New vendor

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `vendor.create` | vendor.manage | contacts.create_contact (is_vendor=True) | exists | vendor-new.html:25:8422 |
| `vendor.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | vendor-new.html:25:328 |
| `vendor.attach` | vendor.manage | NEW attachments.add | missing | vendor-new.html:25:5295 |

#### vendors.html: Vendors

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `vendor.list` | ap.view | NEW contacts.list_vendors (list_customers only) | missing | vendors.html:27:32 |
| `vendor.create` | vendor.manage | contacts.create_contact (is_vendor=True) | exists | vendors.html:27:350 |
| `vendor.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | vendors.html:27:209 |
| `vendor.export` | ap.view | NEW exports.render_table | missing | vendors.html:48:773 |
| `vendor.certificate_add` | vendor_document.save | NEW vendor_documents.add (insurance, W-9, lien waiver terms) | missing | vendors.html:27:668 |
| `vendor.request_refund` (link, hidden until 3.5) | payment.make | NEW vendor_refunds.request_refund | missing | vendors.html:48:21032; opens vendor-refund.html |
| `vendor.update` | vendor.manage | contacts.update_contact | exists | vendors.html:48:2160 |
| `pay_run.create_draft` (link, hidden until 3.5) | payment.make | NEW pay_runs.create_draft | missing | vendors.html:27:293; opens pay-run.html |

### Wave 2 General ledger

#### close.html: Close (checklist)

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `period.list` | period.view | periods.list_years + periods.list_periods | exists | close.html:27:32 |
| `period.close_checks` | period.view | periods.close_checks | exists | close.html:27:1220 |
| `period.close` | period.close | periods.close_period | exists | close.html:27:36 |
| `period.reopen` | period.reopen (sensitive) | periods.reopen_period | exists | close.html:27:4195 |
| `period.task_save` | period.close | NEW close_checklist.save_task / save_dependency / save_template | missing | close.html:62:709 |
| `period.task_done` | period.close | NEW close_checklist.mark_done | missing | close.html:27:508 |
| `period.unlock_area` | period.reopen (sensitive) | NEW periods.unlock_area_or_account (partial locks) | missing | close.html:27:867 |
| `period.check_mode_set` | company.settings | periods.set_close_check_mode | exists | pages/close.2.js:53:18 |

#### gl-detail.html: General ledger detail

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.gl_detail` | ledger.view | NEW reports.gl_detail | missing | gl-detail.html:34:32 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | gl-detail.html:34:335 |
| `report.print` | report.financial | NEW documents.render_pdf | missing | pages/gl-detail.js:136:99 |

#### intercompany.html: Intercompany
_Needs consolidation (planned)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `intercompany.list` | ledger.view | NEW intercompany.list_balances (company_entity; consolidation planned) | missing | intercompany.html:31:24 |
| `intercompany.post` | je.post | NEW intercompany.post_pair | missing | intercompany.html:31:333 |

#### je-new.html: Journal entry (new / posted view)
_Posted view is read-only with Reverse / Copy (plan wave 2)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `je.get` | ledger.view | ledger.get_entry | exists | je-new.html:72:32 |
| `je.save_draft` | je.create | ledger.create_entry / ledger.update_entry | exists | je-new.html:72:3454 |
| `je.submit` | je.create | ledger.submit_entry_for_approval | exists | ui/shell-main.js:117:59 (shared) |
| `je.post` | je.post | ledger.post_journal_entry | exists | je-new.html:72:357 |
| `je.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | je-new.html:72:196 |
| `je.print` | ledger.view | NEW documents.render_pdf | missing | je-new.html:72:3856 |

#### journal-entries.html: Journal entries

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `je.list` | ledger.view | ledger.list_entries (state filter only) | partly exists | journal-entries.html:27:217 |
| `je.get` | ledger.view | ledger.get_entry | exists | journal-entries.html:27:217 |
| `je.post` | je.post | ledger.post_journal_entry | exists | journal-entries.html:27:278 |
| `je.delete_draft` | je.create | ledger.delete_entry | exists | journal-entries.html:27:6760 |
| `je.send_back` | je.approve (sensitive) | approvals.reject | exists | journal-entries.html:27:11461 |
| `je.reverse` | je.reverse | ledger.reverse_entry | exists | journal-entries.html:27:1460 |
| `je.copy` | je.create | NEW ledger.copy_entry (get_entry + create_entry) | partly exists | journal-entries.html:27:8365 |
| `je.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | journal-entries.html:27:443 |
| `je.template_save` | je.create | NEW je_templates.save_template | missing | journal-entries.html:27:26598 |
| `je.download_file` | ledger.view | NEW attachments.get | missing | journal-entries.html:27:11691 |
| `je.save_draft` | je.create | ledger.create_entry / ledger.update_entry | exists | journal-entries.html:27:6649 |

#### opening-balances.html: Opening balances

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `opening_balance.get` | ledger.view | NEW opening_balances.get_status | missing | opening-balances.html:28:32 |
| `opening_balance.import_csv` | import.run | NEW opening_balances.stage_csv (trial balance, open invoices, open bills, jobs) | missing | opening-balances.html:28:3339 |
| `opening_balance.post` | je.post | NEW opening_balances.post (ledger.create_document_entry) | missing | opening-balances.html:28:26549 |

#### period-lock.html: Period lock
_Lock follows the role (12/02 23:15)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `period.list` | period.view | periods.list_years + periods.list_periods | exists | period-lock.html:20:32 |
| `period.lock_save` | period.lock (sensitive) | periods.set_books_closed_through (area and account locks missing) | partly exists | period-lock.html:20:2019 |
| `period.close` | period.close | periods.close_period | exists | period-lock.html:20:116 |
| `period.reopen` | period.reopen (sensitive) | periods.reopen_period | exists | close.html:27:4195 (also here from 3.4) |
| `period.unlock_area` | period.reopen (sensitive) | NEW periods.unlock_area_or_account (partial locks) | missing | close.html:27:867 (also here from 3.4) |

#### reclassify-transactions.html: Reclassify transactions
_One date rule (OD-71 / Area 10 Q21)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `reclass.preview` | ledger.view | NEW reclass.find_transactions (by account, job, date) | missing | reclassify-transactions.html:28:32 |
| `reclass.post` | je.reclassify (sensitive) | NEW reclass.post_reclass (OD-71 date rule; ledger.create_document_entry) | missing | reclassify-transactions.html:28:36 |

#### trial-balance.html: Trial balance

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.trial_balance` | report.financial | NEW reports.trial_balance | missing | trial-balance.html:34:32 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | trial-balance.html:34:347 |
| `report.print` | report.financial | NEW documents.render_pdf | missing | pages/trial-balance.js:67:99 |

### Wave 3 Payables

#### approvals.html: Approvals inbox
_Cross-wave: every document kind appears here; each kind wires with its own wave._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `approval.list` | per_document | NEW approvals.list_pending (request_state reads one record); the service resolves the code from the request's document type | partly exists | approvals.html:23:140 |
| `approval.approve` | per_document (sensitive) | approvals.approve; the service resolves the code from the request's document type | exists | approvals.html:23:272 |
| `approval.reject` | per_document (sensitive) | approvals.reject; the service resolves the code from the request's document type | exists | payflow.js:462:140 |
| `approval.export` | per_document | NEW exports.render_table | missing | approvals.html:23:1714 |

#### bill-detail.html: Bill detail
_Buttons are built by script, so locations are approximate._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `bill.get` | ap.view | NEW bills.get_bill (lines, match status, holds) | missing | bill-detail.html:18:303 |
| `bill.approve` | bill.approve (sensitive) | approvals.approve (generic) + NEW bills.on_approved | partly exists | payflow.js:223:137 |
| `bill.send_back` | bill.approve (sensitive) | approvals.reject (generic) + NEW bills.send_back | partly exists | payflow.js:462:140 |
| `bill.void` | bill.void | ledger.void_document_entry (generic) + NEW bills.void_bill | partly exists | payflow.js:239:27 |
| `bill.edit_posted` | bill.create | NEW bills.revise_posted (rule 8: reverse and repost under the same number) | missing | bill-detail.html:18:1732 |
| `bill.attach` | bill.create | NEW attachments.add | missing | payflow.js:504:108 |

#### bill-new.html: New bill (and vendor credit)
_?po= and ?vendor= prefill; tolerance on PO match._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `bill.get` | ap.view | NEW bills.get_bill (lines, match status, holds) | missing | bill-new.html:86:491 |
| `bill.save_draft` | bill.create | NEW bills.save_draft | missing | bill-new.html:106:257 |
| `bill.post` | bill.create | NEW bills.post_bill (ledger.create_document_entry; PO match; holds) | missing | bill-new.html:106:352 |
| `bill.submit` | bill.create | approvals.submit_for_approval (generic) + NEW bills.submit | partly exists | bill-new.html:107:2712 |
| `bill.match_check` (link, hidden until 3.11) | bill.create | NEW bills.match_to_po (tolerance, price difference lines) | missing | bill-new.html:86:7109; opens purchase-orders.html |
| `bill.override_match` (link, hidden until 3.11) | bill.override_match (sensitive) | NEW bills.override_match | missing | bill-new.html:86:8981; opens purchase-orders.html |
| `bill.vendor_credit_save` | bill.create | NEW vendor_credits.save / post | missing | bill-new.html:86:257 |
| `bill.attach` | bill.create | NEW attachments.add | missing | bill-new.html:89:202 |
| `bill.print` | ap.view | NEW documents.render_pdf | missing | bill-new.html:104:373 |
| `bill.edit_posted` | bill.create | NEW bills.revise_posted (rule 8: reverse and repost under the same number) | missing | bill-new.html:86:266 |
| `po.create_bill` (link, hidden until 3.11) | bill.create | NEW bills.create_from_po (?po=) | missing | bill-new.html:86:247; opens purchase-orders.html |

#### bills.html: Bills

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `bill.list` | ap.view | NEW bills.list_bills (filters: due soon, overdue, needs review, pay runs) | missing | bills.html:27:32 |
| `bill.submit` | bill.create | approvals.submit_for_approval (generic) + NEW bills.submit | partly exists | bills.html:27:5009 |
| `bill.verify_work` | bill.approve (sensitive) | NEW bills.verify_work | missing | bills.html:27:6605 |
| `bill.send_back` | bill.approve (sensitive) | approvals.reject (generic) + NEW bills.send_back | partly exists | bills.html:27:7421 |
| `bill.delete_draft` | bill.create | NEW bills.delete_draft | missing | bills.html:27:7648 |
| `bill.void` | bill.void | ledger.void_document_entry (generic) + NEW bills.void_bill | partly exists | bills.html:27:7766 |
| `bill.print` | ap.view | NEW documents.render_pdf | missing | bills.html:27:22984 |
| `bill.import` | import.run | NEW imports.stage_rows | partly exists | bills.html:27:165 |
| `bill.export` | ap.view | NEW exports.render_table | missing | bills.html:27:3215 |
| `bill.edit_posted` | bill.create | NEW bills.revise_posted (rule 8: reverse and repost under the same number) | missing | bills.html:27:695 |
| `bill.save_draft` | bill.create | NEW bills.save_draft | missing | bills.html:27:32739 |
| `pay_run.pay_bills` | payment.make | NEW payments_out.pay_bills (payments.allocate allocates; holds, credits) | partly exists | bills.html:27:5082 |
| `bill.add_to_pay_run` | payment.make | NEW pay_runs.add_bills | missing | bills.html:27:247 |
| `pay_run.list` | ap.view | NEW pay_runs.list_runs | missing | bills.html:27:32 |
| `pay_run.complete` | payment.make | NEW pay_runs.complete_run (ledger posting) | missing | bills.html:27:1179 |
| `pay_run.cancel` | payment.make | NEW pay_runs.cancel_run | missing | bills.html:27:34067 |
| `pay_run.bank_file` | payment.make | NEW pay_runs.render_bank_file (ACH, positive-pay) | missing | bills.html:27:33922 |
| `pay_run.send_remittance` | payment.make | NEW documents.send_email | missing | bills.html:27:35405 |

#### capture-inbox.html: Capture inbox
_Manual capture is wave 3; the AI part is wave 9._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `capture.list` | capture.draft | NEW capture.list_items | missing | capture-inbox.html:29:287 |
| `capture.change_type` | capture.draft | NEW capture.set_type | missing | capture-inbox.html:29:7823 |
| `capture.attach_to` | bill.create | NEW capture.attach_to_record; also checks the target document's create code; refused for agent origin (owner answer 4) | missing | capture-inbox.html:29:8343 |
| `capture.confirm` | bill.create | NEW capture.confirm_draft (creates a draft bill, receipt, etc.); also checks the target document's create code; refused for agent origin (owner answer 4) | missing | capture-inbox.html:29:9716 |
| `capture.edit` | capture.draft | NEW capture.edit_item | missing | capture-inbox.html:29:7802 |
| `capture.sender_allow` | company.settings | NEW capture.allow_sender | missing | capture-inbox.html:47:4846 |
| `capture.upload` | capture.draft | NEW attachments.add + capture.add_item | missing | payflow.js:554:132 |
| `capture.add_serials` (link, hidden until 3.11) | receiving.stock | NEW deliveries.add_serials | missing | capture-inbox.html:29:10891; no page opens it yet |
| `capture.export` | capture.draft | NEW exports.render_table | missing | capture-inbox.html:29:1992 |

#### deliveries.html: Deliveries

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `delivery.list` | po.view | NEW deliveries.list_deliveries | missing | deliveries.html:19:25 |
| `delivery.receive` | receiving.stock | NEW deliveries.receive (count and confirm) | missing | deliveries.html:21:20 |
| `delivery.post_receipt` | receiving.stock | NEW deliveries.post_receipt (ledger.create_document_entry) | missing | deliveries.html:41:16430 |
| `delivery.flag_pm` | receiving.jobsite | NEW deliveries.save_and_flag | missing | deliveries.html:41:22202 |
| `delivery.confirm_pour` | receiving.jobsite | NEW deliveries.confirm_pour | missing | deliveries.html:41:26769 |
| `delivery.owner_furnished` | receiving.jobsite | NEW deliveries.record_owner_furnished | missing | deliveries.html:41:28775 |
| `delivery.return` | receiving.stock | NEW deliveries.record_return | missing | deliveries.html:41:30992 |
| `delivery.damage` | receiving.stock | NEW deliveries.record_damage | missing | deliveries.html:41:52256 |
| `delivery.photo` | receiving.jobsite | NEW attachments.add | missing | deliveries.html:41:22668 |

#### pay-run-complete.html: Complete pay run

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pay_run.get` | ap.view | NEW pay_runs.get_run | missing | pay-run-complete.html:50:138 |
| `pay_run.complete` | payment.make | NEW pay_runs.complete_run (ledger posting) | missing | pay-run-complete.html:50:142 |
| `pay_run.void_payment` | payment.make | NEW payments_out.void_payment (OD-71 date rule) | missing | pay-run-complete.html:50:3532 |
| `pay_run.print_checks` | payment.make | NEW documents.render_pdf (checks, remittance advice) | missing | pay-run-complete.html:50:2946 |
| `pay_run.send_remittance` | payment.make | NEW documents.send_email | missing | pay-run-complete.html:50:2946 |

#### pay-run.html: Pay run

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pay_run.get` | ap.view | NEW pay_runs.get_run | missing | pay-run.html:43:295 |
| `pay_run.create_draft` | payment.make | NEW pay_runs.create_draft | missing | pay-run.html:43:17724 |
| `pay_run.submit` | payment.make | approvals.submit_for_approval (generic) + NEW pay_runs.submit | partly exists | pay-run.html:43:16929 |
| `pay_run.approve` | payment.approve (sensitive) | approvals.approve (generic) + NEW pay_runs.on_approved | partly exists | pay-run.html:43:369 |
| `pay_run.complete` | payment.make | NEW pay_runs.complete_run (ledger posting) | missing | pay-run.html:43:789 |
| `pay_run.cancel` | payment.make | NEW pay_runs.cancel_run | missing | pay-run.html:43:7813 |
| `pay_run.bank_file` | payment.make | NEW pay_runs.render_bank_file (ACH, positive-pay) | missing | pay-run.html:43:6895 |
| `pay_run.print_checks` | payment.make | NEW documents.render_pdf (checks, remittance advice) | missing | pay-run.html:43:7378 |
| `approval.reject` | per_document (sensitive) | approvals.reject; the service resolves the code from the request's document type | exists | pay-run.html:43:12261 |

#### payroll.html: Payroll and time
_Plan does not name payroll; planning reading: wave 3, since it posts from imported runs._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `payroll.list` | payroll.view (sensitive) | NEW payroll.list_runs (time_entries.create_time_entry only creates) | missing | payroll.html:12:199 |
| `payroll.import` | payroll.import (sensitive) | NEW payroll.stage_import (Gusto, Rippling) | missing | payroll.html:12:372 |
| `payroll.approve` | import.approve (sensitive) | NEW imports.approve_batch | missing | payroll.html:12:658 |
| `payroll.reverse` | je.reverse | ledger.reverse_entry | partly exists | payroll.html:12:894 |
| `payroll.download_source` | payroll.view (sensitive) | NEW attachments.get | missing | payroll.html:12:4686 |
| `payroll.time_enter` | time.enter | time_entries.create_time_entry | exists | payroll.html:12:215 |

#### pull-tickets.html: Pull tickets
_Plan does not name pull tickets (planning reading: with deliveries)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pull_ticket.list` | inventory.view | NEW pull_tickets.list_tickets | missing | pull-tickets.html:43:32 |
| `pull_ticket.save_request` | inventory.pull | NEW pull_tickets.request_items | missing | pull-tickets.html:37:451 |
| `pull_ticket.issue` | inventory.pull | NEW pull_tickets.issue (posts inventory to job cost) | missing | pull-tickets.html:43:1698 |
| `pull_ticket.start_picking` | inventory.pull | NEW pull_tickets.start_picking | missing | pull-tickets.html:43:5945 |
| `pull_ticket.return` | inventory.pull | NEW pull_tickets.record_return | missing | pull-tickets.html:43:6698 |
| `pull_ticket.confirm` | inventory.pull | NEW pull_tickets.confirm | missing | pull-tickets.html:43:19806 |

#### purchase-orders.html: Purchase orders
_Lien waiver choice kept when the PO type changes (12/03)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `po.list` | po.view | NEW purchase_orders.list_orders | missing | purchase-orders.html:33:32 |
| `po.get` | po.view | NEW purchase_orders.get_order (received, billed, revisions) | missing | purchase-orders.html:33:32 |
| `po.save_draft` | po.create | NEW purchase_orders.save_draft | missing | purchase-orders.html:25:9848 |
| `po.send` | po.create | NEW purchase_orders.send_to_vendor | missing | purchase-orders.html:25:10005 |
| `po.approve` | po.approve (sensitive) | approvals.approve (generic) + NEW purchase_orders.on_approved | partly exists | payflow.js:223:137 |
| `po.revise` | po.create | NEW purchase_orders.revise (makes a revision) | missing | purchase-orders.html:33:8235 |
| `po.receive` | receiving.stock | NEW deliveries.receive | missing | purchase-orders.html:33:108 |
| `po.close_remaining` | po.create | NEW purchase_orders.close_remaining | missing | purchase-orders.html:33:8617 |
| `po.copy` | po.create | NEW purchase_orders.copy | missing | purchase-orders.html:33:11740 |
| `po.delete_draft` | po.create | NEW purchase_orders.delete_draft | missing | purchase-orders.html:33:22962 |
| `po.transfer_budget` | project.manage | NEW cost_codes.transfer_budget | missing | purchase-orders.html:25:8734 |
| `po.log_sub_payapp` | payapp.create | NEW sub_pay_apps.log_from_po | missing | purchase-orders.html:33:6992 |
| `po.resend` | po.create | NEW documents.send_email | missing | purchase-orders.html:33:8407 |
| `po.export` | po.view | NEW exports.render_table | missing | purchase-orders.html:33:5082 |
| `po.print` | po.view | NEW documents.render_pdf | missing | purchase-orders.html:33:8492 |
| `po.create_bill` | bill.create | NEW bills.create_from_po (?po=) | missing | purchase-orders.html:33:40663 |

#### vendor-refund.html: Vendor refund request

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `vendor_refund.get` | ap.view | NEW vendor_refunds.get_request | missing | vendor-refund.html:47:189 |
| `vendor_refund.request` | payment.make | NEW vendor_refunds.request_refund | missing | vendor-refund.html:47:11162 |
| `vendor_refund.record` | payment.make | NEW vendor_refunds.record_refund (posts via ledger.create_document_entry) | missing | vendor-refund.html:47:2886 |
| `vendor_refund.write_off_rest` | payment.approve (sensitive) | NEW vendor_refunds.write_off_rest | missing | vendor-refund.html:47:3097 |
| `vendor_refund.cancel` | payment.make | NEW vendor_refunds.cancel_request | missing | vendor-refund.html:47:6252 |
| `vendor_refund.mark_sent` | payment.make | NEW vendor_refunds.mark_sent | missing | vendor-refund.html:47:640 |
| `vendor_refund.print` | ap.view | NEW documents.render_pdf | missing | vendor-refund.html:47:438 |
| `vendor_refund.email` | payment.make | NEW documents.send_email (email add-on) | missing | vendor-refund.html:47:764 |

### Wave 4 Receivables

#### credit-memo.html: Credit memo

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `credit_memo.get` | ar.view | NEW credit_memos.get | missing | credit-memo.html:49:666 |
| `credit_memo.save_draft` | credit_memo.create | NEW credit_memos.save_draft | missing | credit-memo.html:49:10576 |
| `credit_memo.post` | credit_memo.create | NEW credit_memos.post (ledger.create_document_entry) | missing | credit-memo.html:49:10694 |
| `credit_memo.mark_sent` | credit_memo.create | NEW credit_memos.mark_sent | missing | credit-memo.html:49:7794 |
| `credit_memo.refund` | payment.receive | NEW customer_refunds.record_refund | missing | credit-memo.html:49:1409 |
| `credit_memo.print` | ar.view | NEW documents.render_pdf | missing | credit-memo.html:48:7 |

#### customer-refund.html: Refund a customer credit

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `customer_refund.get` | ar.view | NEW customer_refunds.get | missing | customer-refund.html:42:121 |
| `customer_refund.save_draft` | payment.receive | NEW customer_refunds.save_draft | missing | customer-refund.html:42:9056 |
| `customer_refund.record` | payment.receive | NEW customer_refunds.record_refund | missing | customer-refund.html:42:9172 |
| `customer_refund.mark_sent` | payment.receive | NEW customer_refunds.mark_sent | missing | customer-refund.html:42:6843 |
| `customer_refund.print` | ar.view | NEW documents.render_pdf (check, letter) | missing | customer-refund.html:41:7 |

#### invoice.html: Invoice (new / edit)

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `invoice.get` | ar.view | NEW invoices.get_invoice | missing | invoice.html:112:29 |
| `invoice.save_draft` | invoice.create | NEW invoices.save_draft | missing | invoice.html:112:9656 |
| `invoice.send` | invoice.send | NEW invoices.send_invoice (posts; sequences.next_invoice_number numbers it) | partly exists | invoice.html:112:9701 |
| `invoice.totals` | invoice.create | NEW invoices.compute_totals (lines, discount, tax, retainage) | missing | invoice.html:112:4345 |
| `invoice.edit_posted` | invoice.create | NEW invoices.revise_posted (rule 8) | missing | invoice.html:112:474 |
| `invoice.record_payment` | payment.receive | NEW receipts.record_payment | missing | invoice.html:113:8366 |
| `invoice.print` | ar.view | NEW documents.render_pdf | missing | invoice.html:112:5688 |
| `invoice.attach` | invoice.create | NEW attachments.add | missing | invoice.html:113:3448 |

#### invoices.html: Invoices

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `invoice.list` | ar.view | NEW invoices.list_invoices | missing | invoices.html:27:550 |
| `invoice.get` | ar.view | NEW invoices.get_invoice | missing | invoices.html:27:550 |
| `invoice.save_draft` | invoice.create | NEW invoices.save_draft | missing | invoices.html:27:756 |
| `invoice.send` | invoice.send | NEW invoices.send_invoice (posts; sequences.next_invoice_number numbers it) | partly exists | invoices.html:45:1674 |
| `invoice.void` | invoice.void | ledger.void_document_entry (generic) + NEW invoices.void_invoice | partly exists | invoices.html:44:575 |
| `invoice.delete_draft` | invoice.create | NEW invoices.delete_draft | missing | invoices.html:45:2198 |
| `invoice.edit_posted` | invoice.create | NEW invoices.revise_posted (rule 8) | missing | invoices.html:45:2014 |
| `invoice.apply_credit` | payment.receive | payments.allocate | exists | invoices.html:27:1791 |
| `invoice.write_off` | invoice.void | NEW write_offs.post_write_off | missing | invoices.html:27:1043 |
| `invoice.refund` | payment.receive | NEW customer_refunds.record_refund | missing | invoices.html:27:1860 |
| `invoice.reclass_job` | je.reclassify (sensitive) | NEW reclass.reclass_job | missing | invoices.html:45:7512 |
| `invoice.record_payment` | payment.receive | NEW receipts.record_payment | missing | invoices.html:45:3286 |
| `invoice.import` | import.run | NEW imports.stage_rows | partly exists | invoices.html:27:663 |
| `invoice.print` | ar.view | NEW documents.render_pdf | missing | invoices.html:43:7 |
| `invoice.export` | ar.view | NEW exports.render_table | missing | invoices.html:44:833 |

#### payments.html: Payments received

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `receipt.list` | ar.view | NEW receipts.list_payments | missing | payments.html:27:32 |
| `receipt.apply` | payment.receive | payments.allocate | exists | payments.html:27:638 |
| `receipt.void` | payment.receive | NEW receipts.void_payment (payments.release_allocations frees applications) | partly exists | payments.html:27:5058 |
| `receipt.refund` | payment.receive | NEW customer_refunds.record_refund | missing | payments.html:27:298 |
| `receipt.edit` | payment.receive | NEW receipts.revise_payment (rule 8) | missing | payments.html:27:3154 |
| `receipt.deposit` | payment.receive | NEW deposits.create_from_payments | missing | payments.html:27:236 |
| `receipt.print` | ar.view | NEW documents.render_pdf | missing | payments.html:27:6813 |
| `receipt.import` | import.run | NEW imports.stage_rows | partly exists | payments.html:27:171 |
| `receipt.record` | payment.receive | NEW receipts.record_payment (payments.allocate allocates) | partly exists | payments.html:27:5340 |

#### receive-payment.html: Receive payment
_Unapplied credit posts to the liability, not AR (owner 11/24)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `receipt.record` | payment.receive | NEW receipts.record_payment (payments.allocate allocates) | partly exists | receive-payment.html:70:4594 |
| `receipt.save_draft` | payment.receive | NEW receipts.save_draft | missing | receive-payment.html:70:10675 |
| `receipt.apply` | payment.receive | payments.allocate | exists | receive-payment.html:70:71 |
| `receipt.void` | payment.receive | NEW receipts.void_payment (payments.release_allocations frees applications) | partly exists | receive-payment.html:70:6517 |
| `receipt.edit` | payment.receive | NEW receipts.revise_payment (rule 8) | missing | receive-payment.html:70:200 |
| `receipt.create_invoice` | invoice.create | NEW invoices.save_draft | missing | receive-payment.html:70:3919 |
| `receipt.print` | ar.view | NEW documents.render_pdf | missing | receive-payment.html:70:11251 |
| `receipt.bank_match` | bank.feed | NEW bank.match_to_payment | missing | receive-payment.html:70:2819 |

#### statement.html: Customer statement

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `statement.build` | ar.view | NEW statements.build_statement (open items, aging) | missing | statement.html:39:49 |
| `statement.mark_sent` | invoice.send | NEW statements.mark_sent | missing | statement.html:39:963 |
| `statement.print` | ar.view | NEW documents.render_pdf | missing | statement.html:28:7 |

#### unapplied-payments.html: Unapplied customer payments

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `receipt.unapplied_list` | ar.view | NEW receipts.list_unapplied | missing | unapplied-payments.html:20:32 |
| `receipt.refund` | payment.receive | NEW customer_refunds.record_refund | missing | unapplied-payments.html:20:375 |
| `receipt.record` | payment.receive | NEW receipts.record_payment (payments.allocate allocates) | partly exists | cg-r35.js:2:6 |
| `receipt.apply` | payment.receive | payments.allocate | exists | unapplied-payments.html:20:809 |

#### write-off.html: Write off a balance

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `write_off.save_draft` | invoice.void | NEW write_offs.save_draft | missing | write-off.html:42:8710 |
| `write_off.submit` | invoice.void | approvals.submit_for_approval (generic) + NEW write_offs.submit | partly exists | write-off.html:42:8982 |
| `write_off.post` | invoice.void | NEW write_offs.post_write_off (ledger.create_document_entry) | missing | write-off.html:42:8858 |
| `write_off.print` | ar.view | NEW documents.render_pdf | missing | write-off.html:41:7 |

### Wave 5 Bank

#### bank-account.html: Bank account register

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `bank_account.get` | ledger.view | NEW bank.get_account (register) | missing | bank-account.html:41:616 |
| `bank_account.save` | account.manage | accounts.create_account / update (bank type) + bank_accounts.set_bank_details | partly exists | bank-account.html:41:1380 |
| `bank_account.details_get` | view.bank_details (sensitive) | bank_accounts.get_bank_details | exists | bank-account.html:41:2800 |
| `bank_account.details_set` | account.manage | bank_accounts.set_bank_details | exists | bank-account.html:41:2800 |
| `bank_account.import` | bank.feed | NEW bank.import_statement (stages, stops at review) | missing | bank-account.html:41:1231 |
| `bank_rec.start` | bank.reconcile | NEW reconciliation.start (statement date, ending balance) | missing | bank-account.html:41:880 |
| `transfer.save` | bank.feed | NEW bank.save_transfer (ledger.create_document_entry) | missing | bank-account.html:41:10812 |
| `bank_account.attach` | bank.feed | NEW attachments.add | missing | bank-account.html:41:2910 |
| `bank_account.undo_added` | bank.import_edit | NEW bank.undo_category | missing | bank-account.html:41:13431 |
| `bank_account.export` | ledger.view | NEW exports.render_table | missing | ui/mid-9f1ff9.js:13:39 (shared) |

#### bank-accounts.html: Bank and card accounts

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `bank_account.list` | ledger.view | NEW bank.list_accounts (accounts.list_accounts has no bank flag or balance) | partly exists | bank-accounts.html:27:32 |
| `bank_account.save` | account.manage | accounts.create_account / update (bank type) + bank_accounts.set_bank_details | partly exists | bank-accounts.html:27:406 |
| `bank_account.import` (link, hidden until 3.7) | bank.feed | NEW bank.import_statement (stages, stops at review) | missing | bank-accounts.html:27:319; opens bank-account.html |
| `bank_rec.start` (link, hidden until 3.7) | bank.reconcile | NEW reconciliation.start (statement date, ending balance) | missing | bank-accounts.html:27:129; opens bank-rec.html |
| `transfer.save` (link, hidden until 3.7) | bank.feed | NEW bank.save_transfer (ledger.create_document_entry) | missing | bank-accounts.html:37:3506; opens transfers.html |
| `deposit.save` (link, hidden until 3.6) | bank.feed | NEW deposits.save_deposit (ledger.create_document_entry) | missing | bank-accounts.html:37:5911; opens deposit.html |
| `bank_account.export` | ledger.view | NEW exports.render_table | missing | bank-accounts.html:37:931 |

#### bank-feed.html: Bank feed
_Imports stop at review (B2)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `bank_feed.list` | ledger.view | NEW bank.list_feed_lines (bank_statement_line) | missing | bank-feed.html:64:32 |
| `bank_feed.import` | bank.feed | NEW bank.import_statement | missing | bank-feed.html:64:442 |
| `bank_feed.post_selected` | bank.feed | NEW bank.post_lines (ledger.create_document_entry) | missing | bank-feed.html:64:3547 |
| `bank_feed.exclude` | bank.feed | NEW bank.exclude_lines | missing | bank-feed.html:64:553 |
| `bank_feed.categorize` | bank.feed | NEW bank.categorize_lines | missing | bank-feed.html:64:3680 |
| `bank_feed.set_payee` | bank.feed | NEW bank.set_payee | missing | bank-feed.html:64:3753 |
| `bank_feed.match` | bank.feed | NEW bank.match_line | missing | bank-feed.html:64:65 |
| `bank_feed.rules` | bank.rule_create | NEW bank_rules.list / save / delete / apply | missing | bank-feed.html:64:240 |
| `bank_feed.export` | ledger.view | NEW exports.render_table | missing | bank-feed.html:64:2175 |

#### bank-rec.html: Reconcile
_Difference = $0.00 tick-off (design 5.4)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `bank_rec.start` | bank.reconcile | NEW reconciliation.start (statement date, ending balance) | missing | bank-rec.html:41:4203 |
| `bank_rec.get` | ledger.view | NEW reconciliation.get (uncleared items, difference) | missing | bank-rec.html:41:135 |
| `bank_rec.tick` | bank.reconcile | NEW reconciliation.set_cleared (Difference = $0.00) | missing | bank-rec.html:41:218 |
| `bank_rec.add_transaction` | bank.reconcile | NEW reconciliation.add_adjustment (ledger.create_document_entry) | missing | bank-rec.html:41:6472 |
| `bank_rec.save_later` | bank.reconcile | NEW reconciliation.save_progress | missing | bank-rec.html:41:675 |
| `bank_rec.finish` | bank.reconcile | NEW reconciliation.finish | missing | bank-rec.html:41:1340 |
| `bank_rec.unreconcile` | bank.unreconcile (sensitive) | NEW reconciliation.undo_latest (reason required) | missing | bank-rec.html:41:1243 |
| `bank_rec.report` | bank.reconcile | NEW documents.render_pdf (reconciliation report) | missing | bank-rec.html:41:18428 |
| `bank_rec.edit_info` | bank.reconcile | NEW reconciliation.update_info | missing | bank-rec.html:41:534 |

#### deposit.html: Make a deposit

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `deposit.list` | ledger.view | NEW deposits.list_deposits / list_undeposited | missing | deposit.html:35:121 |
| `deposit.save` | bank.feed | NEW deposits.save_deposit (ledger.create_document_entry) | missing | deposit.html:35:5948 |
| `deposit.save_draft` | bank.feed | NEW deposits.save_draft | missing | deposit.html:35:5831 |
| `deposit.slip` | ledger.view | NEW documents.render_pdf (deposit slip) | missing | deposit.html:35:3329 |
| `deposit.attach` | bank.feed | NEW attachments.add | missing | deposit.html:43:3640 |

#### transfers.html: Transfers

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `transfer.list` | ledger.view | NEW bank.list_transfers | missing | transfers.html:40:32 |
| `transfer.save` | bank.feed | NEW bank.save_transfer (ledger.create_document_entry) | missing | transfers.html:40:265 |
| `transfer.reverse` | je.reverse | ledger.reverse_entry (for the transfer entry) | partly exists | transfers.html:50:2732 |

### Wave 6 Reports

#### ap-aging.html: Payables aging

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.ap_aging` | report.financial | NEW reports.ap_aging; the service also checks ap.view | missing | ap-aging.html:13:135 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | ap-aging.html:13:430 |

#### ar-aging.html: Receivables aging

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.ar_aging` | report.financial | NEW reports.ar_aging (aging buckets belong here); the service also checks ar.view | missing | ar-aging.html:13:135 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | ar-aging.html:13:429 |

#### balance-sheet.html: Balance sheet

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.balance_sheet` | report.financial | NEW reports.balance_sheet | missing | balance-sheet.html:17:135 |
| `report.run` | report.financial | NEW reports.run_report (one entry: kind, dates, basis, compare) | missing | balance-sheet.html:17:135 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | balance-sheet.html:17:427 |

#### cash-flow.html: Cash flow

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.cash_flow` | report.financial | NEW reports.cash_flow | missing | cash-flow.html:17:135 |
| `report.run` | report.financial | NEW reports.run_report (one entry: kind, dates, basis, compare) | missing | cash-flow.html:17:135 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | cash-flow.html:17:408 |

#### dashboard-builder.html: Dashboard builder (duplicate)
_Near-duplicate of dashboards-view.html (see that row)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `dashboard.save` | report.financial | NEW dashboards.save_dashboard | missing | dashboard-builder.html:247:18 (shell or script text) |

#### dashboard.html: Command Center (home)
_Shell landing in wave 0 is a plain home; the KPI and to-do content is wave 6 (planning reading)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `dashboard.home` | ledger.view | NEW dashboards.command_center (KPIs, to-dos, alerts) | missing | dashboard.html:41:433 |
| `dashboard.todo_save` | own | NEW todos.save_task | missing | dashboard.html:41:1086 |

#### dashboards-view.html: Dashboards (viewer)
_Near-duplicate of dashboard-builder.html (243 changed lines of about 575): merge into one page with a mode._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `dashboard.list` | report.financial | NEW dashboards.list_dashboards | missing | dashboards-view.html:302:11 |
| `dashboard.get` | report.financial | NEW dashboards.get_dashboard (widget data from reports) | missing | dashboards-view.html:302:11 |
| `dashboard.save` | report.financial | NEW dashboards.save_dashboard | missing | dashboards-view.html:248:18 (shell or script text) |
| `dashboard.delete` | report.financial | NEW dashboards.delete_dashboard | missing | dashboards-view.html:307:137 (shell or script text) |

#### deck.html: Slide deck

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.deck_save` | report.financial | NEW dashboards.save_deck | missing | pages/deck.js:5:97 |
| `report.print` | report.financial | NEW documents.render_pdf | missing | pages/deck.js:8:122 |

#### operating-plan.html: Operating plan
_Not in the plan waves (planning reading: wave 6)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `operating_plan.list` | report.financial | NEW operating_plans.list_versions | missing | operating-plan.html:12:199 |
| `operating_plan.copy` | report.financial | NEW operating_plans.copy_version | missing | operating-plan.html:12:469 |
| `operating_plan.import` | import.run | NEW operating_plans.import_rows (csv_table.parse_table parses) | partly exists | operating-plan.html:12:556 |
| `operating_plan.archive` | report.financial | NEW operating_plans.archive | missing | operating-plan.html:12:2118 |
| `operating_plan.template` | report.financial | NEW imports.template_file | missing | operating-plan.html:12:6880 |

#### pl-ytd.html: Profit and loss

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.pl` | report.financial | NEW reports.profit_and_loss | missing | pages/rb-run.js:46:46 |
| `report.run` | report.financial | NEW reports.run_report (one entry: kind, dates, basis, compare) | missing | pages/rb-run.js:46:46 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | pages/owner-pl-dated.js:30:27 |

#### report-builder.html: Report builder

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.save` | report.financial | NEW report_layouts.save_layout | missing | pages/rb-editor.js:3:82 |
| `report.share` | report.financial | NEW report_layouts.share | missing | pages/rb-editor.js:1:75 |
| `report.access_rules` | report.financial | session.capabilities (replaces ui/rb-access.js SCOPE) | partly exists | cg-r35.js:83:5 |
| `report.run` | report.financial | NEW reports.run_report (one entry: kind, dates, basis, compare) | missing | ui/shell-viewer.js:6:50 (shared) |

#### report-nonfinancial.html: Non-financial data

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.nonfinancial_save` | company.settings | NEW reports.save_nonfinancial_source | missing | pages/rb-nonfin.js:19:40 |

#### report-pack.html: Report pack

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.pack_build` | report.financial | NEW reports.build_pack | missing | pages/rb-pack.js:26:40 |
| `report.print` | report.financial | NEW documents.render_pdf | missing | report-pack.html:2:1287 (shell or script text) |

#### report-records.html: Records layout

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.records_run` | report.financial | NEW reports.run_records | missing | pages/rb-records.js:167:41 |

#### reports.html: Reports home

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.list` | report.financial | NEW reports.list_reports (saved reports, layouts) | missing | reports.html:12:199 |
| `report.save` | report.financial | NEW report_layouts.save_layout | missing | reports.html:12:447 |
| `report.run` | report.financial | NEW reports.run_report (one entry: kind, dates, basis, compare) | missing | reports.html:12:199 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | reports.html:12:2120 |

### Wave 7 Construction

#### asset-detail.html: Asset detail
_140 KB script; the largest page script._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `asset.get` | asset.view | NEW fixed_assets.get_asset (depreciation schedule) | missing | asset-detail.html:29:175 |
| `asset.update` | asset.create | NEW fixed_assets.update_asset (account changes from the next period) | missing | asset-detail.html:29:458 |
| `asset.depreciate` | depreciation.run | NEW fixed_assets.run_depreciation (ledger.create_document_entry) | missing | asset-detail.html:29:1137 |
| `asset.log_hours` | time.enter | NEW fixed_assets.log_hours (equipment hours) | missing | asset-detail.html:29:464 |
| `asset.dispose_post` | asset.dispose | approvals.submit_for_approval (asset.approve) + NEW fixed_assets.post_disposal | partly exists | asset-detail.html:29:40 |

#### asset-dispose.html: Dispose assets

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `asset.dispose_draft` | asset.dispose | NEW fixed_assets.save_disposal_draft | missing | asset-dispose.html:39:5054 |
| `asset.dispose_post` | asset.dispose | approvals.submit_for_approval (asset.approve) + NEW fixed_assets.post_disposal | partly exists | asset-dispose.html:39:112 |

#### assets.html: Fixed assets
_Asset revisions and account changes start next period (12/03)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `asset.list` | asset.view | NEW fixed_assets.list_assets | missing | assets.html:40:32 |
| `asset.create` | asset.create | NEW fixed_assets.create_asset | missing | assets.html:25:4489 |
| `asset.update` | asset.create | NEW fixed_assets.update_asset (account changes from the next period) | missing | assets.html:25:2497 |
| `asset.class_save` | company.settings | NEW fixed_assets.save_class (class accounts) | missing | assets.html:25:2502 |
| `asset.dispose_post` | asset.dispose | approvals.submit_for_approval (asset.approve) + NEW fixed_assets.post_disposal | partly exists | assets.html:40:698 |
| `asset.reverse_disposal` | asset.dispose | NEW fixed_assets.reverse_disposal | missing | assets.html:40:7167 |
| `asset.import` | import.run | NEW imports.stage_rows | partly exists | assets.html:40:203 |
| `asset.export` | asset.view | NEW exports.render_table | missing | assets.html:40:972 |

#### change-order-approval.html: Record approval (change order)
_Workflow step page; shares wf-co scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `change_order.get` | project.view | NEW change_orders.get | missing | pages/wf-co.js:19:63 |
| `change_order.record_approval` | change_order.create | NEW change_orders.record_customer_approval | missing | pages/wf-co.js:2:48 |
| `change_order.record_rejection` | change_order.create | NEW change_orders.record_rejection | missing | pages/wf-co.js:217:253 |

#### change-order-new.html: New change order from a PCO
_Workflow step page; shares wf-co scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `change_order.pco_create` | change_order.create | NEW change_orders.create_pco (from a field event) | missing | pages/wf-co.js:126:3 |
| `change_order.save_draft` | change_order.create | NEW change_orders.save_draft | missing | pages/wf-co.js:161:51 |

#### change-order-send.html: Print the change order
_Workflow step page; shares wf-co scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `change_order.print` | project.view | NEW documents.render_pdf | missing | pages/wf-co.js:30:405 |
| `change_order.mark_sent` | change_order.create | NEW change_orders.mark_sent | missing | pages/wf-co.js:185:9 |

#### change-order.html: Change order

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `change_order.get` | project.view | NEW change_orders.get | missing | change-order.html:31:32 |
| `change_order.save_draft` | change_order.create | NEW change_orders.save_draft | missing | change-order.html (built by script; no label text found) |
| `change_order.create_invoice` | invoice.create | NEW change_orders.create_invoice | missing | change-order.html:31:968 |
| `change_order.copy` | change_order.create | NEW change_orders.copy | missing | change-order.html:31:1194 |
| `change_order.record_approval` | change_order.create | NEW change_orders.record_customer_approval | missing | change-order.html:31:21575 |
| `change_order.record_rejection` | change_order.create | NEW change_orders.record_rejection | missing | change-order.html:31:22210 |
| `change_order.mark_sent` | change_order.create | NEW change_orders.mark_sent | missing | change-order.html:31:25971 |
| `change_order.delete_draft` | change_order.create | NEW change_orders.delete_draft | missing | change-order.html:31:26243 |
| `change_order.print` | project.view | NEW documents.render_pdf | missing | change-order.html:31:588 |

#### change-orders.html: Change orders

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `change_order.list` | project.view | NEW change_orders.list | missing | change-orders.html:43:32 |
| `change_order.field_event_save` | change_order.create | NEW change_orders.save_field_event | missing | change-orders.html:37:2454 |
| `change_order.pco_create` | change_order.create | NEW change_orders.create_pco (from a field event) | missing | change-orders.html:43:237 |
| `change_order.save_draft` | change_order.create | NEW change_orders.save_draft | missing | change-orders.html:43:5196 |
| `change_order.send_pm` | change_order.create | NEW change_orders.send_to_pm | missing | change-orders.html:44:5394 |
| `change_order.approve_pco` | change_order.approve (sensitive) | approvals.approve (generic) + NEW change_orders.approve_pco | partly exists | change-orders.html:43:2353 |
| `change_order.record_approval` | change_order.create | NEW change_orders.record_customer_approval | missing | change-orders.html:43:2361 |
| `change_order.record_rejection` | change_order.create | NEW change_orders.record_rejection | missing | change-orders.html:43:2553 |
| `change_order.mark_sent` | change_order.create | NEW change_orders.mark_sent | missing | change-orders.html:43:5076 |
| `change_order.attach` | change_order.create | NEW attachments.add | missing | change-orders.html:37:1174 |

#### cost-codes.html: Cost codes
_Settings, but jobs need it first (planning reading: wave 7)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `cost_code.list` | project.view | NEW cost_codes.list_codes | missing | cost-codes.html:67:406 |
| `cost_code.save` | project.manage | NEW cost_codes.save_code / save_division | missing | cost-codes.html:67:666 |
| `cost_code.import` | import.run | NEW imports.stage_rows (csv_table.parse_table parses) | partly exists | cost-codes.html:15:89 |

#### cost-detail.html: Cost to date

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `job.cost_detail` | report.job_cost | NEW reports.job_cost_detail | missing | cost-detail.html:12:199 |
| `job.wip` | report.job_cost | NEW wip.compute_job (earned revenue; cost-to-cost or logged manual %) | missing | ui/shell-main.js:810:231 (shared) |

#### field-crew-board.html: Crew board

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `field.board` | project.view | NEW field.crew_board (scheduled jobs by crew) | missing | field-crew-board.html:80:32 |

#### field-crew-tomorrow.html: Dispatch

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `field.dispatch` | project.view | NEW field.dispatch_tomorrow | missing | field-crew-tomorrow.html:57:32 |

#### field-crews.html: Crews and trucks

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `field.crews_list` | project.view | NEW field.list_crews | missing | field-crews.html:81:32 |
| `field.crew_save` | project.manage | NEW field.save_crew / save_truck | missing | field-crews.html:82:402 |

#### field-daily-log.html: Today (daily log)

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `field.daily_log_list` | project.view | NEW field.list_daily_logs | missing | field-daily-log.html:30:32 |
| `field.daily_log_save` | project.manage | NEW field.save_daily_log / submit_daily_log | missing | field-daily-log.html:30:556 |
| `field.inspection` | project.manage | NEW field.record_inspection_result | missing | field-daily-log.html:31:3865 |
| `field.task_save` | project.manage | NEW field.save_task (the punch list is a task list) | missing | field-daily-log.html:45:233 |
| `field.pco_from_log` | change_order.create | NEW change_orders.create_pco | missing | field-daily-log.html:46:4243 |
| `field.photo_add` | project.manage | NEW attachments.add | missing | field-daily-log.html:46:6902 |

#### field-event.html: New field event
_Workflow step page; shares wf-co scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `change_order.field_event_save` | change_order.create | NEW change_orders.save_field_event | missing | field-event.html (built by script; no label text found) |

#### field-material-forecast.html: Materials forecast

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `field.material_forecast` | project.view | NEW field.material_forecast (job quantities by week; sent estimates) | missing | field-material-forecast.html:75:623 |
| `field.material_request_save` | project.manage | NEW field.save_material_request | missing | field-material-forecast.html:75:901 |

#### field-material-requests.html: Material requests

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `field.material_request_save` | project.manage | NEW field.save_material_request | missing | field-material-requests.html:59:336 |
| `field.material_request_cancel` | project.manage | NEW field.cancel_material_request | missing | field-material-requests.html:59:4678 |
| `field.request_to_ticket` | inventory.pull | NEW pull_tickets.create_from_request | missing | field-material-requests.html:59:4203 |
| `field.request_to_po` | po.create | NEW purchase_orders.create_from_request | missing | field-material-requests.html:59:4522 |

#### field-schedule-import.html: Import schedule

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `field.schedule_import` | import.run | NEW imports.stage_rows (schedule) | missing | field-schedule-import.html:12:208 |
| `field.template_download` | import.run | NEW imports.template_file | missing | field-schedule-import.html:12:908 |
| `field.errors_file` | import.run | NEW imports.error_list_file | missing | field-schedule-import.html:12:4172 |

#### job-calendar.html: Job calendar

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `job.calendar` | project.view | NEW schedules.list_tasks | missing | job-calendar.html:17:70 |
| `job.schedule_save` | project.manage | NEW schedules.save_task / mark_done / import | missing | job-calendar.html:18:687 |

#### job-detail.html: Job detail (tabs)
_290 KB page; the largest in the set._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `job.get` | project.view | NEW jobs.get_job (tabs: summary, budget, schedule, billing, closeout) | missing | job-detail.html:501:939 |
| `job.update` | project.manage | NEW jobs.update_job | missing | job-detail.html:501:9092 |
| `job.close` | project.manage | NEW jobs.close_job (closeout checklist) | missing | job-detail.html:536:54317 |
| `job.reopen` | project.manage | NEW jobs.reopen_job | missing | job-detail.html:501:3436 |
| `job.cancel_contract` (link, hidden until 3.12b) | project.manage | NEW contracts.cancel_contract | missing | job-detail.html:501:1706; opens contract-cancel.html |
| `job.budget_transfer` | project.manage | NEW cost_codes.transfer_budget | missing | job-detail.html:501:20661 |
| `job.wip` | report.job_cost | NEW wip.compute_job (earned revenue; cost-to-cost or logged manual %) | missing | job-detail.html:501:2673 |
| `job.request_final_bills` | project.manage | NEW jobs.request_final_bills | missing | job-detail.html:536:48174 |
| `job.status_update` | project.manage | NEW jobs.post_update | missing | job-detail.html:537:4900 |
| `job.log_case` (link, hidden until 3.12a) | project.manage | NEW cases.create_case | missing | job-detail.html:501:1612; opens cases.html |
| `job.schedule_save` | project.manage | NEW schedules.save_task / mark_done / import | missing | job-detail.html:501:3914 |
| `job.export_pdf` | project.view | NEW documents.render_pdf | missing | job-detail.html:501:9335 |
| `job.attach` | project.manage | NEW attachments.add | missing | job-detail.html:501:3536 |
| `job.custom_fields_get` | project.view | custom_fields.list_fields / get_values | exists | jobsetup.js:2:36 |
| `job.custom_fields_set` | project.manage | custom_fields.set_value | exists | jobsetup.js:2:36 |
| `pay_app.list` (link, hidden until 3.10b) | project.view | NEW pay_apps.list_pay_apps | missing | job-detail.html:501:939; opens payapps.html |
| `pay_app.create` (link, hidden until 3.10b) | payapp.create | NEW pay_apps.create_pay_app (schedule of values; billed-to-date) | missing | job-detail.html:536:12411; opens payapp-new.html |
| `pay_app.print` (link, hidden until 3.10b) | project.view | NEW documents.render_pdf | missing | job-detail.html:525:871; opens payapp-detail.html |
| `pay_app.waiver_request` (link, hidden until 3.10b) | waiver.save | NEW lien_waivers.request / attach | missing | job-detail.html:501:2914; opens payapp-new.html |
| `pay_run.create_draft` | payment.make | NEW pay_runs.create_draft | missing | pages/wf-co.js:161:51 |
| `po.save_draft` (link, hidden until 3.11) | po.create | NEW purchase_orders.save_draft | missing | pages/wf-co.js:161:51; opens purchase-orders.html |
| `item.pull` (link, hidden until 3.11) | inventory.pull | NEW pull_tickets.create_ticket | missing | job-detail.html:536:975; opens inventory-item.html |
| `delivery.receive` (link, hidden until 3.11) | receiving.stock | NEW deliveries.receive (count and confirm) | missing | job-detail.html:501:3666; opens deliveries.html |
| `change_order.pco_create` (link, hidden until 3.10b) | change_order.create | NEW change_orders.create_pco (from a field event) | missing | pages/wf-co.js:126:3; opens change-order-new.html |
| `invoice.save_draft` | invoice.create | NEW invoices.save_draft | missing | pages/wf-co.js:161:51 |

#### job-new.html: New job
_A job a PM creates is assigned to that PM (12/01)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `job.create` | project.create | NEW jobs.create_job (PM job assigned to that PM) | missing | job-new.html:108:74 |
| `customer.create` | customer.manage | contacts.create_contact (is_customer=True) | exists | job-new.html:108:787 |

#### job-type-fields.html: Service types and custom fields
_Overlaps service-types.html (planning: one page)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `service_type.list` | project.view | NEW service_types.list_types | missing | job-type-fields.html:51:32 |
| `service_type.save` | project.manage | NEW service_types.save_type / save_stage | missing | job-type-fields.html:51:315 |
| `service_type.fields_save` | fields.manage (sensitive) | custom_fields.define_field / update_field | exists | job-type-fields.html:57:272 |
| `service_type.reset_sample` | project.manage | NEW service_types.reset_to_sample | missing | job-type-fields.html:59:136 |

#### jobs.html: Jobs

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `job.list` | project.view | NEW jobs.list_jobs (job_scope filter; project table) | missing | jobs.html:30:32 |
| `job.create` | project.create | NEW jobs.create_job (PM job assigned to that PM) | missing | jobs.html:30:512 |
| `job.export` | project.view | NEW exports.render_table | missing | jobs.html:30:4263 |
| `job.update` | project.manage | NEW jobs.update_job (a minimal status change in 3.3) | missing | job-detail.html (status change; owner answer 2) |
| `pay_app.create` (link, hidden until 3.10b) | payapp.create | NEW pay_apps.create_pay_app (schedule of values; billed-to-date) | missing | jobs.html:30:415; opens payapp-new.html |
| `change_order.pco_create` (link, hidden until 3.10b) | change_order.create | NEW change_orders.create_pco (from a field event) | missing | jobs.html:30:6501; opens change-order-new.html |

#### loan.html: Loan detail

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `loan.get` | loan.view | NEW loans.get_loan (schedule, balance) | missing | loan.html:33:398 |
| `loan.update` | loan.manage | NEW loans.update_loan | missing | loan.html:33:763 |
| `loan.bill_now` | bill.create | NEW loans.create_payment_bill | missing | loan.html:33:690 |
| `loan.pay_bill` | payment.make | NEW payments_out.pay_bills | missing | loan.html:33:2183 |
| `loan.draw` | loan.manage | NEW loans.record_draw | missing | loan.html:33:1761 |
| `loan.repay` | loan.manage | NEW loans.record_repayment / extra payment / payoff | missing | loan.html:33:1254 |

#### loans.html: Loans

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `loan.list` | loan.view | NEW loans.list_loans | missing | loans.html:40:32 |
| `loan.create` | loan.manage | NEW loans.create_loan | missing | loans.html:25:342 |
| `loan.update` | loan.manage | NEW loans.update_loan | missing | loans.html:40:3364 |
| `loan.bill_now` | bill.create | NEW loans.create_payment_bill | missing | loans.html:40:3031 |
| `loan.pay_bill` | payment.make | NEW payments_out.pay_bills | missing | loans.html:40:4320 |
| `loan.draw` | loan.manage | NEW loans.record_draw | missing | loans.html:40:4627 |
| `loan.repay` | loan.manage | NEW loans.record_repayment / extra payment / payoff | missing | loans.html:40:3505 |
| `loan.import` | import.run | NEW imports.stage_rows | partly exists | loans.html:40:205 |

#### payapp-detail.html: Pay application detail

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pay_app.get` | project.view | NEW pay_apps.get_pay_app (G702/G703 lines, retainage) | missing | payapp-detail.html:49:24 |
| `pay_app.save_draft` | payapp.create | NEW pay_apps.save_draft | missing | payapp-detail.html:85:258 |
| `pay_app.submit` | payapp.create | approvals.submit_for_approval (generic) + NEW pay_apps.submit | partly exists | payapp-detail.html:85:457 |
| `pay_app.approve` | payapp.approve (sensitive) | approvals.approve (generic) + NEW pay_apps.on_approved | partly exists | payapp-detail.html:64:81 |
| `pay_app.print` | project.view | NEW documents.render_pdf | missing | payapp-detail.html:68:439 |
| `pay_app.bills_in_payapp` | ap.view | NEW pay_apps.list_bills | missing | payapp-detail.html:76:33 |

#### payapp-new.html: New pay application

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pay_app.create` | payapp.create | NEW pay_apps.create_pay_app (schedule of values; billed-to-date) | missing | cg-r35.js:45:49 |
| `pay_app.release_retainage` | retainage.release | NEW retainage.release_customer | missing | pages/wf-pa.js:102:234 |
| `pay_app.waiver_request` | waiver.save | NEW lien_waivers.request / attach | missing | pages/wf-pa-data.js:3:14 |
| `pay_app.print` | project.view | NEW documents.render_pdf | missing | pages/wf-pa.js:20:410 |
| `pay_app.record_response` | payapp.create | NEW pay_apps.record_customer_response | missing | pages/wf-pa.js:170:27 |
| `pay_app.create_invoice` | invoice.create | NEW pay_apps.create_invoice (draft invoice from the pay app) | missing | pages/wf-pa.js:185:242 |

#### payapps.html: Pay applications

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pay_app.list` | project.view | NEW pay_apps.list_pay_apps | missing | payapps.html:21:32 |
| `pay_app.create` | payapp.create | NEW pay_apps.create_pay_app (schedule of values; billed-to-date) | missing | payapps.html:21:505 |
| `pay_app.record_response` | payapp.create | NEW pay_apps.record_customer_response | missing | payapps.html:21:8744 |
| `pay_app.create_invoice` | invoice.create | NEW pay_apps.create_invoice (draft invoice from the pay app) | missing | payapps.html:21:18438 |
| `pay_app.print` | project.view | NEW documents.render_pdf | missing | payapps.html:21:2251 |
| `pay_app.cancel_draft` | payapp.create | NEW pay_apps.cancel_draft | missing | payapps.html:21:6863 |
| `pay_app.approve` | payapp.approve (sensitive) | approvals.approve (generic) + NEW pay_apps.on_approved | partly exists | payapps.html:21:18635 |
| `pay_app.send_back` | payapp.approve (sensitive) | approvals.reject (generic) + NEW pay_apps.send_back | partly exists | payapps.html:22:5069 |
| `sub_pay_app.list` | payapp.subcontractor.view | NEW sub_pay_apps.list | missing | payapps.html:21:32 |

#### pco-approve.html: Approve PCO
_Workflow step page; shares wf-co scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `change_order.get` | project.view | NEW change_orders.get | missing | pages/wf-co.js:19:63 |
| `change_order.approve_pco` | change_order.approve (sensitive) | approvals.approve (generic) + NEW change_orders.approve_pco | partly exists | cg-r35.js:57:174 |

#### pm-home.html: Operations home

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pm_home.home` | project.view | NEW dashboards.pm_home (jobs, approvals waiting, pending COs) | missing | pm-home.html:41:740 |
| `pm_home.start_pricing` (link, hidden until 3.12b) | estimate.create | NEW estimates.start_pricing | missing | pm-home.html:41:2439; opens estimate-new.html |
| `pm_home.send_back` (link, hidden until 3.12b) | estimate.approve (sensitive) | NEW estimates.send_back | missing | pm-home.html:41:2906; opens estimate-approve.html |
| `pm_home.create_po` (link, hidden until 3.11) | po.create | NEW purchase_orders.save_draft | missing | pm-home.html:41:6922; opens purchase-orders.html |
| `pm_home.pull_items` (link, hidden until 3.11) | inventory.pull | NEW pull_tickets.create_ticket | missing | pm-home.html:41:7211; opens pull-tickets.html |
| `pm_home.status_update` | project.manage | NEW jobs.post_update | missing | pm-home.html:41:7076 |

#### pm-materials-settings.html: PM settings (materials)

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `pm_home.settings_save` | project.manage | NEW company_settings.save_pm_materials | missing | pm-materials-settings.html:27:315 |

#### pm-reports.html: Job reports
_Report builder reached from PM; data is wave 7._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.job_reports` | report.job_cost | NEW reports.job_cost_report / wip_schedule | missing | pm-reports.html:95:1368 |
| `report.save` | report.financial | NEW report_layouts.save_layout | missing | pm-reports.html:95:1590 |
| `report.run` | report.financial | NEW reports.run_report (one entry: kind, dates, basis, compare) | missing | pm-reports.html:95:1368 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | pm-reports.html:95:6290 |

#### projects-in-process.html: Projects in process

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `job.list` | project.view | NEW jobs.list_jobs (job_scope filter; project table) | missing | projects-in-process.html:42:32 |
| `job.move_stage` | project.manage | NEW jobs.move_stage | missing | projects-in-process.html:42:3907 |
| `job.close` | project.manage | NEW jobs.close_job (closeout checklist) | missing | projects-in-process.html:42:4150 |
| `pay_app.create` (link, hidden until 3.10b) | payapp.create | NEW pay_apps.create_pay_app (schedule of values; billed-to-date) | missing | cg-r35.js:45:49; opens payapp-new.html |
| `change_order.pco_create` (link, hidden until 3.10b) | change_order.create | NEW change_orders.create_pco (from a field event) | missing | projects-in-process.html:42:4033; opens change-order-new.html |

#### schedule-templates.html: Schedule templates

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `schedule_template.list` | project.view | NEW schedule_templates.list | missing | schedule-templates.html:27:32 |
| `schedule_template.save` | project.manage | NEW schedule_templates.save_template | missing | schedule-templates.html:28:210 |

#### sub-payapp-detail.html: Sub pay app

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `sub_pay_app.get` | payapp.subcontractor.view | NEW sub_pay_apps.get | missing | sub-payapp-detail.html:34:24 |
| `sub_pay_app.save_draft` | waiver.save | NEW sub_pay_apps.save_draft | missing | sub-payapp-detail.html:66:391 |
| `sub_pay_app.approve` | subcontract.approve (sensitive) | approvals.approve (generic) + NEW sub_pay_apps.on_approved | partly exists | sub-payapp-detail.html:39:92 |
| `sub_pay_app.send_back` | subcontract.approve (sensitive) | approvals.reject (generic) + NEW sub_pay_apps.send_back | partly exists | sub-payapp-detail.html:66:277 |
| `sub_pay_app.attach` | payapp.create | NEW attachments.add | missing | sub-payapp-detail.html:39:291 |

#### sub-payapp-new.html: New sub pay app

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `sub_pay_app.save_draft` | waiver.save | NEW sub_pay_apps.save_draft | missing | ui/wf-shared.js:22:64 (shared) |
| `sub_pay_app.submit` | waiver.save | approvals.submit_for_approval (generic) + NEW sub_pay_apps.submit | partly exists | pages/wf-co-data.js:20:140 |
| `sub_pay_app.create_bill` | bill.create | NEW sub_pay_apps.create_bill | missing | cg-r35.js:4:29 |

### Wave 8 CRM and PM

#### case-settings.html: Case settings

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `case.settings_save` | company.settings | NEW cases.save_settings | missing | case-settings.html:12:2685 |

#### case.html: Case

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `case.get` | project.view | NEW cases.get_case | missing | case.html:139:32 |
| `case.activity` | project.manage | NEW cases.save_activity | missing | case.html:139:6640 |
| `case.reopen` | project.manage | NEW cases.reopen (asks for a reason) | missing | case.html:139:997 |
| `case.attach` | project.manage | NEW attachments.add | missing | case.html:139:3489 |
| `case.close` | project.manage | NEW cases.close | missing | case.html:139:942 |

#### cases.html: Cases

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `case.list` | project.view | NEW cases.list_cases | missing | cases.html:14:221 |
| `case.create` | project.manage | NEW cases.create_case | missing | cases.html:14:482 |
| `case.assign` | project.manage | NEW cases.assign | missing | cases.html:14:3079 |
| `case.start` | project.manage | NEW cases.start | missing | cases.html:14:4518 |
| `case.close` | project.manage | NEW cases.close | missing | cases.html:14:1232 |
| `case.reopen` | project.manage | NEW cases.reopen (asks for a reason) | missing | cases.html:14:3325 |
| `case.follow_up` | project.manage | NEW cases.create_follow_up | missing | cases.html:14:12867 |
| `case.export` | project.view | NEW exports.render_table | missing | cases.html:14:1662 |

#### contract-cancel.html: Cancel contract

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `contract.cancel` | project.manage | NEW contracts.cancel_contract (refund deposit, cancellation fee, void draft invoices) | missing | contract-cancel.html:28:278 |
| `contract.cancel_refund_deposit` | payment.receive | NEW customer_refunds.record_refund | missing | contract-cancel.html:28:752 |
| `contract.cancel_fee` | invoice.create | NEW invoices.save_draft | missing | contract-cancel.html:28:3187 |
| `contract.cancel_void_drafts` | invoice.void | ledger.void_document_entry (generic) + NEW invoices.void_invoice | partly exists | contract-cancel.html:28:3416 |

#### contract-templates.html: Contract templates

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `contract.template_list` | project.view | NEW contract_templates.list | missing | contract-templates.html:72:32 |
| `contract.template_save` | contract.approve (sensitive) | NEW contract_templates.save_template | missing | contract-templates.html:72:440 |

#### contracts.html: Contracts

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `contract.list` | project.view | NEW contracts.list_contracts | missing | contracts.html:20:32 |
| `contract.cancel` | project.manage | NEW contracts.cancel_contract (refund deposit, cancellation fee, void draft invoices) | missing | contracts.html:20:6778 |

#### crm-alerts.html: CRM alerts

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `lead.alerts_save` | company.settings | NEW crm_alerts.save_rules | missing | crm-alerts.html:95:8843 |

#### crm-fields.html: CRM custom fields

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `lead.custom_fields_define` | fields.manage (sensitive) | custom_fields.define_field / update_field / deactivate_field | exists | crm-fields.html:95:1687 |
| `lead.custom_fields_get` | project.view | custom_fields.list_fields / get_values | exists | crm-fields.html:12:392 |

#### crm-followups.html: Activities (follow-ups)
_Becomes "Activities" after Batch F (decisions file)._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `lead.activity_list` | project.view | NEW activities.list (Overdue, Today, This week, Later, Done) | missing | crm-followups.html:41:2862 |
| `lead.activity_save` | project.create | NEW activities.save_activity (follow-ups) | missing | pages/crm-followups.js:77:99 |

#### crm-home.html: Sales home

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `lead.home` | project.view | NEW dashboards.sales_home | missing | crm-home.html:41:815 |
| `lead.create` | project.create | NEW leads.create_lead | missing | crm-home.html:41:2173 |
| `estimate.create` (link, hidden until 3.12b) | estimate.create | NEW estimates.create_estimate / request_estimate | missing | crm-home.html:41:3572; opens estimate-new.html |
| `lead.activity_save` | project.create | NEW activities.save_activity (follow-ups) | missing | crm-home.html:41:3849 |
| `lead.import` | import.run | NEW imports.stage_rows (separate approver when "Require approval for lead imports") | partly exists | crm-home.html:41:9593 |

#### crm-pipeline.html: Pipeline

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `lead.list` | project.view | NEW leads.list_leads | missing | crm-pipeline.html:104:1675 |
| `lead.create` | project.create | NEW leads.create_lead | missing | crm-pipeline.html:104:2365 |
| `lead.import` | import.run | NEW imports.stage_rows (separate approver when "Require approval for lead imports") | partly exists | crm-pipeline.html:83:57 |
| `lead.move_stage` | project.create | NEW leads.move_stage (stage history timestamps feed turnover days) | missing | crm-pipeline.html:104:2482 |
| `lead.save_view` | project.view | NEW saved_views.save | missing | crm-pipeline.html:104:7728 |
| `lead.pipeline_create` | company.settings | NEW pipelines.create | missing | crm-pipeline.html:104:8111 |
| `lead.export` | project.view | NEW exports.render_table | missing | crm-pipeline.html:104:4997 |

#### estimate-approve.html: Approve estimate
_Workflow step page; shares wf-est scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.approve` | estimate.approve (sensitive) | approvals.approve (generic) + NEW estimates.approve_margin | partly exists | estimate-approve.html (built by script; no label text found) |
| `estimate.send_back` | estimate.approve (sensitive) | approvals.reject (generic) + NEW estimates.send_back | partly exists | pages/wf-est.js:199:209 |

#### estimate-builder.html: Estimate builder

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.get` | project.view | NEW estimates.get_estimate (revisions) | missing | estimate-builder.html:84:132 |
| `estimate.save_draft` | estimate.create | NEW estimates.save_draft (lines, markup, tax; price card) | missing | estimate-builder.html:84:2347 |
| `estimate.price` | estimate.create | NEW estimates.price (worked out from the cost lines) | missing | estimate-builder.html:84:2601 |
| `estimate.template_save` | estimate.create | NEW estimates.save_template | missing | estimate-builder.html:84:2355 |
| `estimate.print` | project.view | NEW documents.render_pdf | missing | estimate-builder.html:84:7589 |
| `estimate.email` | estimate.create | NEW documents.send_email (email add-on) | missing | estimate-builder.html:88:64 |
| `estimate.send` | estimate.create | NEW estimates.send (moves lead to Proposal sent) | missing | estimate-builder.html:111:7053 |

#### estimate-new.html: New estimate
_Workflow step page; shares wf-est scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.create` | estimate.create | NEW estimates.create_estimate / request_estimate | missing | pages/wf-est.js:73:12 |
| `estimate.save_draft` | estimate.create | NEW estimates.save_draft (lines, markup, tax; price card) | missing | cg-r35.js:95:9 |

#### estimate-price.html: Price the estimate
_Workflow step page; shares wf-est scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.price` | estimate.create | NEW estimates.price (worked out from the cost lines) | missing | pages/wf-est.js:314:408 |
| `estimate.save_draft` | estimate.create | NEW estimates.save_draft (lines, markup, tax; price card) | missing | cg-r35.js:95:9 |

#### estimate-send.html: Price and print
_Workflow step page; shares wf-est scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.send` | estimate.create | NEW estimates.send (moves lead to Proposal sent) | missing | pages/wf-est-data.js:2:60 |
| `estimate.print` | project.view | NEW documents.render_pdf | missing | pages/wf-est.js:147:163 |

#### estimates.html: Estimates

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.list` | project.view | NEW estimates.list_estimates | missing | estimates.html:31:32 |
| `estimate.create` | estimate.create | NEW estimates.create_estimate / request_estimate | missing | estimates.html:25:350 |
| `estimate.assign` | project.manage | NEW estimates.assign_estimator | missing | estimates.html:31:3358 |
| `estimate.approve` | estimate.approve (sensitive) | approvals.approve (generic) + NEW estimates.approve_margin | partly exists | estimates.html:31:13265 |
| `estimate.send_back` | estimate.approve (sensitive) | approvals.reject (generic) + NEW estimates.send_back | partly exists | estimates.html:31:13650 |
| `estimate.revise` | estimate.create | NEW estimates.start_revision | missing | estimates.html:31:5584 |
| `estimate.record_signature` | estimate.create | NEW estimates.record_signature | missing | estimates.html:31:1772 |
| `estimate.send` | estimate.create | NEW estimates.send (moves lead to Proposal sent) | missing | estimates.html:25:414 |
| `estimate.print` | project.view | NEW documents.render_pdf | missing | estimates.html:25:2328 |
| `estimate.export` | project.view | NEW exports.render_table | missing | estimates.html:31:1937 |

#### lead-detail.html: Lead

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `lead.get` | project.view | NEW leads.get_lead (history, stage times, estimates) | missing | lead-detail.html:195:327 |
| `lead.update` | project.create | NEW leads.update_lead | missing | lead-detail.html:196:834 |
| `lead.move_stage` | project.create | NEW leads.move_stage (stage history timestamps feed turnover days) | missing | pages/lead-detail.2.js:4:50 |
| `lead.mark_lost` | project.create | NEW leads.mark_lost (reason, competitor) | missing | pages/lead-detail.3.js:1:6715 |
| `lead.reopen` | project.create | NEW leads.reopen | missing | pages/lead-detail.2.js:8:186 |
| `lead.attach` | project.create | NEW attachments.add | missing | lead-detail.html:195:1309 |
| `lead.activity_save` | project.create | NEW activities.save_activity (follow-ups) | missing | lead-detail.html (built by script; no label text found) |
| `estimate.create` (link, hidden until 3.12b) | estimate.create | NEW estimates.create_estimate / request_estimate | missing | pages/lead-detail.3.js:68:290; opens estimate-new.html |

#### lead-new.html: New lead

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `lead.create` | project.create | NEW leads.create_lead | missing | lead-new.html:118:1035 |
| `lead.email` | project.create | NEW documents.send_email | missing | lead-new.html:118:4533 |

#### pipeline-reports.html: Pipeline reports
_Report builder reached from CRM; data is wave 8._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `report.save` | report.financial | NEW report_layouts.save_layout | missing | pipeline-reports.html:77:268 |
| `report.run` | report.financial | NEW reports.run_report (one entry: kind, dates, basis, compare) | missing | pipeline-reports.html:77:32 |
| `report.export` | report.export | NEW exports.render_table (Excel, with control header) | missing | pipeline-reports.html:77:2180 |

#### service-job.html: Service job
_Workflow step page; shares wf-est scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.get` | project.view | NEW estimates.get_estimate (revisions) | missing | pages/wf-est.js:43:63 |
| `estimate.create` | estimate.create | NEW estimates.create_estimate / request_estimate | missing | pages/wf-est.js:73:12 |

#### service-quote-sign.html: Upload the signed quote
_Workflow step page; shares wf-est scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `estimate.service_quote_sign` | estimate.create | NEW estimates.upload_signed_quote | missing | pages/wf-est-data.js:2:99 |

#### service-settings.html: Service settings
_Workflow step page; shares wf-est scripts._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `service_type.save` | project.manage | NEW service_types.save_type / save_stage | missing | service-settings.html (built by script; no label text found) |

#### service-types.html: Service types
_Overlaps job-type-fields.html._

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `service_type.list` | project.view | NEW service_types.list_types | missing | service-types.html:62:72 |
| `service_type.save` | project.manage | NEW service_types.save_type / save_stage | missing | service-types.html:62:295 |
| `service_type.publish` | project.manage | NEW service_types.publish | missing | service-types.html:62:808 |
| `service_type.reset_sample` | project.manage | NEW service_types.reset_to_sample | missing | service-types.html (built by script; no label text found) |

#### sign-contract.html: Sign contract

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `contract.sign` | contract.approve (sensitive) | NEW contracts.sign (estimate becomes the contract; job created) | missing | sign-contract.html:77:36 |

### Wave 9 AI

#### playbook-page.html: Playbook page

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `playbook.get` | playbook.view | NEW playbook.get_page | missing | playbook-page.html:90:152 |
| `playbook.save_page` | playbook.rules | NEW playbook.save_page (draft) | missing | playbook-page.html:90:1004 |
| `playbook.publish` | playbook.rules | NEW playbook.publish | missing | playbook-page.html:90:650 |
| `playbook.mark_reviewed` | playbook.rules | NEW playbook.mark_reviewed | missing | playbook-page.html:90:1641 |
| `playbook.restore` | playbook.rules | NEW playbook.restore_version | missing | playbook-page.html:90:22913 |

#### playbook-rules.html: Playbook rules

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `playbook.rule_save` | playbook.rules | NEW playbook.save_rule | missing | playbook-rules.html:50:21157 |
| `playbook.rule_toggle` | playbook.rules | NEW playbook.set_rule_active | missing | playbook-rules.html:50:2418 |
| `playbook.rule_delete` | playbook.rules | NEW playbook.delete_rule | missing | playbook-rules.html:50:5903 |

#### playbook.html: Playbook (home)

| Action | Permission | Service on main | Status | Mockup does it at |
|---|---|---|---|---|
| `playbook.list` | playbook.view | NEW playbook.list_pages (ai/menu read_playbook_page uses a stand-in) | missing | playbook.html:28:91 |
| `playbook.mark_reviewed` | playbook.rules | NEW playbook.mark_reviewed | missing | playbook.html:28:3025 |

### Non-product pages that carry rows

Pages whose class in section A is not `product`. The converter skips them and their rows.

| Page | Class | Why |
|---|---|---|
| dashboard-builder.html | duplicate | Near-duplicate of dashboards-view.html; plan section 10 drops it by name (merge into one page with a mode). |

### API-layer actions (called by every page, not listed per page)

These are part of the API layer, not of any one page. They are built in modules/api/actions.py. A page calls them through
the shared helpers (`shared/api.js`), never directly.

| Action | Permission | Service | Used by |
|---|---|---|---|
| `session.capabilities` | - | authz.is_allowed, once per registered action (before sign-in it returns no actions) | every page, through the shared capability helper (wiring plan 3B) |
| `task.cancel` | - | (API layer: stops a long call between steps) | the shared long-call helper (spike notes 2f) |

### Placements (2026-12-05)

Page moves. The converter's tables hold them (`PAGE_SUB_PHASE`); a test checks this list against the registry.

| Page | From | To | Why |
|---|---|---|---|
| inventory-item.html | 3.3 | 3.11 | every action but `item.get` was stock; the stock side is 3.11 (all ten moved with it) |
| service-job.html | 3.12a | 3.12b | wf-est step page; its parent flow is estimating |
| service-quote-sign.html | 3.12a | 3.12b | wf-est step page; a signed quote is an estimate |
| service-settings.html | 3.12a | 3.12b | wf-est step page |
| jobs.html | 3.10a | 3.3 | owner answer 2: the minimal job record needs a list in 3.3 (`job.list`, `job.export`, `job.update`) |
| dashboard-builder.html | 3.8 | dropped | duplicate of dashboards-view.html (non-product page) |

Action moves (47): the review's 44 plus owner answer 2's three. A test checks each row's sub-phase against the registry.

| Action | From | To | Why |
|---|---|---|---|
| `invoice.save_draft` | 3.3 | 3.6 | invoices are 3.6 |
| `receipt.record` | 3.3 | 3.6 | receive payment is 3.6 |
| `customer.print_statements` | 3.3 | 3.6 | statements are 3.6 |
| `deposit.save` | 3.3 | 3.6 | make a deposit is 3.6 |
| `estimate.create` | 3.3 | 3.12b | estimates are 3.12b |
| `estimate.get` | 3.12a | 3.12b | follows the wf-est page move |
| `estimate.service_quote_sign` | 3.12a | 3.12b | follows the wf-est page move |
| `pay_run.create_draft` | 3.3 | 3.5 | pay runs are 3.5 |
| `vendor.request_refund` | 3.3 | 3.5 | refund requests are 3.5 |
| `pay_run.release_retainage` | 3.3 | 3.10b | retainage is 3.10b |
| `bank_rec.start` | 3.3 | 3.7 | reconciliation is 3.7 |
| `transfer.save` | 3.3 | 3.7 | transfers are 3.7 |
| `bank_account.import` | 3.3 | 3.7 | statement import is 3.7 |
| `item.receive` | 3.3 | 3.11 | stock side and POs are 3.11 |
| `item.pull` | 3.3 | 3.11 | stock side |
| `item.create_po` | 3.3 | 3.11 | POs are 3.11 |
| `item.get` | 3.3 | 3.11 | follows inventory-item.html |
| `item.adjust` | 3.3 | 3.11 | follows inventory-item.html |
| `item.count` | 3.3 | 3.11 | follows inventory-item.html |
| `item.transfer` | 3.3 | 3.11 | follows inventory-item.html |
| `item.labels` | 3.3 | 3.11 | follows inventory-item.html |
| `item.export_ledger` | 3.3 | 3.11 | follows inventory-item.html |
| `item.attach` | 3.3 | 3.11 | follows inventory-item.html |
| `change_order.pco_create` | 3.10a | 3.10b | change orders are 3.10b |
| `pay_app.create` | 3.10a | 3.10b | pay apps are 3.10b |
| `pay_app.list` | 3.10a | 3.10b | pay apps are 3.10b |
| `pay_app.print` | 3.10a | 3.10b | pay apps are 3.10b |
| `pay_app.waiver_request` | 3.10a | 3.10b | pay apps are 3.10b |
| `po.save_draft` | 3.10a | 3.11 | POs are 3.11 (owner 12/03 answer 8) |
| `delivery.receive` | 3.10a | 3.11 | deliveries are 3.11 |
| `pm_home.create_po` | 3.10a | 3.11 | POs are 3.11 |
| `pm_home.pull_items` | 3.10a | 3.11 | pulls are 3.11 |
| `pm_home.start_pricing` | 3.10a | 3.12b | estimate action |
| `pm_home.send_back` | 3.10a | 3.12b | estimate action |
| `job.log_case` | 3.10a | 3.12a | cases are 3.12a |
| `job.cancel_contract` | 3.10a | 3.12b | contracts are 3.12b |
| `po.create_bill` | 3.5 | 3.11 | 'New bill from a PO' is 3.11 (owner 12/03 answer 8) |
| `bill.match_check` | 3.5 | 3.11 | PO matching and tolerance are 3.11 |
| `bill.override_match` | 3.5 | 3.11 | PO matching and tolerance are 3.11 |
| `capture.add_serials` | 3.5 | 3.11 | serials are received stock |
| `company.create_sample` | 3.1 | 3.9 | plan 3.9: Create sample company |
| `session.preferences_save` | 3.1 | 3.2 | plan 3.2: the user-preference service |
| `period.reopen` | 3.8 | 3.4 | 3.4 scope: periods and partial locks (also on period-lock.html) |
| `period.unlock_area` | 3.8 | 3.4 | 3.4 scope: periods and partial locks (also on period-lock.html) |
| `job.list` | 3.10a | 3.3 | owner answer 2 |
| `job.export` | 3.10a | 3.3 | owner answer 2 |
| `job.update` | 3.10a | 3.3 | owner answer 2 (a minimal status change) |


### Pages with no actions of their own

| Page | Class | Why |
|---|---|---|
| ai_mode_active.html | redirect or retired | Redirects to dashboard.html?ai=active (INT-440). |
| ai_mode_idle.html | redirect or retired | Redirects to dashboard.html?ai=idle. |
| all-pages.html | demo-only | Mockup contents page (plan section 3C: removed). |
| dashboards.html | duplicate | Only an iframe (dbxf) hosting dashboards-view.html; replace with the view page. |
| field-final-billing.html | redirect or retired | Retired per pages/field-final-billing-forward.js, not loaded by any page here. |
| field-look-ahead.html | redirect or retired | Retired per pages/field-retired-forward.js (Look-ahead is a filter of the job schedule); the script is not loaded here. |
| field-punch.html | redirect or retired | Retired per pages/field-retired-forward.js; the script is not loaded here. |
| index.html | demo-only | Mockup contents page (plan section 3C: removed). |
| job-payapps.html | redirect or retired | Retired per pages/job-payapps-forward.js, but that script is not loaded by any page here; the 197-line page is still live in the candidate. |
| pay-bills.html | redirect or retired | pages/pay-bills.js does location.replace to bills.html; the 600 KB body is dead. |
| report-pieces.html | demo-only | Component gallery; not a product screen. |
| sales-site.html | demo-only | Not an app screen. |
| workflow-pieces.html | demo-only | Component gallery; not a product screen. |

