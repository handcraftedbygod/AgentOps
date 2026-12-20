"""AgentOps error types."""


class AgentOpsError(Exception):
    """Base error for AgentOps."""


class MissingCredentialsError(AgentOpsError):
    """Raised when a Grok call is requested and no API key is in the environment."""


class GrokAPIError(AgentOpsError):
    """Raised when the official Grok API returns an error."""

    def __init__(self, message: str, *, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class TraceExportError(AgentOpsError):
    """Raised when a finished trace cannot be stored."""
