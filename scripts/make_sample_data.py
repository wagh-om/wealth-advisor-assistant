"""Regenerates data/clients.json and data/crm.json. All people are fictional.

The seed is fixed, so the output is the same every time.
"""

import json
import random
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MONTHS = [f"2026-{month:02d}" for month in range(7, 13)]


class TransactionBuilder:
    def __init__(self, client_id: str, seed: int):
        self._prefix = client_id
        self._random = random.Random(seed)
        self.rows: list[dict] = []

    def add(self, day: str, amount: float, category: str, counterparty: str) -> None:
        self.rows.append({
            "id": f"{self._prefix}-T{len(self.rows) + 1:03d}",
            "date": day,
            "amount": round(amount, 2),
            "category": category,
            "counterparty": counterparty,
        })

    def routine(self, salary: float, housing: float, groceries: float, dining: float) -> None:
        for month in MONTHS:
            self.add(f"{month}-01", salary, "salary", "Employer payroll")
            self.add(f"{month}-02", -housing, "housing", "Mortgage payment")
            for day in ("06", "13", "20", "27"):
                self.add(f"{month}-{day}", -groceries * self._random.uniform(0.8, 1.2),
                         "groceries", "Supermarket")
            for day in ("10", "24"):
                self.add(f"{month}-{day}", -dining * self._random.uniform(0.7, 1.3),
                         "dining", "Restaurants")


def build_clients() -> list[dict]:
    # C001: large wire, double payment, single-stock concentration
    first = TransactionBuilder("C001", seed=1)
    first.routine(salary=14_000, housing=3_200, groceries=220, dining=180)
    first.add("2026-11-18", -48_000, "wire", "Harbor Point Holdings")
    first.add("2026-12-09", -1_850, "home_repair", "Northside Roofing")
    first.add("2026-12-10", -1_850, "home_repair", "Northside Roofing")

    # C002: nothing wrong, should pass without review
    second = TransactionBuilder("C002", seed=2)
    second.routine(salary=9_500, housing=2_100, groceries=160, dining=120)

    # C003: cash deposits under the reporting limit, thin reserves, rising spending
    third = TransactionBuilder("C003", seed=3)
    third.routine(salary=7_000, housing=2_400, groceries=190, dining=150)
    for day, amount in (("2026-10-05", 9_200), ("2026-10-08", 9_500), ("2026-10-14", 8_900)):
        third.add(day, amount, "cash_deposit", "Branch deposit")
    third.add("2026-12-12", -1_400, "travel", "Skyline Airways")
    third.add("2026-12-19", -1_100, "travel", "Coastal Hotels")

    # C004: damaged rows, no income, not in the CRM
    fourth = TransactionBuilder("C004", seed=4)
    fourth.add("2026-10-03", -900, "housing", "Rent")
    fourth.add("2026-11-03", -900, "housing", "Rent")
    fourth.add("2026-12-03", -900, "housing", "Rent")
    fourth.rows += [
        {"id": "C004-T004", "date": "2026-13-45", "amount": -50,
         "category": "dining", "counterparty": "Restaurants"},
        {"id": "C004-T005", "date": "2026-12-05", "amount": "fifty",
         "category": "dining", "counterparty": "Restaurants"},
        {"id": "C004-T001", "date": "2026-12-06", "amount": -40,
         "category": "dining", "counterparty": "Restaurants"},
    ]

    def client(client_id, name, cash, liabilities, income, holdings, builder):
        return {
            "client_id": client_id, "name": name, "as_of": "2026-12-31",
            "cash": cash, "liabilities": liabilities, "monthly_income": income,
            "holdings": holdings, "transactions": builder.rows,
        }

    def holding(symbol, asset_class, value, diversified=False):
        return {"symbol": symbol, "asset_class": asset_class, "value": value,
                "diversified": diversified}

    return [
        client("C001", "Morgan Ellis", 62_000, 310_000, 14_000, [
            holding("NOVA", "equity", 410_000),
            holding("TOTALMKT", "equity", 180_000, True),
            holding("AGGBOND", "fixed_income", 140_000, True),
        ], first),
        client("C002", "Priya Raman", 45_000, 95_000, 9_500, [
            holding("TOTALMKT", "equity", 235_000, True),
            holding("AGGBOND", "fixed_income", 150_000, True),
        ], second),
        client("C003", "Daniel Osei", 3_100, 60_000, 7_000, [
            holding("TOTALMKT", "equity", 52_000, True),
            holding("AGGBOND", "fixed_income", 41_000, True),
        ], third),
        client("C004", "Alex Chen", 8_000, 0, None, [
            holding("TOTALMKT", "equity", 20_000, True),
        ], fourth),
    ]


CRM = {
    "C001": {"risk_profile": "moderate", "goals": ["Retire at 60", "Fund college costs"],
             "last_contact": "2026-10-20"},
    "C002": {"risk_profile": "moderate", "goals": ["Buy a second home"],
             "last_contact": "2026-11-12"},
    "C003": {"risk_profile": "conservative", "goals": ["Pay down debt"],
             "last_contact": "2026-04-02"},
}


if __name__ == "__main__":
    DATA_DIR.mkdir(exist_ok=True)
    for name, content in (("clients.json", build_clients()), ("crm.json", CRM)):
        (DATA_DIR / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
