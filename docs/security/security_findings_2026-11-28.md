# Security findings, 2026-11-28

Source: the Melara security audit of this repo at HEAD `0fe9e21` (C:\Users\marka\Strata_Teams\docs\melara_security_audit_2026-11-28.md,
read-only review, no tests run). Owner rules: C:\Users\marka\Strata_Teams\docs\owner_decisions_2026-11-22.md, entries 2026-11-28 00:15, 00:40 and 00:50 (the 00:50
entry replaces the 00:40 AA-02 and DP-02 lines). Docs only: no code, test, data or schema changed by this file. No credential or key value appears here or is to be recorded.
Related design: docs/replan_2.9/area_18_admin_security_audit.md (admin and security areas, owner-approved), docs/audit_readiness_design.md
(keys and ledger chain), docs/password_recovery_design.md, docs/roles_permissions_design.md.

Severity is the audit's. Status of every finding below: OPEN. "Test to add later" names a test that does not exist yet and says what it
proves; names are proposals. Paths are relative to this repo unless marked Mockups (C:\Users\marka\StrataLedger_mockups).

## a. Findings

### Data protection and key recovery (DP)

| ID | Severity | Issue | Files | Fix | Test to add later | Status |
|---|---|---|---|---|---|---|
| DP-01 | High (observed) | Dev master DB, company ledger and backups carry Windows ACLs that let `CodexSandboxUsers` (and unresolved principals) read or modify them | `config.py` 28-56; `modules/database.py` 179-205; `modules/services/companies.py` 412-438 | Today: owner machine action (section d). Product fix: installer-set Windows folder permissions on the data, master, backup and key folders (only the Windows accounts that use Melara, plus Administrators and SYSTEM) and a start-up check that warns when they are readable more widely (rule b2) | `test_folder_permission_check.py`: the start-up check reports a folder whose ACL grants read to a group outside the allowed set, and stays quiet when only the allowed accounts, Administrators and SYSTEM have access (temporary folder, stubbed ACL reader) | OPEN |
| DP-02 | High (conditional on master-file access) | Installation key has a machine-scope DPAPI copy, so another local Windows user who can read the master can unwrap signing keys | `modules/platform_support.py` 19-23, 50-53, 210-228; `modules/services/key_store.py` 109-122, 143-161, 264-274, 299-309 | Owner rule b2 (00:50): keep machine-scope DPAPI as designed (docs/audit_readiness_design.md, K1); every Windows account on the PC opens Melara. The risk is closed by folder permissions plus the start-up check (see DP-01), not by per-account keys. Accepted limit: a local user who can read the master and run code can unwrap the key | same test as DP-01; the existing key-recovery tests stay green (no change to key wrapping) | OPEN |
| DP-03 | Medium (service-only) | Restore checks SHA-256 and integrity but not original company, database kind, schema or a trusted checkpoint before replacing the target | `modules/database.py` 275-327; `modules/services/companies.py` 393-405 | Bind each backup manifest to installation, company, kind, schema version, digest and checkpoint; verify before replacing; keep the original until the new file validates | `test_restore_binding.py`: a valid backup of company B refused for company A before the target is touched; wrong kind and wrong schema refused; the original survives a failed restore | OPEN |
| DP-04 | Medium | Backups and Master exports are full SQLite copies; account and contact fields (bank values as text) are readable to anyone who opens the copy | `modules/database.py` 179-205; `modules/services/companies.py` 408-438; `migrations/001_company.sql` 1332-1339; `migrations/001_master.sql` 70-86, 492-573 | Restrict ACLs on backup and export folders (owner action, section d); decide field-level protection for bank values (planning, not decided) | `test_backup_export_contents.py`: documents which sensitive columns a backup holds (an explicit list that changes only on purpose) | OPEN |
| DP-05 | Medium (concurrent recovery) | Recovery verifies the code hash before the write transaction and does not re-check it under the lock; two requests can both pass and the later commit overwrites | `modules/services/auth.py` 261-286, 337-353 | Atomic compare-and-set on the verified recovery state | `test_recovery_concurrent.py`: two simultaneous recoveries with the same code (threading.Barrier); exactly one succeeds, the other is refused, password, code and key wrap stay consistent | OPEN |
| DP-06 | Medium | Company-settings audit triggers copy full company tax IDs and permit numbers into audit JSON (contact triggers already mask) | `migrations/001_company.sql` 3524-3540, 3587-3602, 3645-3653, 4198-4338 | Mask to the last four in new audit payloads; keep what existing records require (baseline edit, tests first) | `test_audit_masking.py`: a company-settings change logs a masked tax ID and permit number | OPEN |
| DP-07 | Low (operational) | Key rotation and checkpoint writes commit in two transactions (master, company); a failure between them leaves a visible mismatch | `modules/services/ledger_keys.py` 37-55; `modules/services/ledger_verify.py` 531-570 | Record an explicit pending state and show reconciliation status; make the step retryable | `test_key_rotation_retry.py`: a forced failure between the two commits leaves a pending, retryable operation, and the retry reaches a consistent state | OPEN |

### Untrusted files and add-ons (UF)

| ID | Severity | Issue | Files | Fix | Test to add later | Status |
|---|---|---|---|---|---|---|
| UF-01 | High (mockups) | Bank feed and import wizard keep real imported rows in browser storage that survives sign-out and persona change | Mockups `pages/bank-feed.js` 24-30, 281-307; `pages/bank-mock.js` 15-16; `pages/import-wizard.js` 31, 93-102, 117-123; `ui/shell-main.js` 297-299 | Requirement for the real app (section c). Mockups: synthetic data only, never import a real client's file | real app: `test_no_import_retention`: nothing from an import survives sign-out or company switch | OPEN |
| UF-02 | Medium (mockups) | XLSX import has no expanded-size, cell-count or column bound; CSV and XML parse whole files | Mockups `pages/import-wizard.js` 37-58, 75-82, 112-118 | Requirement for the real app: limits on bytes, expanded bytes, rows, cells, column index | real app: oversize and high-expansion inputs stop at the stated limits | OPEN |
| UF-03 | Medium (desktop) | Chart wizard reads the whole CSV before the 50,000-row cap applies | `modules/views_new_company.py` 347-364; `modules/services/csv_table.py` 13, 38-74; `modules/services/chart_templates.py` 59-83 | Bounded read; never log file contents on error | `test_csv_bounded_read.py`: a file over the byte cap is refused without reading it all, and the error text holds no file content | OPEN |
| UF-04 | Medium (add-on trust) | Python add-ons run with process privileges; source runs skip the frozen-build ACL gate; no code signature check | `modules/services/addons.py` 69-95, 124-158; `modules/services/hooks.py` 11-19, 115-121, 156-165; `modules/database.py` 597-631 | Load only approved, integrity-checked packages from a protected folder; treat add-ons as trusted code | `test_addon_integrity.py`: a package with a changed file or a writable folder is refused in source and frozen modes | OPEN |
| UF-05 | Medium (mockups) | Case descriptions and import samples rendered as raw HTML; tax ID mask unescaped | Mockups `cases.html` 14; `pages/cases.3.js` 2-13; `pages/case.1.js` 1-3; `case.html` 2, 139; `pages/import-wizard.js` 36, 61, 69-82 | Requirement for the real app: render user text as text, mask samples | real app: markup typed into a case shows as text | OPEN |
| UF-06 | Medium (mockups) | List exports do not protect text cells from spreadsheet formulas | Mockups `pages/bank-feed.js` 26-30, 183-186; `bank-feed.html` 64, 67; `ui/r32-listbar.js` 62-67, 125-137 | Requirement for the real app: prefix or quote cells starting `= + - @`; numbers exported as numbers | real app: an exported description beginning `=` opens as text | OPEN |
| UF-07 | Medium (publishing) | The loopback mock server serves the whole mockups root; no framing restriction; two pages lack the CSP | Mockups `serve_mockups.py` 13-26, 37-42; `dashboard-builder.html` 4-7; `dashboards-view.html` 4-5; `import-wizard.html` 2 | Restrict the document root to approved assets; add a frame restriction header; same CSP on every page | Mockups `static_checks.py`: every page carries the CSP; server refuses paths outside the allow-list | OPEN |
| UF-08 | Low (mockups) | Payflow frame receiver trusts the sending window and loosely checks message shape | Mockups `payflow.js` 562-577, 587-593 | Bind to the expected frame; validate each message shape | Mockups probe: a message from another window is ignored | OPEN |

### Dependencies and release integrity (DR)

| ID | Severity | Issue | Files | Fix | Test to add later | Status |
|---|---|---|---|---|---|---|
| DR-01 | Medium | Launchers call bare `pythonw`, so any interpreter Windows resolves runs the app; audited interpreter had older security releases available | `StrataLedger.bat` 2-3; `LibreBase.bat` 2-3; `launch_ledger.vbs` 3-5; `app_strata.pyw` 349-366 | Pin the supported interpreter and check it at start-up | `test_launcher_interpreter.py`: the launcher refuses an unsupported Python and SQLite version | OPEN |
| DR-02 | Medium | Lower-bound requirements; no hashes, lockfile, SBOM, installer recipe, signing or release workflow | `requirements.txt` 1-4; `requirements-dev.txt` 1-5; `tools/check_frozen_crypto.py` 36-47 | Hash-pinned lockfile; inventory from the real package; signed build | `test_requirements_pinned.py`: every runtime requirement is pinned with a hash | OPEN |
| DR-03 | Low | Fonts download at start-up from a fixed URL with no digest or per-file expanded-size check | `modules/font_loader.py` 21-25, 30-62, 78-98 | Bundle verified fonts, or pin digest and sizes | `test_font_loader_digest.py`: a font archive with a wrong digest or an oversized member is refused | OPEN |

### Accounting integrity (AI)

| ID | Severity | Issue | Files | Fix | Test to add later | Status |
|---|---|---|---|---|---|---|
| AI-01 | High | Legacy payroll, billing, customer and profile views open SQLite directly, bypassing `authorize` and the audit transaction | `modules/views_payroll.py` 62-76; `modules/views_billing.py` 274-319, 510-545; `modules/views_wizard.py` 39-69; `modules/views_user_profile.py` 126-135; `modules/database.py` 30-40; `modules/services/tx.py` 27-50, 73-90 | Phase 1: route through services with the per-company role, or switch the view off until rebuilt | extend `tests/test_static_rules.py`: no view outside `CONNECT_ALLOW_LIST` opens a connection, and the allow-list loses these four files | OPEN |
| AI-02 | Medium | Partial area locks (Journal, Payroll and others) are stored but not enforced on the journal posting path or legacy payroll write | `migrations/001_company.sql` 1696-1708, 3910-3920; `modules/services/ledger.py` 312-319, 884-905; `modules/services/payments.py` 123-134, 174-178; `modules/views_payroll.py` 62-76 | Phase 3: one check at every write entry point (rule INV-PL1, section e) | `test_area_locks_all_entry_points.py` (section e) | OPEN |
| AI-03 | Medium | Triggers enforce balance, period, numbering and immutability but not authorization or the cryptographic seal; raw file writes are outside the trust boundary | `modules/services/ledger.py` 688-715, 884-905, 927-950; `migrations/001_company.sql` 473-477, 1696-1756, 1778-1840; `modules/services/ledger_verify.py` 123-155, 271-293 | Keep raw writes outside the boundary; run the verifier on schedule and before assurance copies | `test_verify_detects_raw_write.py`: a row inserted with raw SQL is reported by the verifier | OPEN |
| AI-04 | Medium | Verification covers journal entries, lines and dimensions only; bank-rec linkage is outside the line hash; rollback detection needs a surviving later checkpoint | `modules/services/ledger_chain.py` 33-50, 111-142, 148-214; `modules/services/ledger_verify.py` 276-293, 310-338; `modules/database.py` 179-205; `modules/services/companies.py` 412-438 | Document the exact coverage; verify before making backups meant as assurance; keep a checkpoint outside the files replaced together | `test_verify_coverage_documented.py`: the coverage list in the docs matches what the verifier checks | OPEN |
| AI-05 | Low (operational) | Period close commits before its signed checkpoint is recorded; a signing or mirroring failure leaves a closed period with no checkpoint | `modules/services/periods.py` 356-368; `modules/services/ledger_verify.py` 487-509, 531-570 | Record a retryable pending state shown apart from the closure | `test_period_close_checkpoint_retry.py`: a forced checkpoint failure leaves the period closed with a visible pending checkpoint, and the retry completes it | OPEN |

### Authentication and authorization (AA)

| ID | Severity | Issue | Files | Fix | Test to add later | Status |
|---|---|---|---|---|---|---|
| AA-01 | High | Sidebar and views use the login identity's global legacy role after a company opens; a broad role in A can expose B's protected views; assistant panel opens billing on its own | `app_strata.pyw` 54-61, 252-276, 377-383, 743-746; `modules/views_registry.py` 63-73, 97-105; `modules/views_wizard.py` 458-482; `modules/views_payroll.py` 62-76 | Phase 1: capabilities for the open company; services check at the point of use | `test_two_company_roles.py`: a person with Admin in A and view-only in B cannot reach B's protected views or writes, by sidebar or assistant | OPEN |
| AA-02 | High (service-only) | A company user manager can reset the global login of a non-admin who works in a shared company | `modules/services/users.py` 85-115, 292-307 | Owner rule b1 (00:50): a company Admin may reset only a user who belongs to that one company; a user in 2 or more companies is reset only by the Master or with their own recovery code; checked at reset time | `test_global_password_reset.py`: Summit's Admin resets Ana (Summit only) and she must change the password at next sign-in; the same Admin is refused for Jamie (Summit and Westline); an Admin is refused for Ana once she has joined a second company; the Master can reset both; the Admin can still remove Jamie from Summit; Westline access is untouched; a reset ends the user's open sessions | OPEN |
| AA-03 | Medium | Signed-out launcher and staff picker disclose company names and codes; a picker runs schema handling on a chosen path before login | `app_strata.pyw` 161-202, 349-366; `modules/views_new_user.py` 14-22, 86-89; `modules/services/companies.py` 38-55; `modules/database.py` 458-479 | Phase 2: nothing listed and no file or schema action until signed in and permitted | extend `tests/test_signin_privacy.py`: nothing about companies is available before login | OPEN |
| AA-04 | Medium | Archiving sets `is_archived`, but ongoing authorization checks `is_active` only; the registry has no unique ledger-file binding | `modules/services/companies.py` 38-55, 393-405; `modules/services/authz.py` 366-429; `migrations/001_master.sql` 58-68 | Phase 2: recheck archive status on every protected call; unique canonical ledger path per company (baseline edit, tests first) | `test_archive_ends_sessions.py` and `test_unique_ledger_path.py` | OPEN |
| AA-05 | Medium (cloud-readiness) | Approval code reads request state before authorizing and returns different outcomes for missing and closed requests; submit trusts caller-supplied record metadata | `modules/services/approvals.py` 130-179, 187-226, 454-464; `modules/services/ledger.py` 516-573, 820-849; `modules/services/context.py` 20-29 | Requirement for the hosted version (section c): authorize the record first; derive amount, creator and project on the server | hosted: allowed and denied operations with independent company accounts | OPEN |
| AA-06 | Medium (policy) | Contact update and deactivation accept either customer or vendor permission without checking the contact's role | `modules/services/contacts.py` 71-80, 199-235 | Owner rule b3: permission matches the contact's role; role-specific fields need the matching permission; same for deactivation. Settled by area 18 Q11 answer A | `test_contact_role_permission.py`: customer manager refused on a vendor-only contact and its bank details; both-role contact shared fields open to either permission | OPEN |
| AA-07 | Low | No idle expiry or credential version; an old session survives a password change; legacy views skip fresh checks; some dialogs show raw errors and paths | `modules/services/auth.py` 62-74, 388-456; `app_strata.pyw` 252-269, 305-312, 681-703 | Phase 2: password change and archive end open sessions; idle lock; generic refusal text | `test_session_revocation.py`: after a password change the old session is refused | OPEN |

## b. Owner rules that settle findings

1. **AA-02, global password reset (owner 2026-11-28 00:50, replaces the 00:40 wording).** PW3 (2026-11-11) stays for single-company users: a
   company's Admin can reset the password of someone who belongs ONLY to that company. Anyone who belongs to two or more companies can be
   reset only by the Master, or with their own recovery code. The check runs when the reset happens, so a person who has since joined a second
   company is refused. A company Admin can still remove a person from their own company. Example: Summit's Admin resets Ana (Summit only) but
   not Jamie (Summit and Westline). The 00:40 line "even for someone who works only in their company" was planning's wording and is withdrawn.
   A Master reset forces a password change at next sign-in and ends that user's open sessions (planning reading, owner may correct).
   Amended in docs/password_recovery_design.md and docs/decisions_2026-11-11.md (PW3).
2. **DP-01 and DP-02, data and key protection on a PC (owner 2026-11-28 00:50 and 01:00; replaces the 00:40 DP-02 answer).** Keep the earlier design
   (docs/audit_readiness_design.md): keys are protected at machine scope, so every Windows account on the PC can open Melara. The data and key files
   are protected with Windows folder permissions instead. The installer sets folder permissions on the data,
   master, backup and key folders so only the Windows accounts that use Melara, plus Administrators and SYSTEM, can read them (planning reading of 00:50,
   not yet corrected by the owner). A start-up check warns when those folders are readable more widely (owner 01:00): the warning does not block, so Melara
   still opens; the Master sees it with a repair action, it is logged, and other users see nothing. Example: the Master sees "Data folder permissions are too
   open; run the repair" while a Summit user opens Summit with no banner. Both the installer setup and the check are in fix-order phase 5 (owner 01:00).
   The fixes for DP-01 and DP-02 are folder-permission setup and
   checks, not a switch to per-account DPAPI. Requirement added to docs/audit_readiness_design.md (section 1, after the threat model).
3. **AA-06, contact permissions (owner 2026-11-28 00:40).** Permission matches the contact's role: customer managers change customer contacts,
   vendor managers change vendor contacts. For a contact that is both, either permission covers shared fields; role-specific fields need the
   matching permission (example: vendor bank details need vendor-management permission). The same rule applies to deactivation (planning
   reading).
4. **Company creation (owner 2026-11-28 00:15).** The Master creates any company. A company's Admin creates a subsidiary under their own
   company only. Everyone else does not see "+ New company" and the New company form refuses them. Creating a company always requires being
   signed in (this closes the audit's note about company creation from the signed-out screen). Every creation goes to the master audit
   log with who created it and under which parent (planning reading).
5. **User card line 2 (owner 2026-11-28 00:16, not a finding).** The access template in the open company, or "No access" in grey; never blank.

## c. Fix order

Each phase ends with its tests green, then owner review (docs/next_step.md rules). Findings not listed in a phase are in the last paragraph.

1. **Legacy views through the services (AA-01, AI-01).** Payroll, billing, the new-customer wizard and the profile view go through the
   services with the per-company role, or are switched off until Phase 3 of the app plan rebuilds them. Files to change: `modules/views_payroll.py`,
   `modules/views_billing.py`, `modules/views_wizard.py`, `modules/views_user_profile.py`, `app_strata.pyw`, `modules/views_registry.py`,
   `tests/test_static_rules.py` (shrink `CONNECT_ALLOW_LIST`); plus new `tests/test_two_company_roles.py`.
2. **Before login and sessions (AA-03, AA-04, AA-07).** No company list and no file or schema action before login and permission; archive and
   password change end open sessions; one ledger file per company. Files: `app_strata.pyw`, `modules/views_new_user.py`,
   `modules/services/companies.py`, `modules/services/authz.py`, `modules/services/auth.py`, `modules/database.py`, `migrations/001_master.sql`
   (baseline edit, tests first, dev databases rebuilt). AA-02 and AA-06 (service rules above) are small service changes and go in this phase:
   `modules/services/users.py`, `modules/services/contacts.py`.
   **First, carried over from Phase 1 (owner 2026-11-28):** (a) make the screen-connection check in `tests/test_static_rules.py`
   also catch a renamed import such as `from modules.database import get_connection as gc`; (b) remove `Session.legacy_role` from
   `modules/services/auth.py` (and its uses in `tests/authz_world.py` and `scripts/create_fresh_databases.py`); (c) update CLAUDE.md
   and docs/file_map.md for the Phase 1 changes (billing and the customer wizard removed, the legacy view list now only
   `app_strata.pyw`) once the other session has closed them. The new `VIEW_CONNECTION_ALLOW_LIST` (`app_strata.pyw`,
   `modules/views_new_user.py`) and the `users.py:update_own_profile` entry in `RULE_10_EXCLUDED` are owner-confirmed; the list
   empties with AA-03.
3. **Partial period locks on Journal and Payroll (AI-02).** `modules/services/ledger.py`, `modules/services/period_locks.py` (or where
   `check_open` lives), `modules/views_payroll.py` (or its replacement).
4. **Recovery and restore (DP-03, DP-05, DP-07, AI-05).** Atomic recovery; backups bound to their company; retryable states. Files: `modules/services/auth.py`, `modules/database.py`,
   `modules/services/companies.py`, `modules/services/ledger_keys.py`, `modules/services/ledger_verify.py`, `modules/services/periods.py`.
5. **Release integrity and folder permissions (DR-01 to DR-03, UF-03, UF-04, DP-01, DP-02).** Installer-set Windows folder permissions and the start-up warning (owner 01:00); pinned interpreter, hashed requirements, verified fonts, bounded CSV read, add-on
   integrity. Files: the three launchers, `requirements*.txt`, `modules/font_loader.py`, `modules/views_new_company.py`,
   `modules/services/csv_table.py`, `modules/services/addons.py`.

**Cloud gates (AA-05)** are requirements for the hosted version (PostgreSQL on Azure, AQ1): authorize the record before disclosing state,
derive tenant and actor from verified identity, derive approval amount, creator and project server-side.

**Mockup notes as requirements for the real app (UF-01, UF-02, UF-05 to UF-08):** no import data kept after sign-out or company switch; limits on
file size, expanded size, rows, cells and columns; render user text as text; export cells beginning `= + - @` as text; restrict the preview server
root, add a frame restriction and the same CSP everywhere; validate cross-window messages. Demo rule: never import a real client's file into the
mockups. Not scheduled in a phase: DP-04, DP-06, AI-03, AI-04 (planning to schedule with Phase 4: verify before assurance copies, mask audit
payloads).

## d. DP-01 is an owner machine action

DP-01 (Windows ACLs on the development data folder, its backups and the checkout) is an action on the owner's machine, not a code change: list which
Windows accounts need the master, company files, backups and exports, then remove the other grants. Nothing in this repo changes for that action.
The product fix (installer-set folder permissions and a start-up warning, rule b2) is separate, is not built, and is listed in fix-order phase 5 (owner 2026-11-28 01:00). Until then the owner locks down his own dev data folder by hand (DP-01).

## e. Accounting invariant added: area locks (AI-02)

INV-PL1 (area locks) and its test moved, word for word, to docs/requirements/accounting_invariants.md on 2026-11-28.

## f. Conflicts with existing docs

| Finding | Existing text | Conflict |
|---|---|---|
| AA-02 | docs/password_recovery_design.md lines 8, 38-42, 54-60, 290; docs/decisions_2026-11-11.md lines 259 and 1072 (PW3) | PW3 stays for single-company users, so the old text is only narrowed. **Amended 2026-11-28** in those files (dated notes added, nothing deleted). Service still applies the old scope (any shared company), so code is behind the amended design. |
| DP-02 | docs/audit_readiness_design.md lines 23, 266-268, 279-280, 301-317 | No conflict after the 00:50 correction: machine-scope DPAPI stays. The design already names installer-set folder permissions (line 23, backlog 17, not built); a requirement paragraph with the start-up check was added after the threat model (2026-11-28). |
| AA-06 | docs/status_log.md line 948 and docs/replan_2.9/area_18_admin_security_audit.md Q11 | No conflict: Q11 answer A (by the contact's side) already agrees with the rule. The service still has "either manager", so the code is behind the design. |
| Company creation | docs/roles_permissions_design.md lines 232, 243, 325 | No conflict: the Admin may already create a subsidiary under a company it administers. Add "always signed in" and the audit-log line. |
| AI-02 | docs/design.md lines 117 and 198; docs/next_step.md lines 637-638 | No conflict: design requires the refusal and plans one shared check; the code does not call it from Journal and Payroll. |

## g. Open items from the Phase 1 hand check (2026-11-29)

- Personal backup codes for company users are not built (owner decision: all users get them). This is security phase 4.
- Sign-out exists only in screen code. Test it when the Phase 3 HTML front end builds it.
- The starter roles are Sales and Warehouse. The owner's model is Sales Rep and Operations. Rename them in the access-model build.
