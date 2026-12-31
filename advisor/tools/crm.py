"""Simulated CRM API and the tool that wraps it.

MockCrmApi stands in for an HTTP client. To use a real CRM, write a class with
the same get_contact method; CrmProfileTool and the agents stay as they are.
"""

import json
from datetime import date
from pathlib import Path

from ..errors import ToolError, TransientToolError
from ..models import CrmProfile
from .base import Tool

RISK_PROFILES = ("conservative", "moderate", "aggressive")


class MockCrmApi:
    """mode: 'ok', 'flaky' (each client's first call fails) or 'down'."""

    def __init__(self, path: Path, mode: str = "ok"):
        self._path = path
        self._mode = mode
        self._called: set[str] = set()

    def get_contact(self, client_id: str) -> tuple[int, dict]:
        """Return (status_code, body), as an HTTP API would."""
        first_call = client_id not in self._called
        self._called.add(client_id)
        if self._mode == "down" or (self._mode == "flaky" and first_call):
            return 503, {"error": "service unavailable"}

        contacts = json.loads(self._path.read_text(encoding="utf-8"))
        if client_id not in contacts:
            return 404, {"error": "contact not found"}
        return 200, contacts[client_id]


class CrmProfileTool(Tool):
    name = "get_crm_profile"

    def __init__(self, api: MockCrmApi):
        self._api = api

    def run(self, client_id: str) -> CrmProfile:
        status, body = self._api.get_contact(client_id)
        if status == 429 or status >= 500:
            raise TransientToolError(f"CRM returned {status}")
        if status != 200:
            raise ToolError(f"CRM returned {status}: {body.get('error', 'unknown error')}")

        risk_profile = body.get("risk_profile")
        try:
            last_contact = date.fromisoformat(body["last_contact"])
        except (KeyError, TypeError, ValueError):
            last_contact = None
        return CrmProfile(
            risk_profile=risk_profile if risk_profile in RISK_PROFILES else None,
            goals=tuple(body.get("goals") or ()),
            last_contact=last_contact,
        )
