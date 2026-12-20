"""AgentOps Python SDK."""

from agentops.catalog import cost_breakdown, estimate_cost_usd, provider_cost_usd
from agentops.client import AgentOps
from agentops.credentials import credentials_available, get_api_key, require_api_key
from agentops.errors import AgentOpsError, GrokAPIError, MissingCredentialsError, TraceExportError
from agentops.eval import ExactMatch, LLMJudge, RuleCheck, StructuredOutput, evaluate
from agentops.grok import GrokClient

__all__ = [
    "AgentOps",
    "AgentOpsError",
    "ExactMatch",
    "GrokAPIError",
    "GrokClient",
    "LLMJudge",
    "MissingCredentialsError",
    "RuleCheck",
    "StructuredOutput",
    "TraceExportError",
    "cost_breakdown",
    "credentials_available",
    "estimate_cost_usd",
    "evaluate",
    "get_api_key",
    "provider_cost_usd",
    "require_api_key",
]

__version__ = "0.4.0"
