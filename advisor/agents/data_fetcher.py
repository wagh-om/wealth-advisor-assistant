import logging

from ..errors import AgentError
from ..logs import log_event
from ..memory import LongTermMemory
from ..models import Session
from ..tools import ToolRegistry
from .base import Agent

logger = logging.getLogger("advisor.fetcher")


class DataFetcherAgent(Agent):
    name = "data_fetcher"

    def __init__(self, tools: ToolRegistry, memory: LongTermMemory):
        self._tools = tools.only("load_client_financials", "get_crm_profile")
        self._memory = memory

    def run(self, session: Session) -> None:
        result = self._tools.call("load_client_financials", client_id=session.client_id)
        if not result.ok:
            raise AgentError(result.error)
        session.financials, warnings = result.data
        session.warnings.extend(warnings)
        self._fetch_profile(session)

    def _fetch_profile(self, session: Session) -> None:
        """Live CRM first, then the last cached profile, then carry on without."""
        result = self._tools.call("get_crm_profile", client_id=session.client_id)
        if result.ok:
            session.profile, session.profile_source = result.data, "live"
            self._memory.cache_profile(session.client_id, result.data)
        elif cached := self._memory.cached_profile(session.client_id):
            session.profile, cached_on = cached
            session.profile_source = "cache"
            session.warnings.append(f"{result.error}. Using CRM profile cached on {cached_on}")
        else:
            session.warnings.append(f"{result.error}. No cached profile, so suitability was not checked")

        if session.profile and session.profile.risk_profile is None:
            session.warnings.append("CRM has no valid risk profile, so allocation was not checked")
        log_event(logger, logging.INFO, "crm_profile_resolved", source=session.profile_source)
