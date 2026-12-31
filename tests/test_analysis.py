import unittest
from datetime import date

from advisor.models import ClientFinancials, CrmProfile, Holding, Transaction
from advisor.tools import analysis


def make_client(transactions=(), holdings=(), cash=50_000, liabilities=0,
                income=10_000, as_of=date(2026, 12, 31)):
    rows = [Transaction(f"T{i}", *row) for i, row in enumerate(transactions, start=1)]
    return ClientFinancials("X", "Test", as_of, cash, liabilities, income,
                            tuple(holdings), tuple(sorted(rows, key=lambda t: t.date)))


def monthly(amounts, category="groceries", start_month=1):
    return [(date(2026, start_month + i, 5), -a, category, "Shop") for i, a in enumerate(amounts)]


class UnusualAmountTests(unittest.TestCase):
    def test_flags_outlier_in_established_category(self):
        findings = analysis.detect_unusual_amounts(make_client(monthly([100, 110, 95, 105, 100, 900])))
        self.assertEqual([f.subject for f in findings], ["T6"])
        self.assertEqual(findings[0].severity, "medium")

    def test_identical_amounts_do_not_divide_by_zero(self):
        self.assertEqual(analysis.detect_unusual_amounts(make_client(monthly([100] * 6))), [])

    def test_sparse_category_uses_income(self):
        wire = [(date(2026, 5, 1), -30_000, "wire", "Someone")]
        self.assertEqual(analysis.detect_unusual_amounts(make_client(wire))[0].severity, "high")
        self.assertEqual(analysis.detect_unusual_amounts(make_client(wire, income=None)), [])

    def test_refund_is_not_compared_with_spending(self):
        rows = monthly([100] * 5) + [(date(2026, 6, 5), 400, "groceries", "Shop")]
        self.assertEqual(analysis.detect_unusual_amounts(make_client(rows)), [])


class DuplicateTests(unittest.TestCase):
    def test_window_boundary(self):
        def pair(second_day):
            return make_client([(date(2026, 5, 1), -75, "bills", "Gym"),
                                (date(2026, 5, second_day), -75, "bills", "gym")])
        self.assertEqual(len(analysis.detect_duplicate_payments(pair(4))), 1)
        self.assertEqual(analysis.detect_duplicate_payments(pair(5)), [])


class StructuringTests(unittest.TestCase):
    def deposits(self, *pairs):
        return make_client([(date(2026, 5, d), a, "cash_deposit", "Branch") for d, a in pairs])

    def test_three_near_limit_deposits(self):
        found = analysis.detect_cash_structuring(self.deposits((1, 9_000), (5, 9_500), (15, 8_000)))
        self.assertEqual(len(found), 1)

    def test_two_deposits_or_at_limit_are_ignored(self):
        self.assertEqual(analysis.detect_cash_structuring(
            self.deposits((1, 9_000), (5, 9_500), (6, 10_000))), [])

    def test_cluster_found_after_an_isolated_deposit(self):
        found = analysis.detect_cash_structuring(
            self.deposits((1, 9_000), (16, 9_000), (17, 9_000), (18, 9_000)))
        self.assertEqual([f.subject for f in found], ["T2"])


class TrendTests(unittest.TestCase):
    def test_increase_is_flagged(self):
        found = analysis.detect_spending_trend(make_client(monthly([1000, 1000, 1000, 1500], start_month=9)))
        self.assertEqual([f.subject for f in found], ["2026-12"])

    def test_unfinished_month_is_ignored(self):
        client = make_client(monthly([1000, 1000, 1000, 1000, 5000], start_month=8),
                             as_of=date(2026, 12, 15))
        self.assertEqual(analysis.detect_spending_trend(client), [])

    def test_excluded_transactions_do_not_count(self):
        client = make_client(monthly([1000, 1000, 1000, 5000], start_month=9))
        self.assertEqual(analysis.detect_spending_trend(client, frozenset({"T4"})), [])

    def test_too_little_history(self):
        self.assertEqual(analysis.detect_spending_trend(
            make_client(monthly([1000, 1000, 5000], start_month=10))), [])


class PortfolioTests(unittest.TestCase):
    def test_empty_client_does_not_crash(self):
        client = make_client(cash=0)
        metrics = analysis.compute_metrics(client)
        self.assertIsNone(metrics.liquidity_months)
        self.assertEqual(metrics.allocation, {})
        self.assertEqual(analysis.detect_portfolio_risks(client, metrics), [])

    def test_concentration_skips_diversified_funds(self):
        client = make_client(cash=10, holdings=[Holding("FUND", "equity", 50, True),
                                                Holding("STOCK", "equity", 40)])
        found = analysis.detect_portfolio_risks(client, analysis.compute_metrics(client))
        self.assertEqual([(f.subject, f.severity) for f in found], [("STOCK", "medium")])

    def test_drift_needs_a_risk_profile(self):
        client = make_client(cash=0, holdings=[Holding("FUND", "equity", 100, True)])
        metrics = analysis.compute_metrics(client)
        known = analysis.detect_profile_risks(client, metrics, CrmProfile("conservative", (), None))
        unknown = analysis.detect_profile_risks(client, metrics, CrmProfile(None, (), None))
        self.assertEqual([(f.code, f.subject, f.severity) for f in known],
                         [("allocation_drift", "equity", "high")])
        self.assertEqual(unknown, [])


if __name__ == "__main__":
    unittest.main()
