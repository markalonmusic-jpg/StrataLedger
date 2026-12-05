"""AI settings: the Codex approval clear (B2 item 7).

The smallest service the services-only boundary needs here (docs/services_boundary_map.md section 4; owner
12/03 03:05, "the audit-logged clear"). When the list of Codex tools still on differs from the list the Admin saw, the
assistant's gate clears the Admin's tick on the Codex warning, so Codex stays refused until an Admin ticks again
(modules/ai/gate.py, build prompts 15 and 18). The clear is written here, through write_transaction, so the ai_setting
audit triggers log it; no other module writes ai_setting (a static test).

The tick is stored in ai_setting.warning_acknowledged_by and warning_acknowledged_at until the schema lane adds the
Codex columns (tools seen, version, install path; owner 12/03 03:05, "for the schema lane"); this service then clears
those too.

The clear only ever takes a permission away. Called from the assistant's run (an Agent context), it is written under
the person's context with origin System and the run id (context.as_system_for_fail_safe), because the baseline
refuses every ai_setting write under the Agent stamp; the audit log names the person and the run.
"""
from modules.services.authz import authorize
from modules.services.tx import write_transaction

USE = "ai.use"


def clear_codex_approval(context):
    """Clear the Admin's tick on the Codex warning. Returns True when a tick was cleared, False when none was set."""
    authorize(context, USE, record_type="ai_setting", record_id=1)
    writer = context.as_system_for_fail_safe()
    with write_transaction(context.company_db_path, writer) as conn:
        cleared = conn.execute(
            "UPDATE ai_setting SET warning_acknowledged_by = NULL, warning_acknowledged_at = NULL, "
            "row_version = row_version + 1 WHERE id = 1 AND warning_acknowledged_by IS NOT NULL").rowcount
    return cleared == 1
