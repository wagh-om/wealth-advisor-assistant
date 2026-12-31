"""Financial metrics and anomaly detectors, as pure functions.

Thresholds are named constants so they can be reviewed and tuned in one place.
They are illustrative defaults, not calibrated against real client data.
"""

from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from ..models import ClientFinancials, CrmProfile, Finding, Metrics, Transaction

NON_SPENDING = {"investment", "transfer"}

# Unusual amounts
MIN_HISTORY = 5
MODIFIED_Z_LIMIT = 3.5
MIN_RATIO_TO_MEDIAN = 2.0
SPARSE_INCOME_MULTIPLE = 2.0

# Duplicates, cash deposits, trends
DUPLICATE_WINDOW = timedelta(days=3)
CASH_REPORTING_LIMIT = 10_000  # US currency transaction report threshold
CASH_NEAR_LIMIT = 8_000
CASH_WINDOW = timedelta(days=14)
CASH_MIN_DEPOSITS = 3
TREND_MIN_PRIOR_MONTHS = 3
TREND_RATIO = 1.4

# Portfolio
CONCENTRATION_MEDIUM, CONCENTRATION_HIGH = 0.25, 0.40
LIQUIDITY_MEDIUM, LIQUIDITY_HIGH = 3.0, 1.0
DEBT_LIMIT = 0.5
DRIFT_MEDIUM, DRIFT_HIGH = 0.10, 0.25
CONTACT_GAP = timedelta(days=180)

TARGET_ALLOCATION = {
    "conservative": {"equity": 0.30, "fixed_income": 0.55, "cash": 0.15},
    "moderate": {"equity": 0.55, "fixed_income": 0.35, "cash": 0.10},
    "aggressive": {"equity": 0.80, "fixed_income": 0.15, "cash": 0.05},
}


def monthly_spending(client: ClientFinancials, exclude: frozenset[str] = frozenset()) -> dict[str, float]:
    """Spending per complete month, oldest first. Months with no spending are 0."""
    if not client.transactions:
        return {}
    # The as_of month only counts if it had finished.
    month_finished = (client.as_of + timedelta(days=1)).day == 1
    end = client.as_of if month_finished else client.as_of.replace(day=1) - timedelta(days=1)

    totals: dict[str, float] = {}
    year, month = client.transactions[0].date.year, client.transactions[0].date.month
    while (year, month) <= (end.year, end.month):
        totals[f"{year}-{month:02d}"] = 0.0
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)

    for txn in client.transactions:
        key = f"{txn.date:%Y-%m}"
        if txn.amount < 0 and txn.category not in NON_SPENDING and txn.id not in exclude and key in totals:
            totals[key] -= txn.amount
    return totals


def compute_metrics(client: ClientFinancials) -> Metrics:
    by_class: dict[str, float] = defaultdict(float)
    by_class["cash"] += client.cash
    for holding in client.holdings:
        by_class[holding.asset_class] += holding.value
    total = sum(by_class.values())

    months = monthly_spending(client)
    spend = median(months.values()) if months else None
    return Metrics(
        total_assets=round(total, 2),
        net_worth=round(total - client.liabilities, 2),
        allocation={k: round(v / total, 4) for k, v in sorted(by_class.items())} if total > 0 else {},
        typical_monthly_spend=round(spend, 2) if spend is not None else None,
        liquidity_months=round(client.cash / spend, 1) if spend else None,
        debt_to_assets=round(client.liabilities / total, 3) if total > 0 else None,
    )


def detect_unusual_amounts(client: ClientFinancials) -> list[Finding]:
    """Flag transactions far above what is normal for their category.

    Uses the median and MAD rather than mean and standard deviation, because
    a single huge transaction inflates the standard deviation enough to hide
    itself. Categories with little history fall back to a share-of-income rule.
    """
    groups: dict[tuple[str, bool], list[Transaction]] = defaultdict(list)
    for txn in client.transactions:
        groups[(txn.category, txn.amount > 0)].append(txn)

    findings = []
    income = client.monthly_income
    for (category, _), txns in groups.items():
        sizes = [abs(t.amount) for t in txns]
        typical = median(sizes)
        # The floor stops fixed amounts (rent, salary) from having zero spread.
        spread = max(median(abs(s - typical) for s in sizes), typical * 0.05)

        for txn, size in zip(txns, sizes):
            if len(txns) >= MIN_HISTORY:
                if typical == 0 or size < typical * MIN_RATIO_TO_MEDIAN:
                    continue
                if 0.6745 * (size - typical) / spread < MODIFIED_Z_LIMIT:
                    continue
                reason = f"{size / typical:.1f}x the usual {category} amount of ${typical:,.0f}"
                is_high = size >= (income if income else typical * 10)
            else:
                if income is None or size < income * SPARSE_INCOME_MULTIPLE:
                    continue
                reason = f"{size / income:.1f}x monthly income, with little {category} history to compare"
                is_high = True
            findings.append(Finding(
                code="unusual_amount",
                subject=txn.id,
                severity="high" if is_high else "medium",
                detail=f"${size:,.2f} {'from' if txn.amount > 0 else 'to'} {txn.counterparty} "
                       f"on {txn.date}: {reason}",
            ))
    return findings


def detect_duplicate_payments(client: ClientFinancials) -> list[Finding]:
    findings = []
    last_seen: dict[tuple[str, float], Transaction] = {}
    for txn in client.transactions:
        if txn.amount >= 0:
            continue
        key = (txn.counterparty.lower(), txn.amount)
        earlier = last_seen.get(key)
        if earlier and txn.date - earlier.date <= DUPLICATE_WINDOW:
            findings.append(Finding(
                code="possible_duplicate",
                subject=f"{earlier.id}+{txn.id}",
                severity="medium",
                detail=f"Two payments of ${-txn.amount:,.2f} to {txn.counterparty} "
                       f"on {earlier.date} and {txn.date}",
            ))
        last_seen[key] = txn
    return findings


def detect_cash_structuring(client: ClientFinancials) -> list[Finding]:
    """Several cash deposits just under the reporting limit in a short window."""
    deposits = [
        t for t in client.transactions
        if t.category == "cash_deposit" and CASH_NEAR_LIMIT <= t.amount < CASH_REPORTING_LIMIT
    ]
    findings, start = [], 0
    while start < len(deposits):
        cluster = [t for t in deposits[start:] if t.date - deposits[start].date <= CASH_WINDOW]
        if len(cluster) < CASH_MIN_DEPOSITS:
            start += 1
            continue
        findings.append(Finding(
            code="cash_structuring",
            subject=cluster[0].id,
            severity="high",
            detail=f"{len(cluster)} cash deposits between ${CASH_NEAR_LIMIT:,} and "
                   f"${CASH_REPORTING_LIMIT:,} from {cluster[0].date} to {cluster[-1].date}, "
                   f"totalling ${sum(t.amount for t in cluster):,.2f}",
        ))
        start += len(cluster)
    return findings


def detect_spending_trend(client: ClientFinancials, exclude: frozenset[str] = frozenset()) -> list[Finding]:
    """Compare the latest complete month with earlier ones.

    exclude holds transactions already flagged as unusual, so that one large
    payment isn't reported a second time as a trend.
    """
    months = list(monthly_spending(client, exclude).items())
    if len(months) <= TREND_MIN_PRIOR_MONTHS:
        return []
    (latest_month, latest), prior = months[-1], [total for _, total in months[:-1]]
    baseline = median(prior)
    if baseline <= 0 or latest < baseline * TREND_RATIO:
        return []
    return [Finding(
        code="spending_increase",
        subject=latest_month,
        severity="medium",
        detail=f"Spending of ${latest:,.0f} in {latest_month} is {latest / baseline - 1:.0%} above "
               f"the ${baseline:,.0f} median of earlier months, excluding one-off items",
    )]


def detect_portfolio_risks(client: ClientFinancials, metrics: Metrics) -> list[Finding]:
    findings = []
    if metrics.total_assets > 0:
        for holding in client.holdings:
            share = holding.value / metrics.total_assets
            if not holding.diversified and share > CONCENTRATION_MEDIUM:
                findings.append(Finding(
                    code="concentration",
                    subject=holding.symbol,
                    severity="high" if share > CONCENTRATION_HIGH else "medium",
                    detail=f"{holding.symbol} is {share:.0%} of total assets",
                ))
    months = metrics.liquidity_months
    if months is not None and months < LIQUIDITY_MEDIUM:
        findings.append(Finding(
            code="low_liquidity",
            subject="cash",
            severity="high" if months < LIQUIDITY_HIGH else "medium",
            detail=f"Cash covers {months:.1f} months of typical spending",
        ))
    if metrics.debt_to_assets is not None and metrics.debt_to_assets > DEBT_LIMIT:
        findings.append(Finding(
            code="high_debt",
            subject="liabilities",
            severity="medium",
            detail=f"Liabilities are {metrics.debt_to_assets:.0%} of total assets",
        ))
    return findings


def detect_profile_risks(client: ClientFinancials, metrics: Metrics, profile: CrmProfile) -> list[Finding]:
    """Checks that need CRM context: suitability and contact gaps."""
    findings = []
    target = TARGET_ALLOCATION.get(profile.risk_profile or "")
    if target and metrics.allocation:
        classes = target.keys() | metrics.allocation.keys()
        drift = {c: metrics.allocation.get(c, 0.0) - target.get(c, 0.0) for c in classes}
        worst = max(sorted(drift), key=lambda c: abs(drift[c]))
        if abs(drift[worst]) > DRIFT_MEDIUM:
            findings.append(Finding(
                code="allocation_drift",
                subject=worst,
                severity="high" if abs(drift[worst]) > DRIFT_HIGH else "medium",
                detail=f"{worst.replace('_', ' ')} is {metrics.allocation.get(worst, 0):.0%} of assets "
                       f"against a {target.get(worst, 0):.0%} target for a {profile.risk_profile} profile",
            ))
    if profile.last_contact and client.as_of - profile.last_contact > CONTACT_GAP:
        days = (client.as_of - profile.last_contact).days
        findings.append(Finding(
            code="contact_gap",
            subject="last_contact",
            severity="low",
            detail=f"Last recorded contact was {days} days before the data date",
        ))
    return findings
