"""The gate before every reader call, and the usage row after it (build prompt 2, B4; AG3, AG8, owner O14).

`check_before_read(context, ports, estimated_cost)` returns GateResult(ok=True) or a refusal with one fixed
sentence. Order: who may use it first (rule 10: the real `authorize` for `ai.use`, unchanged), then the provider the
Admin chose (none by default, build prompt 10), then the company's switches, the key, the paid plan, the model and price, and the two caps. A refusal means no provider call is made.
For Claude Code on this computer (build prompt 11) the key check is replaced by this computer's answer (the
local_agents port): not found or not signed in is refused with a fixed sentence; no key is looked at. Codex on this
computer (build prompt 13) is also refused until the Admin's tick on its warning is recorded, and (build prompt 15)
when the tools still on differ from the list the Admin saw: the tick is then cleared, so it stays refused until an
Admin ticks again. Last of all for Codex (build prompt 18), `codex --version` is run before every read and a new
version or install path re-reads the tool list (_codex_version_check).

The context must already have origin Agent (the person it acts for, limited to AGENT_ALLOWED). This module does not
switch a context's origin: the repo allows that only through ServiceContext's own methods (static rule, section 13),
so the app builds the assistant's context. A Human-origin context here is a programming error (ValueError).

Reading a file the person sends needs only the assistant on (owner 11/30, section 8 answer 2); the records switch is
not checked here. Caps compare month-to-date usage plus this call's estimate with the cap.
"""
from dataclasses import dataclass

from modules.ai.codex_agent import CODEX_NOT_FOUND, CODEX_NOT_SIGNED_IN
from modules.ai.local_agent import LOCAL_NOT_FOUND, LOCAL_NOT_SIGNED_IN
from modules.ai.ports import (FOUND_NOT_SIGNED_IN, FOUND_SIGNED_IN, LOCAL_PROVIDERS, MILLICENTS_PER_CENT, NOT_FOUND,
                              PROVIDER_CODES, UsageRow, codex_changed)
from modules.services.authz import authorize, granting_roles, is_allowed
from modules.services.errors import PermissionDeniedError

USE_PERMISSION = "ai.use"

NOT_ALLOWED = "Your role cannot use the AI assistant in this company."
NO_PROVIDER = "Choose an AI provider and enter its key on the AI settings page."
ASSISTANT_OFF = "The AI assistant is off for this company. An Admin can turn it on in Company controls."
NO_KEY = "No AI key is saved on this computer. An Admin can add one in Settings > Connections."
NOT_PAID = "The AI key is not confirmed as a paid plan, so no company files are sent. An Admin can confirm it in " \
           "Settings > Connections."
NO_MODEL = "No AI model is chosen. An Admin can choose one in Settings > Connections."
NO_PRICE = "The AI price for this model is not set, so the spending cap cannot be checked."
CODEX_NOT_ACCEPTED = "Codex needs an Admin to tick \"I understand\" on its warning on the AI settings page."
CODEX_CHANGED = ("Codex changed since an Admin approved it. An Admin must review the warning again on the AI settings "
                 "page.")
COMPANY_CAP ="The company's AI spending cap for this month is reached."
PERSON_CAP = "Your AI spending cap for this month is reached."


@dataclass(frozen=True)
class GateResult:
    ok: bool
    refusal: str = ""


def check_before_read(context, ports, estimated_cost):
    """`estimated_cost` is in millicents (ports.cost_millicents), or None when the model has no price."""
    if context.origin != "Agent":
        raise ValueError("The AI gate takes the assistant's context, with origin Agent")
    try:
        authorize(context, USE_PERMISSION, record_type="ai_read")
    except PermissionDeniedError:
        return GateResult(False, NOT_ALLOWED)
    settings = ports.settings.get(context.company_id)
    if settings.provider not in PROVIDER_CODES:      # none chosen: no default provider (build prompt 10, Part B)
        return GateResult(False, NO_PROVIDER)
    if not settings.assistant_on:
        return GateResult(False, ASSISTANT_OFF)
    if settings.provider in LOCAL_PROVIDERS:          # this computer's agent and its own sign-in, no key (prompt 11)
        codex = settings.provider == "codex_local"
        if codex and (settings.codex_risk_accepted_by is None or not settings.codex_risk_accepted_at):
            return GateResult(False, CODEX_NOT_ACCEPTED)  # the Admin's tick on the warning (prompt 13)
        agents = ports.local_agents
        status = agents.status(settings.provider) if agents is not None else NOT_FOUND
        if status != FOUND_SIGNED_IN:
            if status == FOUND_NOT_SIGNED_IN:
                return GateResult(False, CODEX_NOT_SIGNED_IN if codex else LOCAL_NOT_SIGNED_IN)
            return GateResult(False, CODEX_NOT_FOUND if codex else LOCAL_NOT_FOUND)
        if codex and codex_changed(settings.codex_risk_still_on, agents.still_on(settings.provider)):
            ports.settings.clear_codex_tick(context.company_id)   # asks again until an Admin ticks (prompt 15)
            return GateResult(False, CODEX_CHANGED)
    elif not ports.key.has_key():
        return GateResult(False, NO_KEY)
    if not settings.paid_plan_confirmed:
        return GateResult(False, NOT_PAID)
    if not settings.model:
        return GateResult(False, NO_MODEL)
    if estimated_cost is None:                      # no price for the model: the cap cannot be checked
        return GateResult(False, NO_PRICE)
    month = context.today[:7]
    company_used = ports.usage.month_to_date(context.company_id, month)
    if company_used + estimated_cost > settings.company_cap_cents * MILLICENTS_PER_CENT:
        return GateResult(False, COMPANY_CAP)
    if settings.person_cap_cents is not None:
        person_used = ports.usage.month_to_date(context.company_id, month, user_id=context.user_id)
        if person_used + estimated_cost > settings.person_cap_cents * MILLICENTS_PER_CENT:
            return GateResult(False, PERSON_CAP)
    if settings.provider == "codex_local":            # last, just before the read's process starts (prompt 18)
        refusal = _codex_version_check(context, ports, settings)
        if refusal:
            return GateResult(False, refusal)
    return GateResult(True)


def _codex_version_check(context, ports, settings):
    """Before every Codex read (build prompt 18, owner via planning 12/02 20:50): run `codex --version`. Not found or
    no version: refused as not found. The version and path the Admin approved: the read goes ahead. Either one
    different: the tool list is read again with every lock applied; the same list keeps the tick and stores the new
    version and path, so the next read does not re-read it; a different, empty or unknown list clears the tick and
    refuses, as prompt 15 does. The read then runs the path checked here (ThisComputer.checked_path). No model call,
    so no usage row."""
    agents = ports.local_agents
    install = agents.check_install(settings.provider)
    if install is None:
        return CODEX_NOT_FOUND
    if (install.version, install.path) == (settings.codex_risk_version, settings.codex_risk_path):
        return ""
    if codex_changed(settings.codex_risk_still_on, agents.read_still_on(settings.provider, install.path)):
        ports.settings.clear_codex_tick(context.company_id)
        return CODEX_CHANGED
    ports.settings.update_codex_install(context.company_id, install.version, install.path)
    return ""


def refusal_for(context, permission, project_id=None, *, record_type=None):
    """The real `authorize` for one chat menu item or one card click (build prompt 19): "" when allowed, else the
    sentence the person would see (R27, never the code). A menu item takes the assistant's Agent context, so
    AGENT_ALLOWED applies; a card click takes the person's own context, never the assistant's. This module stays the
    only one in the AI package that reaches `authorize`."""
    try:
        authorize(context, permission, project_id, record_type=record_type)
    except PermissionDeniedError as denied:
        return str(denied)
    return ""


def allowed(context, permission, project_id=None):
    """The same decision without logging (authz.is_allowed): job scope on rows, and whether a button is shown."""
    return is_allowed(context, permission, project_id)


JOB_VIEW = "project.view"


def assigned_jobs_only(context):
    """True when the person's job view is limited to their assigned jobs (MR3): they hold project.view, but not for
    every job (every role granting it has project scope 'Assigned'). Build prompt 20, owner 12/02 11:15 PM. A person
    who sees every job, or holds no job view at all, is not limited here. Reads only; logs nothing."""
    return bool(granting_roles(context, JOB_VIEW)) and not is_allowed(context, JOB_VIEW)


def record_usage(context, ports, *, provider, model, form_code, input_tokens, output_tokens, cost_millicents,
                 outcome, web_searches=0):
    """Append one usage row. Takes no file, field or key, so none can be written."""
    row = UsageRow(used_at=context.now, company_id=context.company_id, user_id=context.user_id, provider=provider,
                   model=model, form_code=form_code, input_tokens=int(input_tokens), output_tokens=int(output_tokens),
                   cost_millicents=int(cost_millicents), outcome=outcome, month=context.today[:7],
                   web_searches=int(web_searches))
    ports.usage.append(row)
    return row
