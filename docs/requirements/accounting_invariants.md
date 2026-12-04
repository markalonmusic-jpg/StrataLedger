# Accounting invariants

Requirements, 2026-11-28 (owner). Each invariant is always on: it is an integrity rule in the sense of CLAUDE.md section 0, not a
configurable control. Each has an ID, the rule in one line, an example with numbers, and the test that proves it. The tests do not
exist yet; each is written first (failing) before the code that satisfies it. Money in examples is shown in dollars; the code holds
integer cents (CLAUDE.md rule 1). GL 1200 and GL 2400 are the account numbers given by the owner for underbillings and overbillings.

| ID | Area |
|---|---|
| INV-POC1 to INV-POC3 | Percentage of completion and WIP |
| INV-GL1, INV-GL2 | Ledger balance |
| INV-AR1 | Receivables |
| INV-AP1 | Payables |
| INV-BIL1, INV-BIL2 | Billing and alerts |
| INV-UI1 | Screens |
| INV-PL1 | Period and area locks |
| INV-CRM1 | Leads and pipeline |

## Percentage of completion and WIP

### INV-POC1. Earned uses the unrounded percentage
**Rule:** Earned = contract × (cost ÷ budget), computed with the full, unrounded percentage; the final earned amount is rounded once,
half up, to the cent, and only the percentage shown on screen is otherwise rounded (owner 2026-11-28).
**Example:** contract $1,200,000.00, budget $900,000.00, cost to date $300,000.00. Percentage complete is 33.333…%, shown as 33.3%.
Earned = $1,200,000.00 × (300,000 ÷ 900,000) = $400,000.00. Using the shown 33.3% would give $399,600.00, which is wrong by $400.00.
Rounding: contract $100,000.00, cost $10,000.00, budget $30,000.00 gives $33,333.333…, rounded once to earned $33,333.33.
**Test:** `tests/test_invariant_poc_earned_unrounded.py`: earned is $400,000.00 for the first numbers, never $399,600.00, with the shown
percentage 33.3%; earned is $33,333.33 for the second; a result ending in exactly half a cent rounds up; nothing rounds before the final
amount.

### INV-POC2. Over/(under) billing ties to the GL and the WIP schedule
**Rule:** Over/(under) = billed − earned per job, using the rounded earned amount of INV-POC1; total underbillings equal GL 1200, total
overbillings equal GL 2400, and both equal the WIP schedule's columns. The GL 1200 and 2400 entries use the same rounded amount.
**Example:** Job A billed $450,000.00, earned $400,000.00: overbilled $50,000.00. Job B billed $350,000.00, earned $400,000.00:
underbilled $50,000.00. GL 1200 = $50,000.00 (debit), GL 2400 = $50,000.00 (credit); the WIP schedule shows underbillings $50,000.00 and
overbillings $50,000.00. The two jobs are not netted against each other.
**Test:** `tests/test_invariant_wip_ties_to_gl.py`: for these two jobs, GL 1200, GL 2400 and the WIP schedule columns all equal $50,000.00.

### INV-POC3. GL revenue by job equals earned
**Rule:** For every job, contract revenue in the GL tagged to that job equals the job's earned amount.
**Example:** Job A earned $400,000.00 and billed $450,000.00. The GL holds $400,000.00 of revenue tagged to Job A (the $50,000.00
difference sits in GL 2400, not in revenue).
**Test:** `tests/test_invariant_gl_revenue_equals_earned.py`: for each job, the sum of revenue lines tagged to the job equals earned.

## Ledger balance

### INV-GL1. Every journal entry balances
**Rule:** In every journal entry, total debits equal total credits.
**Example:** Debit Accounts receivable $1,250.00, credit Revenue $1,250.00 posts. Debit $1,250.00 against credit $1,249.99 is refused, and
nothing is posted.
**Test:** `tests/test_invariant_entries_balance.py`: every posted entry has debits equal to credits, and an entry out by $0.01 is
refused with nothing written.

### INV-GL2. The balance sheet balances
**Rule:** On every balance sheet, total assets equal total liabilities plus total equity (current-year earnings included).
**Example:** Assets $500,000.00 = liabilities $300,000.00 + equity $200,000.00, of which $40,000.00 is current-year earnings.
**Test:** `tests/test_invariant_balance_sheet_balances.py`: for any as-of date, assets minus (liabilities + equity) is $0.00.

## Receivables

### INV-AR1. An open invoice is in AR and in the GL
**Rule:** Every invoice with an open balance appears in AR (the aging) and in the GL accounts-receivable balance, for the same amount.
**Example:** Invoice 1001 for $5,000.00 with $2,000.00 received is open for $3,000.00. The AR aging lists 1001 at $3,000.00 and the GL
accounts-receivable balance includes the same $3,000.00.
**Test:** `tests/test_invariant_open_invoice_in_ar_and_gl.py`: each open invoice is in the aging at its open balance, and the aging total
equals the GL accounts-receivable balance.

## Payables

### INV-AP1. No payment is dated before its bill
**Rule:** A payment applied to a bill cannot be dated earlier than that bill. A vendor credit (or refund) keeps its own date, but applying
one to a bill is refused when the application is dated before the bill (owner 2026-11-28; payments keep the rule above). A vendor
prepayment (deposit) also keeps its own date: the check is on the application date (`payment_allocation.applied_date`), which cannot be
before the bill date, and a payment applied on its own date before its bill is still refused (owner 2026-12-04). Dates are strict ISO
(YYYY-MM-DD); anything else is refused, and every check runs before anything is written.
**Example:** Bill dated 2026-03-10. A payment dated 2026-03-09 is refused; one dated 2026-03-10 is accepted. A $300.00 vendor credit dated
10/02 can be applied on 10/20 to a bill dated 10/15; an application dated 10/10 is refused. A deposit paid 3/1 is applied on 3/15 to a
bill dated 3/15 and keeps 3/1; the same deposit applied on 3/14 is refused.
**Test:** `tests/test_invariant_payment_not_before_bill.py`: a payment one day before the bill date is refused with nothing written, and
one on the bill date posts; a vendor credit dated before the bill applies on a later date and is refused on a date before the bill; the
3/1 deposit applies on 3/15 keeping its date and is refused on 3/14; a date that is not strict ISO is refused with nothing written.

## Billing and alerts

### INV-BIL1. Billed to date never goes down
**Rule:** A job's billed-to-date amount never decreases.
**Example:** After pay application 3, Job A's billed to date is $450,000.00. Pay application 4 may raise it, for example to
$500,000.00, but anything that would leave it at $440,000.00 is refused.
**Test:** `tests/test_invariant_billed_to_date_never_decreases.py`: a write that would lower billed to date is refused with nothing
written.

### INV-BIL2. The underbilling alert fires when underbilling is above the company threshold
**Rule:** The underbilling alert shows for every job whose underbilling (earned − billed) is above the company's underbilling threshold,
a dollar amount in Settings (owner 2026-11-28; default $0.00, planning reading).
**Example:** With the threshold at $1,000.00, a job underbilled by $10.00 gets no alert and a job underbilled by $1,500.00 does. With
the default $0.00, any underbilling alerts; a job billed at or above earned never does.
**Setting:** the threshold is on ERP Settings, not the Controls page (owner 2026-11-28). Every change is logged with who, when, old → new
and a reason, for example "Underbilling alert threshold $0.00 → $1,000.00, by Dana, reason …". Planning reading: only someone who can
edit ERP Settings changes it, and the reason needs at least 10 typed characters.
**Test:** `tests/test_invariant_underbilling_alert.py`: at a $1,000.00 threshold the $10.00 job does not alert and the $1,500.00 job does;
at $0.00 a $0.01 underbilling alerts; an overbilled job never alerts.
**Test (logged change):** `tests/test_underbilling_threshold_change_logged.py`: changing the threshold from $0.00 to $1,000.00 writes one
log entry with the user, the time, old $0.00, new $1,000.00 and the reason; someone who cannot edit ERP Settings is refused; a reason under
10 characters is refused; a refused change leaves the threshold and the log unchanged.

## Screens

### INV-UI1. Every banner number equals the rows it links to
**Rule:** A number shown on a banner (count or amount) equals the count or total of the rows its link opens.
**Example:** A banner reads "3 overdue invoices, $12,500.00". Its link opens a list of exactly 3 invoices whose open balances total
$12,500.00.
**Test:** `tests/test_invariant_banner_matches_rows.py`: for each banner, the count and total equal the rows returned by the service
behind its link.

## Period and area locks

Moved word for word from docs/security/security_findings_2026-11-28.md section e (finding AI-02), 2026-11-28.

**INV-PL1.** Every service that writes accounting rows (journal, payments, payroll, inventory, banking) checks the period and its area lock inside its
write transaction, through the one shared check (`period_locks.check_open`), for its own area (the eleven areas seeded in `lock_area`: Billing, Invoices and credit memos, Payments received, Bills and vendor
credits, Bill payments, Payroll, Inventory and receipts, Fixed assets and depreciation, Loans, Journal entries, Bank and card; locks are
rows of `period_lock`, updated 2026-12-01). A locked period or area refuses the write with a one-sentence reason and writes nothing.
No write path, legacy view included, may skip it. A stored lock that no entry point enforces is a defect.

**Test (to add, tests first):** `tests/test_area_locks_all_entry_points.py` proves, for every write entry point, that a Journal-area lock refuses a manual
journal entry, a Payroll-area lock refuses a payroll posting, a Sales or Purchases lock refuses payment allocation, an open area in the same period still
posts, and the refusal leaves the audit log and ledger unchanged. A static test (in `tests/test_static_rules.py`) proves every journal-writing service
module calls `period_locks.check_open`.

## Leads and pipeline

### INV-CRM1. A signed lead is Closed/Won, valued at its signed contract
**Rule:** A signed lead leaves the open pipeline and counts as Closed/Won; until signing a lead's value is its latest estimate, after
signing it is the signed contract value (owner 2026-11-27, 23:23 and 23:26).
**Example:** A lead's first estimate is $80,000.00 and its revised estimate $95,000.00: the open pipeline counts it at $95,000.00. The
customer signs a contract for $92,000.00: the lead leaves the open pipeline and Closed/Won counts $92,000.00.
**Test:** `tests/test_invariant_signed_lead_closed_won.py`: before signing the pipeline holds $95,000.00 for the lead; after signing the
open pipeline holds $0.00 for it and Closed/Won holds $92,000.00.
