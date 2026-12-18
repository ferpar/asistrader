"""CSV import of Transactions into a Portfolio.

Every row is parsed first; then all parsed rows go to
`portfolio_service.create_transactions`, which validates them together with
the existing Transactions (the same rules as a manual Transaction) by
replaying them in date order, file order within a date. So a Sell may be
listed before its Buy as long as it is dated later. The import is
all-or-nothing: if any row fails to parse or validate, nothing is created
and every failing row is reported with a reason; the other rows are reported
as valid. A file that can't be read as a whole (no header, missing columns,
no rows) is rejected outright.

Format: a header row naming the columns `date, ticker, units, price, fees`
and optionally `fx_rate`, `kind`, `amount` and `note` (case-insensitive, any
order). Separator `,` or `;` (detected from the header), so a Spanish-locale
spreadsheet export works as-is: dates `YYYY-MM-DD` or `DD/MM/YYYY`, decimal
point or decimal comma, no thousands separators. `kind` is `buy` (the default
when the column or cell is empty), `sell`, `deposit` or `withdrawal`;
anything else fails its row. A Deposit or Withdrawal row gives its `amount`
(in the Portfolio's currency) and leaves ticker, units, price, fees and
fx_rate empty. A file with an `amount` column needs only `date` besides it,
so a file of Deposits and Withdrawals alone has no instrument columns.
"""

import csv
import io
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError
from sqlalchemy.orm import Session

from asistrader.models.db import PortfolioTransaction, TransactionKind
from asistrader.models.schemas import PortfolioTransactionCreateRequest
from asistrader.services import portfolio_service
from asistrader.services.portfolio_service import TransactionBatchError, TransactionFields

REQUIRED_COLUMNS = ("date", "ticker", "units", "price", "fees")
# With an `amount` column, rows may be Deposits and Withdrawals only.
REQUIRED_COLUMNS_WITH_AMOUNT = ("date",)
KINDS = ("buy", "sell", "deposit", "withdrawal")
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y")


@dataclass
class ImportRowResult:
    row: int
    status: str
    transaction: PortfolioTransaction | None = None
    error: str | None = None


class ImportFileError(Exception):
    """The file as a whole can't be imported; no row is attempted."""


class RowError(Exception):
    """A row that can't be imported; the message is the reason shown to the user."""


def _cell(record: dict[str | None, str | None], column: str) -> str:
    return (record.get(column) or "").strip()


def _parse_date(value: str) -> date:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    raise RowError(f"Invalid date '{value}' (expected YYYY-MM-DD or DD/MM/YYYY)")


def _parse_number(column: str, value: str) -> Decimal:
    if "," in value and "." not in value:
        value = value.replace(",", ".")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise RowError(f"Invalid number in {column}: '{value}'")
    if not number.is_finite():
        raise RowError(f"Invalid number in {column}: '{value}'")
    return number


def _optional_number(record: dict[str | None, str | None], column: str) -> Decimal | None:
    value = _cell(record, column)
    return _parse_number(column, value) if value else None


def _validation_message(error: dict) -> str:
    """A field error as "units: ..."; a whole-row one (fields that don't fit
    the kind) as its own message."""
    if error["loc"]:
        return f"{error['loc'][0]}: {error['msg']}"
    return str(error["msg"]).removeprefix("Value error, ")


def _parse_row(record: dict[str | None, str | None]) -> PortfolioTransactionCreateRequest:
    """Parse a row into the same request a manual Transaction is validated with."""
    kind = _cell(record, "kind").lower() or "buy"
    if kind not in KINDS:
        raise RowError(
            f"Unsupported kind '{kind}': expected buy, sell, deposit or withdrawal"
        )
    try:
        request = PortfolioTransactionCreateRequest(
            kind=kind,
            date=_parse_date(_cell(record, "date")),
            ticker=_cell(record, "ticker") or None,
            units=_optional_number(record, "units"),
            price=_optional_number(record, "price"),
            fees=_optional_number(record, "fees") or Decimal(0),
            fx_rate=_optional_number(record, "fx_rate"),
            amount=_optional_number(record, "amount"),
            note=_cell(record, "note") or None,
        )
    except ValidationError as e:
        raise RowError("; ".join(_validation_message(err) for err in e.errors()))
    return request


def _reader(text: str) -> csv.DictReader:
    text = text.removeprefix("﻿")
    header = text.split("\n", 1)[0]
    delimiter = ";" if header.count(";") > header.count(",") else ","
    return csv.DictReader(io.StringIO(text), delimiter=delimiter)


def import_csv(
    db: Session, user_id: int, portfolio_id: int, text: str
) -> list[ImportRowResult]:
    """Import every data row of `text` as a Transaction, or none of them.

    Returns one result per row, in file order: all "created", or, when any
    row fails, "error" (with its reason) or "valid" for each row and nothing
    created.

    Raises:
        PortfolioNotFoundError: the Portfolio isn't the user's.
        ImportFileError: the file as a whole can't be read (no header, missing
            required columns, no data rows); nothing is imported.
    """
    portfolio_service.get_portfolio(db, user_id, portfolio_id)
    reader = _reader(text)
    if not reader.fieldnames:
        raise ImportFileError("The file is empty")
    reader.fieldnames = [name.strip().lower() for name in reader.fieldnames]
    required = (
        REQUIRED_COLUMNS_WITH_AMOUNT if "amount" in reader.fieldnames else REQUIRED_COLUMNS
    )
    missing = [c for c in required if c not in reader.fieldnames]
    if missing:
        raise ImportFileError(f"Missing required columns: {', '.join(missing)}")
    records = [(reader.line_num, record) for record in reader]
    if not records:
        raise ImportFileError("The file has no data rows")

    errors: dict[int, str] = {}
    parsed: list[tuple[int, TransactionFields]] = []
    for line, record in records:
        try:
            request = _parse_row(record)
        except RowError as e:
            errors[line] = str(e)
            continue
        parsed.append(
            (
                line,
                TransactionFields(
                    kind=TransactionKind(request.kind),
                    on_date=request.date,
                    ticker=request.ticker,
                    units=request.units,
                    price=request.price,
                    fees=request.fees,
                    fx_rate=request.fx_rate,
                    amount=request.amount,
                    note=request.note,
                ),
            )
        )

    # With a row that didn't even parse, the rest is still validated (so every
    # failing row is reported) but not recorded.
    created: dict[int, PortfolioTransaction] = {}
    try:
        transactions = portfolio_service.create_transactions(
            db, user_id, portfolio_id, [fields for _, fields in parsed], record=not errors
        )
    except TransactionBatchError as e:
        errors.update({parsed[i][0]: reason for i, reason in e.errors.items()})
    else:
        if not errors:
            created = {line: tx for (line, _), tx in zip(parsed, transactions)}

    results = []
    for line, _ in records:
        if line in errors:
            results.append(ImportRowResult(line, "error", error=errors[line]))
        elif line in created:
            results.append(ImportRowResult(line, "created", created[line]))
        else:
            results.append(ImportRowResult(line, "valid"))
    return results
