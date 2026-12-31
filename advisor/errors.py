class AdvisorError(Exception):
    """Base class for errors the system knows how to handle."""


class ToolError(AdvisorError):
    """A tool failed and retrying will not help (bad input, not found)."""


class TransientToolError(ToolError):
    """A tool failed in a way that may succeed on retry (timeout, 503)."""


class AgentError(AdvisorError):
    """An agent could not produce the output its step requires."""
