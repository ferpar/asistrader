"""Service Splits adapter: split events from the market-data service
(Tickbase's `GET /v1/splits`, ADR 0004).

Tickbase stores the Splits that come with each tracked Symbol's bars, so they
cover its stored range, and answers a ratio as a number (new units per old
unit), kept here as the `Decimal` of its shortest form (0.1 stays 0.1).

Statuses and tracking are as in the Bars service adapter: a Symbol Tickbase
reports `untracked` is tracked (from `EARLIEST_TRACKED`, its range unknown
here) and read again, once. When Tickbase can't be asked, or answers what
can't be read, `get_splits` raises `SplitsUnavailableError`: a Portfolio
replayed without a split it had would value the wrong units. No fallback to
Yahoo (ADR 0005).
"""

import logging
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from asistrader.market_data.coverage.service import EARLIEST_TRACKED, read_tracking_untracked
from asistrader.market_data.service_client import ServiceClient, ServiceUnavailableError
from asistrader.market_data.splits.port import Split, Splits, SplitsUnavailableError

logger = logging.getLogger(__name__)

# Tickbase's limit per request.
MAX_SYMBOLS_PER_REQUEST = 500


class ServiceSplits(Splits):
    """Splits from Tickbase."""

    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    def get_splits(self, symbols: Sequence[str]) -> dict[str, tuple[Split, ...]]:
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        try:
            answered = read_tracking_untracked(
                self._client,
                requested,
                self._fetch,
                EARLIEST_TRACKED,
                MAX_SYMBOLS_PER_REQUEST,
                lambda splits: True,  # no Splits is a normal answer
                "Splits",
            )
        except ServiceUnavailableError as e:
            raise SplitsUnavailableError(str(e)) from e
        return {s: answered[s][1] for s in requested}

    def _fetch(self, symbols: list[str]) -> dict[str, tuple[str, tuple[Split, ...]]]:
        try:
            body = self._client.get_splits(symbols)
        except ServiceUnavailableError as e:
            logger.warning("Splits of %d Symbol(s) unavailable: %s", len(symbols), e)
            raise SplitsUnavailableError(str(e)) from e
        return {symbol: _splits(body, symbol) for symbol in symbols}


def _splits(body: Mapping[str, Any], symbol: str) -> tuple[str, tuple[Split, ...]]:
    """(status, Splits in date order) of `symbol` in a `splits` answer. An
    answer without it, or one that can't be read, is the service failing."""
    try:
        entry = body["splits"][symbol]
        status = entry["status"]
        if not isinstance(status, str):
            raise ValueError("no status")
        splits = sorted(
            (Split(date.fromisoformat(s["date"]), _ratio(s["ratio"])) for s in entry["splits"]),
            key=lambda split: split.date,
        )
    except (KeyError, TypeError, ValueError, InvalidOperation) as e:
        reason = f"market-data service sent Splits that can't be read for {symbol}"
        logger.warning("%s: %r", reason, e)
        raise SplitsUnavailableError(reason) from e
    return status, tuple(splits)


def _ratio(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"not a ratio: {value!r}")
    ratio = Decimal(str(value))
    if not ratio.is_finite() or ratio <= 0:
        raise ValueError(f"not a ratio: {value!r}")
    return ratio
