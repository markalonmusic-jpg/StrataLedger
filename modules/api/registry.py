"""The action registry: the one list of every action the front end may call (plan 3A).

Each row: the action name ("area.action"), the service function behind it, the permission code, the input and
output shapes (modules/api/shapes.py), whether it writes, the sub-phase that builds it, and the pages that call it.
The dispatcher, session.capabilities, the contract-test rule and the owner's re-audit checklist all read it.

Rows come from two places:
* modules/api/planned_actions.py: the page map's section B, converted by scripts/convert_page_map.py. Every planned
  row is unbuilt (no handler); the dispatcher refuses it with `not_built`.
* modules/api/actions.py: the built actions. A built row replaces the planned row of the same name and keeps its
  pages; its sub-phase must not be later than the planned one.

Permission values: "-" (anyone, before sign-in), "signed_in" (any signed-in person), "own" (the person's own
record), "master" (the Master only), "per_document" (the approvals inbox: the service resolves the code from the
request's document type, so session.capabilities asks the service whether the person may approve any document type),
or a code from modules/services/permissions.py, which needs an open company. A planned row's permission is always
one of these (the converter and a test hold it to that).
Scope says what the dispatcher must have before the handler runs: "none", "session" (signed in; the master
database) or "company" (a company is open; its file).
"""
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Callable, Optional

from modules.api import shapes

SUB_PHASES = ("3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8", "3.9",
              "3.10a", "3.10b", "3.11", "3.12a", "3.12b", "3.13")
SCOPES = ("none", "session", "company")
SPECIAL_PERMISSIONS = ("-", "signed_in", "own", "master", "per_document")


def sub_phase_order(sub_phase):
    return SUB_PHASES.index(sub_phase)


@dataclass(frozen=True)
class Action:
    name: str
    service: str                      # "module.function" in modules/services (text: the re-audit checklist reads it)
    permission: str
    sub_phase: str
    writes: bool
    input: Optional[dict] = None      # None only on an unbuilt row: its shapes are written when it is built
    output: Optional[dict] = None
    handler: Optional[Callable] = None
    scope: str = "session"
    pages: tuple = ()
    long: bool = False                # a long call: the request id is its task_id; progress events; task.cancel
    control: bool = False             # never queued behind other calls (task.cancel)
    password_change_pending_ok: bool = False   # may run while the person must still change a reset password
    map_status: str = ""              # the page map's "service on main" status, for planned rows
    map_permission: str = ""          # the page map's permission text, kept when a built row replaces it

    @property
    def built(self):
        return self.handler is not None


@dataclass(frozen=True)
class Registry:
    actions: MappingProxyType
    page_sub_phases: MappingProxyType = field(default_factory=lambda: MappingProxyType({}))

    def get(self, name):
        return self.actions.get(name)

    def built(self):
        return [a for a in self.actions.values() if a.built]

    def actions_for_page(self, page):
        return [a for a in self.actions.values() if page in a.pages]

    def has_page(self, page):
        return page in self.page_sub_phases


def check_row(action):
    """Raise ValueError when a row is not well formed. A test runs this over the whole registry."""
    if action.sub_phase not in SUB_PHASES:
        raise ValueError(f"{action.name}: unknown sub-phase {action.sub_phase!r}")
    if action.scope not in SCOPES:
        raise ValueError(f"{action.name}: unknown scope {action.scope!r}")
    area, dot, verb = action.name.partition(".")
    if not (area and dot and verb):
        raise ValueError(f"{action.name}: an action name is area.action")
    if action.built:
        if action.input is None or action.output is None:
            raise ValueError(f"{action.name}: a built action has input and output shapes")
        shapes.check_spec(action.input, f"{action.name}.input")
        shapes.check_spec(action.output, f"{action.name}.output")
        from modules.services.permissions import PERMISSIONS
        if action.permission not in SPECIAL_PERMISSIONS and action.permission not in PERMISSIONS:
            raise ValueError(f"{action.name}: unknown permission {action.permission!r}")
        if action.permission in PERMISSIONS and action.scope != "company":
            raise ValueError(f"{action.name}: a permission code is checked in an open company (scope company)")
        if action.permission == "per_document" and action.scope != "company":
            raise ValueError(f"{action.name}: per_document is resolved in an open company (scope company)")
        if action.permission == "-" and action.scope != "none":
            raise ValueError(f"{action.name}: an action anyone may call before sign-in has scope none")


def build(planned_rows, built_actions, page_sub_phases):
    """The registry: planned rows, each replaced by its built action when there is one."""
    rows = {}
    for row in planned_rows:
        rows[row.name] = row
    for action in built_actions:
        planned = rows.get(action.name)
        if planned is not None:
            if sub_phase_order(action.sub_phase) > sub_phase_order(planned.sub_phase):
                raise ValueError(f"{action.name}: built in {action.sub_phase}, later than the map's "
                                 f"{planned.sub_phase}")
            action = replace(action, pages=tuple(sorted(set(planned.pages) | set(action.pages))),
                             map_status=planned.map_status, map_permission=planned.map_permission)
        rows[action.name] = action
    for action in rows.values():
        check_row(action)
    return Registry(MappingProxyType(dict(sorted(rows.items()))), MappingProxyType(dict(page_sub_phases)))


# Pages of the app that are not mockup pages, with their sub-phase. app.html is the 3.1-B start page (sign in,
# list companies) until 3.1-C's session screens replace it.
HOST_PAGES = {"app.html": "3.1"}


def default_registry():
    """The product registry (planned rows plus the built actions)."""
    from modules.api import actions, planned_actions
    planned = [Action(name=name, service=service, permission=permission, sub_phase=sub_phase, writes=writes,
                      pages=tuple(pages), map_status=status, map_permission=permission, scope="session")
               for name, permission, service, status, sub_phase, pages, writes in planned_actions.PLANNED]
    return build(planned, actions.BUILT, {**planned_actions.PAGES, **HOST_PAGES})
