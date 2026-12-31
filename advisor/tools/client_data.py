"""Loads client financials from JSON and turns them into typed models.

Bad rows are skipped and reported. Missing balances are fatal, because every
figure downstream would be wrong without them.
"""

import json
import math
from datetime import date
from pathlib import Path

from ..errors import ToolError
from ..models import ClientFinancials, Holding, Transaction
from .base import Tool


def _number(raw: dict, key: str) -> float:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"'{key}' is missing or not a number")
    return float(value)


def _text(raw: dict, key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"'{key}' is missing or empty")
    return value.strip()


def _date(raw: dict, key: str) -> date:
    try:
        return date.fromisoformat(_text(raw, key))
    except ValueError:
        raise ValueError(f"'{key}' is not a valid YYYY-MM-DD date") from None


def _transaction(raw: dict) -> Transaction:
    return Transaction(
        id=_text(raw, "id"),
        date=_date(raw, "date"),
        amount=_number(raw, "amount"),
        category=_text(raw, "category").lower(),
        counterparty=_text(raw, "counterparty"),
    )


def _holding(raw: dict) -> Holding:
    value = _number(raw, "value")
    if value < 0:
        raise ValueError("'value' is negative")
    return Holding(
        symbol=_text(raw, "symbol"),
        asset_class=_text(raw, "asset_class").lower(),
        value=value,
        diversified=raw.get("diversified") is True,
    )


def _parse_rows(raw: dict, key: str, parse, warnings: list[str]) -> list:
    rows = raw.get(key)
    if not isinstance(rows, list):
        warnings.append(f"No usable {key} list in client data")
        return []
    parsed = []
    for index, row in enumerate(rows, start=1):
        try:
            if not isinstance(row, dict):
                raise ValueError("row is not an object")
            parsed.append(parse(row))
        except ValueError as exc:
            warnings.append(f"Skipped {key} row {index}: {exc}")
    return parsed


def parse_client(raw: dict) -> tuple[ClientFinancials, list[str]]:
    warnings: list[str] = []
    try:
        client_id, as_of = _text(raw, "client_id"), _date(raw, "as_of")
        cash, liabilities = _number(raw, "cash"), _number(raw, "liabilities")
    except ValueError as exc:
        raise ToolError(f"Client record is unusable: {exc}") from exc

    try:
        monthly_income = _number(raw, "monthly_income")
        if monthly_income <= 0:
            raise ValueError("'monthly_income' is not positive")
    except ValueError as exc:
        monthly_income = None
        warnings.append(f"Income-based checks are limited: {exc}")

    transactions, seen = [], set()
    for txn in _parse_rows(raw, "transactions", _transaction, warnings):
        if txn.id in seen:
            warnings.append(f"Skipped transaction {txn.id}: repeated id")
        elif txn.date > as_of:
            warnings.append(f"Skipped transaction {txn.id}: dated after {as_of}")
        else:
            seen.add(txn.id)
            transactions.append(txn)

    client = ClientFinancials(
        client_id=client_id,
        name=raw.get("name") or client_id,
        as_of=as_of,
        cash=cash,
        liabilities=liabilities,
        monthly_income=monthly_income,
        holdings=tuple(_parse_rows(raw, "holdings", _holding, warnings)),
        transactions=tuple(sorted(transactions, key=lambda t: (t.date, t.id))),
    )
    return client, warnings


def read_client_records(path: Path) -> list[dict]:
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ToolError(f"Cannot read client data file: {exc}") from exc
    if not isinstance(records, list):
        raise ToolError("Client data file must contain a list of clients")
    return [record for record in records if isinstance(record, dict)]


class ClientDataTool(Tool):
    name = "load_client_financials"

    def __init__(self, path: Path):
        self._path = path

    def run(self, client_id: str) -> tuple[ClientFinancials, list[str]]:
        for record in read_client_records(self._path):
            if record.get("client_id") == client_id:
                return parse_client(record)
        raise ToolError(f"No client with id '{client_id}'")
