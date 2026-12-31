from dataclasses import dataclass, field
from datetime import date

SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass(frozen=True)
class Transaction:
    id: str
    date: date
    amount: float  # positive = money in, negative = money out
    category: str
    counterparty: str


@dataclass(frozen=True)
class Holding:
    symbol: str
    asset_class: str
    value: float
    diversified: bool = False  # broad funds are exempt from concentration checks


@dataclass(frozen=True)
class ClientFinancials:
    client_id: str
    name: str
    as_of: date
    cash: float
    liabilities: float
    monthly_income: float | None
    holdings: tuple[Holding, ...]
    transactions: tuple[Transaction, ...]


@dataclass(frozen=True)
class CrmProfile:
    risk_profile: str | None
    goals: tuple[str, ...]
    last_contact: date | None


@dataclass(frozen=True)
class Metrics:
    total_assets: float
    net_worth: float
    allocation: dict[str, float]  # asset class -> share of total assets
    typical_monthly_spend: float | None
    liquidity_months: float | None
    debt_to_assets: float | None


@dataclass
class Finding:
    code: str
    subject: str  # what it is about: a transaction id, symbol, month...
    severity: str
    detail: str
    history: str = "new"  # new | recurring | previously_dismissed

    @property
    def key(self) -> str:
        """Stable identity, used to recognise the same finding across runs."""
        return f"{self.code}:{self.subject}"


@dataclass(frozen=True)
class Recommendation:
    priority: str
    action: str
    rationale: str
    finding_key: str


@dataclass(frozen=True)
class ReviewDecision:
    status: str  # approved | approved_with_changes | rejected | pending_review
    note: str = ""
    dismissed: tuple[str, ...] = ()  # keys of findings the reviewer dismissed


@dataclass
class Session:
    """Short-term memory: everything the agents share during one run."""

    run_id: str
    client_id: str
    financials: ClientFinancials | None = None
    profile: CrmProfile | None = None
    profile_source: str = "unavailable"  # live | cache | unavailable
    metrics: Metrics | None = None
    findings: list[Finding] = field(default_factory=list)
    recommendations: list[Recommendation] = field(default_factory=list)
    previous_net_worth: float | None = None
    warnings: list[str] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    review: ReviewDecision | None = None
    error: str | None = None
