from abc import ABC, abstractmethod

from ..models import Session


class Agent(ABC):
    """Reads what it needs from the session and writes its results back.

    Agents never call each other. The orchestrator decides who runs next.
    """

    name: str

    @abstractmethod
    def run(self, session: Session) -> None:
        """Raise AgentError if the step cannot produce a usable result."""
