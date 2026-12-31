"""Human-in-the-loop checkpoint."""

from abc import ABC, abstractmethod
from collections.abc import Callable

from .models import ReviewDecision, Session


class Reviewer(ABC):
    @abstractmethod
    def review(self, session: Session) -> ReviewDecision: ...


class DeferredReviewer(Reviewer):
    """For unattended runs. Nothing is approved without a person."""

    def review(self, session: Session) -> ReviewDecision:
        return ReviewDecision("pending_review", "No reviewer was available for this run")


class ConsoleReviewer(Reviewer):
    def __init__(self, ask: Callable[[str], str] = input, show: Callable[[str], None] = print):
        self._ask = ask
        self._show = show

    def review(self, session: Session) -> ReviewDecision:
        self._show(f"\nReview needed for {session.client_id}: {'; '.join(session.review_reasons)}")
        for warning in session.warnings:
            self._show(f"  warning: {warning}")
        for number, rec in enumerate(session.recommendations, start=1):
            self._show(f"  {number}. [{rec.priority}] {rec.action}\n     {rec.rationale}")
        try:
            return self._decide(session)
        except (EOFError, KeyboardInterrupt):
            return ReviewDecision("pending_review", "Review was interrupted")

    def _decide(self, session: Session) -> ReviewDecision:
        while True:
            choice = self._ask("[a]pprove all, [d]ismiss some, [r]eject, [l]ater: ").strip().lower()
            if choice == "a":
                return ReviewDecision("approved", self._ask("Note (optional): ").strip())
            if choice == "l":
                return ReviewDecision("pending_review", "Reviewer postponed the decision")
            if choice == "r":
                return ReviewDecision("rejected", self._ask("Reason: ").strip())
            if choice == "d" and session.recommendations:
                return self._dismiss_some(session)
            self._show("Please choose one of the listed options.")

    def _dismiss_some(self, session: Session) -> ReviewDecision:
        count = len(session.recommendations)
        while True:
            answer = self._ask("Numbers to dismiss, separated by commas: ")
            try:
                numbers = {int(part) for part in answer.split(",")}
            except ValueError:
                numbers = set()
            if numbers and all(1 <= n <= count for n in numbers):
                break
            self._show(f"Enter numbers from 1 to {count}.")
        dismissed = tuple(session.recommendations[n - 1].finding_key for n in sorted(numbers))
        return ReviewDecision("approved_with_changes", self._ask("Reason: ").strip(), dismissed)
