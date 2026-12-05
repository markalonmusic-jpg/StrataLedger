# Starter role templates

Status: **APPROVED by the owner on 2026-11-11** (decision S6), with the answers in section 4. `create_company`
seeds these roles in every new company built from a template or a CSV chart; a subsidiary that copies its parent
gets the parent's roles instead (S7). The code is `modules/services/role_templates.py`;
`tests/test_role_templates.py` checks it against the tables below, so change both together.

Sensitive codes (marked `*` in the registry) are never part of None / View / Standard / Full. They are listed
separately in section 3. Approval limits (`approval_limit`) are not set by any template: the Controls page asks
for them when a company turns approvals on. Admin is fixed and holds all 92 codes; `addon.manage` (HA5), `fields.manage` (custom fields, STOP C, owner 2026-11-18) and `user.reset_password` (PW3, step 2.8a) are held by Admin and the Master only; `capture.draft` and `playbook.rules` ("AI and vendor enablers", 2026-12-02) are in no template, so only Admin holds them unless a user is granted one. `bank.feed`, `bank.reconcile` and `bank.rule_create` are held by Controller and Accountant (Banking row, owner 2026-12-03 20:00).

## 1. What each level means, by module

| Module | View | Standard (includes View) | Full (includes Standard) |
|---|---|---|---|
| Company | none | `company.backup` | `company.settings`, `company.users.manage`, `company.roles.manage`, `company.create` |
| Periods | `period.view` | `period.close` | (reopen is sensitive, section 3) |
| Ledger | `ledger.view` | `je.create`, `je.post`, `je.reverse` | `account.manage` |
| Customers / AR | `ar.view` | `customer.manage`, `invoice.create`, `invoice.send`, `payment.receive`, `credit_memo.create` | `invoice.void` |
| Vendors / AP | `ap.view` | `vendor.manage`, `bill.create`, `payment.make`, `waiver.save`, `vendor_document.save` | `bill.void` |
| Purchasing | `po.view` | `po.create`, `receiving.stock` | `receiving.jobsite` |
| Inventory | `inventory.view` | `inventory.pull`, `inventory.count` | `inventory.adjust` |
| Projects / CRM | `project.view` | `estimate.create`, `change_order.create` | `project.create`, `project.manage` |
| Pay applications | none | `payapp.create` | `retainage.release` |
| Fixed assets | `asset.view` | `asset.create`, `depreciation.run` | `asset.dispose` |
| Loans | `loan.view` | `loan.manage` | same as Standard |
| Time | none | `time.enter` | same as Standard |
| Imports | none | `import.run` | same as Standard |
| Reports | `report.financial` | `report.job_cost` | `report.export` |
| AI | none | `ai.use` | `ai.settings` |
| Banking | none | `bank.feed`, `bank.reconcile`, `bank.rule_create`, `bank.import_edit` | same as Standard |
| Money | `money.view` | none | same as Standard |

## 2. The roles (None / View / Standard / Full)

| Module | Controller | Accountant | AP Clerk | AR Clerk | General Manager | Project Manager | Warehouse | Foreman | Payroll | Sales | Viewer |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Company | Standard | None | None | None | None | None | None | None | None | None | None |
| Periods | Standard | Standard | None | None | View | None | None | None | View | None | View |
| Ledger | Full | Full | None | None | View | None | None | None | View | None | View |
| Customers / AR | Full | Standard | None | Standard | View | None | None | None | None | View | View |
| Vendors / AP | Full | Standard | None | None | View | View | None | None | None | None | View |
| Purchasing | Standard | View | None | None | Standard | Standard | View | None | None | None | View |
| Inventory | View | View | None | None | View | View | Standard | None | None | None | View |
| Projects / CRM | View | View | None | None | Full | Standard | None | View | None | Standard | View |
| Pay applications | Standard | None | None | None | Standard | Standard | None | None | None | None | None |
| Fixed assets | Full | Standard | None | None | None | None | None | None | None | None | View |
| Loans | Full | View | None | None | None | None | None | None | None | None | View |
| Time | None | None | None | None | None | Standard | None | Standard | Standard | None | None |
| Imports | Standard | Standard | None | None | None | None | None | None | Standard | None | None |
| Reports | Full | Standard | None | None | Standard | Standard | None | None | View | None | Standard |
| AI | Standard | Standard | None | None | Standard | None | None | None | None | None | None |
| Banking | Standard | Standard | None | None | None | None | None | None | None | None | None |
| Money | View | View | View | View | View | View | None | None | View | None | None |

Exact extra codes (on top of the levels above)
- Controller: `payapp.subcontractor.view`.
- AP Clerk: `vendor.manage`, `bill.create`, `ap.view`, `po.create`, `po.view`, `waiver.save`, `vendor_document.save`, `payapp.subcontractor.view`. Cannot approve or pay.
- Foreman: `receiving.jobsite`.
- Project Manager: `project.manage`, `project.create`, `payapp.subcontractor.view` (its assigned projects only, by scope; a job a PM creates is
  to be assigned to that PM, a planning reading for the project service; `project.create` added by the owner 2026-12-01 15:20).
- Warehouse: `receiving.stock`.
- Sales: `customer.manage`, `invoice.create` (draft invoices only: no `invoice.send` or `invoice.void`).

Project scope: Project Manager and Foreman are **Assigned** (only their projects); every other role is **All**.
The General chart template omits Project Manager, General Manager, Warehouse and Foreman (S6).

## 3. Sensitive permissions, per role (Yes = granted)

| Code | Controller | Accountant | AP Clerk | AR Clerk | General Manager | Project Manager | Warehouse | Foreman | Payroll | Sales | Viewer |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `period.lock` | Yes | | | | | | | | | | |
| `period.reopen` | Yes | | | | | | | | | | |
| `year.reopen` | Yes | | | | | | | | | | |
| `bank.unreconcile` | Yes | | | | | | | | | | |
| `company.restore` | | | | | | | | | | | |
| `addon.manage` | | | | | | | | | | | |
| `fields.manage` | | | | | | | | | | | |
| `user.reset_password` | | | | | | | | | | | |
| `je.approve` | Yes | | | | | | | | | | |
| `je.reclassify` | Yes | Yes | | | | | | | | | |
| `bill.approve` | Yes | | | | Yes | Yes | | | | | |
| `bill.override_match` | Yes | | | | | | | | | | |
| `payment.approve` | Yes | | | | | | | | | | |
| `payment.release_hold` | Yes | | | | | | | | | | |
| `po.approve` | Yes | | | | Yes | Yes | | | | | |
| `subcontract.approve` | | | | | Yes | Yes | | | | | |
| `estimate.approve` | | | | | Yes | | | | | | |
| `change_order.approve` | | | | | Yes | Yes | | | | | |
| `contract.approve` | | | | | Yes | | | | | | |
| `payapp.approve` | Yes | | | | Yes | | | | | | |
| `asset.approve` | Yes | | | | | | | | | | |
| `time.approve` | | | | | Yes | Yes | | | Yes | | |
| `import.approve` | Yes | | | | | | | | | | |
| `payroll.view` | Yes | | | | | | | | Yes | | |
| `payroll.import` | | | | | | | | | Yes | | |
| `view.tax_ids` | Yes | | | | | | | | | | |
| `view.bank_details` | Yes | | | | | | | | | | |
| `audit.view` | Yes | | | | | | | | | | |
| `ledger.verify` | Yes | | | | | | | | | | |

## 4. Owner's answers (2026-11-11)
1. Controller holds both `period.reopen` and `year.reopen` (decision L7 amended). Reopening a closed year needs
   two confirmations in the UI and a typed year name (see L7 amended in the decisions record).
2. Accountant also edits the chart: Ledger is Full (adds `account.manage`).
3. Payroll imports are approved by the Controller (`import.approve`); Payroll imports but does not approve.
4. Sales creates draft invoices (`invoice.create`) but cannot send or void them.
5. No approval limits in the templates; the Controls page asks for limits when a company turns approvals on.
6. Added on 2026-11-11 after review: Warehouse gets `receiving.stock` and Project Manager gets
   `project.manage`, as exact extra codes (section 2).
7. Added on 2026-12-01 15:20: Project Manager gets `project.create`, so a PM can create jobs (section 2). Project
   scope stays Assigned. `project.create` is not sensitive, so section 3 does not change.

- **Amendment 2026-12-02 (owner 07:15):** every starter role holds `capture.draft` (the assistant's Capture inbox
  draft code), Viewer included; posting rights are unchanged. Roles an Admin creates later get it from the role
  service (a planning reading for when that service is built).

- **Amendment 2026-12-03 (services-only boundary B1; owner decisions 12/03 18:05, the 11/14 money rule):** six new
  codes, none sensitive. `money.view` (Reports) is the Money row above: View for the finance roles (Controller,
  Accountant, AP Clerk, AR Clerk, Payroll) and for General Manager and Project Manager (planning reading, they approve
  and manage job costs), and None for Sales, Foreman, Warehouse and Viewer. `bank.import_edit` replaces the `import.run`
  stand-in for the bank-line card and the Capture inbox click, `playbook.view` replaces the `ai.use` stand-in, and
  `bank.rule_create` follows `bank.feed`; who holds those three is set in the 20:00 amendment below. `waiver.save` and
  `vendor_document.save` replace the `bill.create` and `vendor.manage` stand-ins for waivers, sub draws and vendor
  documents, so they sit beside them (Controller, Accountant, AP Clerk). `money.view` and `playbook.view`
  are on `AGENT_ALLOWED` (the assistant reads only what the person it runs as may see); the other four are a person's
  click and never the assistant's own write.

- **Amendment 2026-12-03 20:00 (owner, B1 follow-up):** the Banking row gives Controller and Accountant `bank.feed`, `bank.reconcile`, `bank.rule_create` and `bank.import_edit` (Admin and the Master keep every code). Payroll loses `bank.import_edit` and keeps `import.run` for its own payroll imports. `playbook.view` is held by every role, like `capture.draft`; editing Playbook stays with the per-user `playbook.rules` switch. `money.view` is unchanged. This replaces the B1 amendment's lines on `bank.rule_create`, `bank.import_edit` (Payroll) and `playbook.view`.

- **Amendment 2026-12-05 (owner 12/04 06:35, patch 14):** the three codes the mockup role data already uses are added. `period.lock` (Periods: lock a period ahead of its close) is a sensitive code held by the Controller (section 3). `je.reclassify` (move posted lines to another job, account or dimension by a reversing entry) is a sensitive code held by the Controller and the Accountant (section 3; the patch's draft put it in the Ledger Standard level, but the owner made it sensitive at 12/05 01:50, and sensitive codes are never part of a level). `payapp.subcontractor.view` (the Subcontractor tab on Pay apps, Q-W9, INT-493) is an exact extra code for Controller, AP Clerk and Project Manager. Admin and the Master hold all three. Owner 12/05 01:50: `period.lock` and `je.reclassify` are sensitive, so the assistant may never use them and they need a person's own sign-in; `payapp.subcontractor.view` is not sensitive, so like every non-sensitive view code the assistant may read it when the person it runs as holds it. The registry, the baseline's permission rows and `role_templates.py` carry the three codes (branch `fix/role-codes`).
