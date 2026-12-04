"""Who is acting: passed as the first argument to every service function.

The context carries identity and where the databases are, never the user's role:
authorize() reads the role fresh from the master database on every call, so a
role change applies on the user's next action.
"""
import os
import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Optional

from modules.services import clock
from modules.services.errors import ValidationError

ORIGINS = ("Human", "Agent", "Import", "System")


@dataclass(frozen=True)
class ServiceContext:
    user_id: int
    company_id: int
    origin: str
    company_db_path: str
    master_db_path: str
    agent_run_id: Optional[int] = None
    now: Optional[str] = None      # UTC ISO 8601 with offset; filled here (a context builder) when omitted
    today: Optional[str] = None    # the company-local ISO date; the UTC date until open_company sets it
    read_only: bool = False        # the company file is open read-only (Auditor, design 6); no company writes

    def __post_init__(self):
        if self.origin not in ORIGINS:
            raise ValidationError(f"origin must be one of {', '.join(ORIGINS)}; got {self.origin!r}")
        object.__setattr__(self, "company_db_path", os.fspath(self.company_db_path))
        object.__setattr__(self, "master_db_path", os.fspath(self.master_db_path))
        now = self.now if self.now is not None else clock.utc_now_iso()
        if not isinstance(now, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(\+00:00|Z)", now):
            raise ValidationError(f"now must be a UTC ISO 8601 time like 2026-01-01T00:00:00+00:00; got {now!r}")
        today = self.today if self.today is not None else now[:10]
        try:
            if not isinstance(today, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", today):
                raise ValueError(today)
            date.fromisoformat(today)
            datetime.fromisoformat(now.replace("Z", "+00:00"))
        except ValueError:
            raise ValidationError(f"today must be an ISO date like 2026-01-01; got {today!r}") from None
        object.__setattr__(self, "now", now)
        object.__setattr__(self, "today", today)

    def as_system(self):
        """This person's context with origin System, for a document service making its entry (audit design
        section 13, R54). The user, company, time and paths stay as they are, so the audit log names the person."""
        return self._as("System")

    def as_agent(self, agent_run_id):
        """This person's context with origin Agent, for one assistant run ("AI and vendor enablers"; owner 2026-12-01
        20:40). The assistant acts as this person with only the AGENT_ALLOWED codes, and every audit row carries the
        run id (tx.py). Only a person's (Human) context starts a run; only the AI package calls this (static rule)."""
        if self.origin != "Human":
            raise ValidationError("Only a person's context can start an assistant run.")
        if isinstance(agent_run_id, bool) or not isinstance(agent_run_id, int) or agent_run_id < 1:
            raise ValidationError(f"agent_run_id must be a positive whole number; got {agent_run_id!r}")
        return replace(self, origin="Agent", agent_run_id=agent_run_id)

    def as_system_for_fail_safe(self):
        """B2 item 7: the stamp for a write that can only take a permission away, made while the assistant runs (the
        Codex approval clear: the assistant's gate finds the Codex tools changed). Origin System, the same person and,
        from an assistant's context, the same run id, so the audit log names both. Only ai_settings.py calls it (a
        static test); the baseline refuses every ai_setting write under the Agent stamp itself."""
        if self.origin not in ("Human", "Agent"):
            raise ValidationError("Only a person's or the assistant's context makes this write.")
        return replace(self, origin="System")

    def as_import(self):
        """This person's context with origin Import, for an importer saving its entries (section 13, R54)."""
        return self._as("Import")

    def _as(self, origin):
        if self.origin == "Agent":
            raise ValidationError("An agent's actions stay agent actions; an agent cannot act as the system or "
                                  "as an import.")
        return replace(self, origin=origin)
