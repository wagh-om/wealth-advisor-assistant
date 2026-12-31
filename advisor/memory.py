"""Long-term memory: past run summaries and the last good CRM profile.

Short-term memory is the Session object in models.py.
"""

import json
import logging
import os
from datetime import date, datetime, timezone
from pathlib import Path

from .logs import log_event
from .models import CrmProfile, Session

logger = logging.getLogger("advisor.memory")

MAX_RUNS_PER_CLIENT = 20


class LongTermMemory:
    def __init__(self, path: Path):
        self.path = path
        self._data = self._load()

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            return data
        except FileNotFoundError:
            return {}
        except ValueError as exc:
            # Keep the damaged file for inspection rather than overwriting it.
            backup = self.path.with_suffix(".corrupt")
            os.replace(self.path, backup)
            log_event(logger, logging.ERROR, "memory_corrupt", error=exc, backup=backup.name)
            return {}

    def _save(self) -> None:
        """Write atomically. A failed save is logged but never ends a run."""
        temp = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError as exc:
            log_event(logger, logging.ERROR, "memory_write_failed", error=exc)

    def _client(self, client_id: str) -> dict:
        return self._data.setdefault(client_id, {"runs": [], "profile": None})

    def last_run(self, client_id: str) -> dict | None:
        runs = self._client(client_id)["runs"]
        return runs[-1] if runs else None

    def dismissed_keys(self, client_id: str) -> set[str]:
        return {key for run in self._client(client_id)["runs"] for key in run["dismissed"]}

    def remember_run(self, session: Session) -> None:
        runs = self._client(session.client_id)["runs"]
        runs.append(
            {
                "run_id": session.run_id,
                "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "net_worth": session.metrics.net_worth if session.metrics else None,
                "findings": [f.key for f in session.findings],
                "dismissed": list(session.review.dismissed) if session.review else [],
                "review": session.review.status if session.review else "not_required",
            }
        )
        del runs[:-MAX_RUNS_PER_CLIENT]
        self._save()

    def cache_profile(self, client_id: str, profile: CrmProfile) -> None:
        self._client(client_id)["profile"] = {
            "cached_on": date.today().isoformat(),
            "risk_profile": profile.risk_profile,
            "goals": list(profile.goals),
            "last_contact": profile.last_contact.isoformat() if profile.last_contact else None,
        }
        self._save()

    def cached_profile(self, client_id: str) -> tuple[CrmProfile, str] | None:
        """Return the cached profile and the date it was cached, if there is one."""
        raw = self._client(client_id)["profile"]
        if raw is None:
            return None
        last_contact = raw["last_contact"]
        profile = CrmProfile(
            risk_profile=raw["risk_profile"],
            goals=tuple(raw["goals"]),
            last_contact=date.fromisoformat(last_contact) if last_contact else None,
        )
        return profile, raw["cached_on"]
