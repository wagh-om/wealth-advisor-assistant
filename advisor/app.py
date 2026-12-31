"""Wires the concrete pieces together. Nothing else knows about all of them."""

from pathlib import Path

from .agents import AnalyzerAgent, DataFetcherAgent, RecommenderAgent
from .memory import LongTermMemory
from .orchestrator import Orchestrator
from .review import Reviewer
from .tools import FunctionTool, ToolRegistry, analysis
from .tools.client_data import ClientDataTool
from .tools.crm import CrmProfileTool, MockCrmApi

ANALYSIS_FUNCTIONS = (
    analysis.compute_metrics,
    analysis.detect_unusual_amounts,
    analysis.detect_duplicate_payments,
    analysis.detect_cash_structuring,
    analysis.detect_spending_trend,
    analysis.detect_portfolio_risks,
    analysis.detect_profile_risks,
)


def build_orchestrator(clients_file: Path, crm_file: Path, memory_file: Path,
                       reviewer: Reviewer, crm_mode: str = "ok",
                       backoff: float = 0.2) -> Orchestrator:
    tools = ToolRegistry(
        [
            ClientDataTool(clients_file),
            CrmProfileTool(MockCrmApi(crm_file, crm_mode)),
            *(FunctionTool(func.__name__, func) for func in ANALYSIS_FUNCTIONS),
        ],
        backoff=backoff,
    )
    memory = LongTermMemory(memory_file)
    return Orchestrator(
        fetcher=DataFetcherAgent(tools, memory),
        analyzer=AnalyzerAgent(tools, memory),
        recommender=RecommenderAgent(),
        reviewer=reviewer,
        memory=memory,
    )
