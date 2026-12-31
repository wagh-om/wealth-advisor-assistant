import logging

from ..errors import AgentError
from ..logs import log_event
from ..memory import LongTermMemory
from ..models import SEVERITY_ORDER, Finding, Session
from ..tools import ToolRegistry
from .base import Agent

logger = logging.getLogger("advisor.analyzer")


class AnalyzerAgent(Agent):
    name = "analyzer"

    def __init__(self, tools: ToolRegistry, memory: LongTermMemory):
        self._tools = tools.only(
            "compute_metrics", "detect_unusual_amounts", "detect_duplicate_payments",
            "detect_cash_structuring", "detect_spending_trend", "detect_portfolio_risks",
            "detect_profile_risks",
        )
        self._memory = memory

    def run(self, session: Session) -> None:
        client = session.financials
        result = self._tools.call("compute_metrics", client=client)
        if not result.ok:
            raise AgentError(f"Could not compute metrics: {result.error}")
        session.metrics = result.data

        unusual = self._detect(session, "detect_unusual_amounts", client=client)
        duplicates = self._detect(session, "detect_duplicate_payments", client=client)
        # Leave flagged payments out of the trend so they aren't reported twice.
        # A duplicate's subject is "first+second"; only the second is excluded.
        already_flagged = frozenset(
            [f.subject for f in unusual] + [f.subject.split("+")[1] for f in duplicates]
        )
        findings = [
            *unusual,
            *duplicates,
            *self._detect(session, "detect_cash_structuring", client=client),
            *self._detect(session, "detect_spending_trend", client=client, exclude=already_flagged),
            *self._detect(session, "detect_portfolio_risks", client=client, metrics=session.metrics),
        ]
        if session.profile:
            findings += self._detect(session, "detect_profile_risks", client=client,
                                     metrics=session.metrics, profile=session.profile)

        session.findings = sorted(findings, key=lambda f: SEVERITY_ORDER[f.severity])
        self._compare_with_history(session)
        log_event(logger, logging.INFO, "analysis_done", findings=len(findings),
                  codes=sorted({f.code for f in findings}))

    def _detect(self, session: Session, tool: str, **kwargs) -> list[Finding]:
        """Run one detector. If it fails, record the gap and keep the others."""
        result = self._tools.call(tool, **kwargs)
        if not result.ok:
            session.warnings.append(f"Check '{tool}' did not run: {result.error}")
            return []
        return result.data

    def _compare_with_history(self, session: Session) -> None:
        last_run = self._memory.last_run(session.client_id)
        if last_run is None:
            return
        session.previous_net_worth = last_run["net_worth"]
        dismissed = self._memory.dismissed_keys(session.client_id)
        for finding in session.findings:
            if finding.key in dismissed:
                finding.history = "previously_dismissed"
            elif finding.key in last_run["findings"]:
                finding.history = "recurring"
