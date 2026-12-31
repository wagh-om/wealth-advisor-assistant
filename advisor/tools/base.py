"""The interface between agents and everything outside them.

Agents call tools by name through a ToolRegistry and always get a ToolResult
back. Retries, timing and error capture live here so agents don't repeat them.
"""

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from ..errors import ToolError, TransientToolError
from ..logs import log_event

logger = logging.getLogger("advisor.tools")


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None
    attempts: int = 1


class Tool(ABC):
    name: str

    @abstractmethod
    def run(self, **kwargs) -> Any:
        """Do the work. Raise TransientToolError if a retry might succeed."""


class FunctionTool(Tool):
    """Wraps a plain function, so pure logic needs no class of its own."""

    def __init__(self, name: str, func: Callable[..., Any]):
        self.name = name
        self._func = func

    def run(self, **kwargs) -> Any:
        return self._func(**kwargs)


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool] = (), max_attempts: int = 3, backoff: float = 0.2):
        self._tools = {tool.name: tool for tool in tools}
        self._max_attempts = max_attempts
        self._backoff = backoff

    def only(self, *names: str) -> "ToolRegistry":
        """A restricted view, so each agent sees just the tools it needs."""
        missing = set(names) - set(self._tools)
        if missing:
            raise ValueError(f"Unknown tools: {sorted(missing)}")
        return ToolRegistry(
            (self._tools[name] for name in names), self._max_attempts, self._backoff
        )

    def call(self, name: str, **kwargs) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(ok=False, error=f"Tool '{name}' is not available")

        for attempt in range(1, self._max_attempts + 1):
            started = time.perf_counter()
            try:
                data = tool.run(**kwargs)
            except TransientToolError as exc:
                log_event(logger, logging.WARNING, "tool_retryable_error",
                          tool=name, attempt=attempt, error=exc)
                if attempt == self._max_attempts:
                    return ToolResult(ok=False, error=str(exc), attempts=attempt)
                time.sleep(self._backoff * 2 ** (attempt - 1))
            except ToolError as exc:
                log_event(logger, logging.WARNING, "tool_failed", tool=name, error=exc)
                return ToolResult(ok=False, error=str(exc), attempts=attempt)
            except Exception as exc:  # a bug in one tool must not end the run
                logger.exception("tool_crashed", extra={"fields": {"tool": name}})
                return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}", attempts=attempt)
            else:
                elapsed = round((time.perf_counter() - started) * 1000, 1)
                log_event(logger, logging.DEBUG, "tool_ok", tool=name, attempt=attempt, ms=elapsed)
                return ToolResult(ok=True, data=data, attempts=attempt)
        raise ValueError("max_attempts must be at least 1")
