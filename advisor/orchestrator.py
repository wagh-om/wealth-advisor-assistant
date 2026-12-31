import logging
import time
import uuid

from .agents import Agent
from .errors import AgentError
from .logs import current_run, log_event
from .memory import LongTermMemory
from .models import Session
from .report import build_report
from .review import Reviewer

logger = logging.getLogger("advisor.orchestrator")


class Orchestrator:
    """Chooses the next step from the session state until nothing is left to do."""

    def __init__(self, fetcher: Agent, analyzer: Agent, recommender: Agent,
                 reviewer: Reviewer, memory: LongTermMemory):
        self._agents = {"fetch": fetcher, "analyze": analyzer, "recommend": recommender}
        self._reviewer = reviewer
        self._memory = memory

    def run(self, client_id: str) -> dict:
        session = Session(run_id=uuid.uuid4().hex[:12], client_id=client_id)
        token = current_run.set(session.run_id)
        try:
            log_event(logger, logging.INFO, "run_started", client_id=client_id)
            while step := self._next_step(session):
                log_event(logger, logging.INFO, "step_selected", step=step)
                self._execute(step, session)
            if session.financials is not None:
                self._memory.remember_run(session)
            report = build_report(session)
            log_event(logger, logging.INFO, "run_finished", status=report["status"])
            return report
        finally:
            current_run.reset(token)

    def _next_step(self, session: Session) -> str | None:
        status = {entry["step"]: entry["status"] for entry in session.steps}
        if "fetch" not in status:
            return "fetch"
        if status["fetch"] == "failed":
            return None  # nothing to analyze
        if "analyze" not in status:
            return "analyze"
        if status["analyze"] == "ok" and "recommend" not in status:
            return "recommend"
        if "review" not in status:
            session.review_reasons = self._review_reasons(session)
            if session.review_reasons:
                return "review"
        return None

    @staticmethod
    def _review_reasons(session: Session) -> list[str]:
        reasons = []
        if any(entry["status"] == "failed" for entry in session.steps):
            reasons.append("a step failed")
        if any(f.severity == "high" for f in session.findings):
            reasons.append("high-severity findings")
        if session.warnings:
            reasons.append("incomplete or degraded data")
        return reasons

    def _execute(self, step: str, session: Session) -> None:
        started = time.perf_counter()
        status = "ok"
        try:
            if step == "review":
                session.review = self._reviewer.review(session)
                log_event(logger, logging.INFO, "review_decision",
                          decision=session.review.status, dismissed=len(session.review.dismissed))
            else:
                self._agents[step].run(session)
        except AgentError as exc:
            status, session.error = "failed", str(exc)
            log_event(logger, logging.ERROR, "step_failed", step=step, error=exc)
        except Exception as exc:  # keep a batch alive if one client hits a bug
            status, session.error = "failed", f"Unexpected {type(exc).__name__} in {step}"
            logger.exception("step_crashed", extra={"fields": {"step": step},
                                                    "run_id": session.run_id})
        session.steps.append({
            "step": step,
            "status": status,
            "ms": round((time.perf_counter() - started) * 1000, 1),
        })
