"""The AI assistant's reader core (AI lane step 1; contract Strata_Teams/ai_contracts_reader_and_menu_2026-12-01.md).

Lane A of the AI architecture: one document in, that form's fields out. This package holds the pieces that need no
network, key, database or service: the field sets and the JSON schema they produce (`fields`), the provider port
and a fake provider (`provider`), the validator for the untrusted reply (`validator`), the checks that set
"Check this" (`checks`, `vendor_intake`) and one read with its single retry (`reader`).

Nothing here posts, approves, pays, opens a database or calls the network. A static test holds every import in this
package to a short list of standard-library modules (tests/ai/test_ai_static.py).
"""
