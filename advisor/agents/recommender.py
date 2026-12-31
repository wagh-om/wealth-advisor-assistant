import logging

from ..logs import log_event
from ..models import Recommendation, Session
from .base import Agent

logger = logging.getLogger("advisor.recommender")

ACTIONS = {
    "unusual_amount": "Confirm the purpose of this transaction with the client",
    "possible_duplicate": "Ask the client whether both payments were intended and dispute one if not",
    "cash_structuring": "Refer to compliance before discussing these deposits with the client",
    "spending_increase": "Review recent spending and check that the financial plan still holds",
    "concentration": "Discuss a staged plan to diversify, including the tax impact of selling",
    "low_liquidity": "Build cash reserves towards at least three months of spending",
    "high_debt": "Review debt costs and repayment options",
    "allocation_drift": "Review rebalancing towards the target allocation",
    "contact_gap": "Schedule a check-in with the client",
}


class RecommenderAgent(Agent):
    """Turns findings into suggested actions for the advisor.

    It proposes conversations and reviews, never trades.
    """

    name = "recommender"

    def run(self, session: Session) -> None:
        session.recommendations = [
            Recommendation(
                priority=finding.severity,
                action=ACTIONS.get(finding.code, "Review this finding manually"),
                rationale=finding.detail,
                finding_key=finding.key,
            )
            for finding in session.findings
        ]
        log_event(logger, logging.INFO, "recommendations_ready", count=len(session.recommendations))
