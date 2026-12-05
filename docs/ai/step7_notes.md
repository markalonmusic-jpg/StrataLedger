# AI step 7 (wave 1 readers): notes for the connection step

Branch `ai/step7-wave1`. Items recorded here are NOT built yet; they belong to the step that wires the AI cards
to the real services. Nothing here is decided beyond what the cited source says.

## Must land before wiring

- **Job scope on the waiver and sub draw clicks.** `cards.click` passes no project for "Save waiver to the draw"
  and "Save draft sub draw"; the click must check `waiver.save` against the draw's or subcontract's job
  (project scope), as "Confirm receipt" does for `receiving.jobsite`.
- **`money.view`.** The code is in the permission registry since the B1 merge (`modules/services/permissions.py`,
  "See money amounts in reports and lists"), but nothing checks it yet: the in-memory stand-in
  (`menu_ports.InMemoryMoneyAccess`) is still its only user. Verify P2-2: the menu's money check must read the real
  code before wiring.

## Company group (verify aiv9 notes)

- Lookups and pickers (vendor, draw, subcontract, job) read from the acting company only.
- The save stamps the acting company's code on the record.
- Service reads the assistant makes are scoped to the acting company.
- Removal terms are set at group level; settings and caps (e.g. the assistant's posting limit) are per company.
- Cards still waiting are dropped when the acting company changes.

## Done in the follow-up (2026-12-04), for reference

- Tax IDs in check, licence, policy and application numbers are masked to the last four digits (owner 06:48).
- The step 7 cards use `waiver.save` and `vendor_document.save` (B1).
- `may_assistant_post`: the dollar limit applies only with Bill approval on (01:15); the owner's refusal text
  (02:55); the add-on refusal.
