"""Service FX adapter: rate tables from the market-data service (Tickbase's
`GET /v1/fx/rates`, ADR 0004).

Tickbase serves stored rates only and reports, per currency, whether it
tracks it (`ok`, `pending` while its first load runs, `untracked`). It is
asked with `include_prior`, so each series also carries its latest rate
before the range, which the port's table needs to answer the range's first
days. A sub-unit currency (GBp) and USD are never asked for: the table
derives them, as with every adapter.

A currency Tickbase doesn't track is tracked from the range's start (a week
earlier, for the lookups' fallback window) and read again, once: its rates
load in Tickbase's background, so until they do it has no rates here and
lookups raise `FxRateUnavailable`, as for any currency without rates. When
Tickbase can't be asked, `rate_table` raises `FxUnavailableError`; there is
no fallback to Yahoo (ADR 0005).
"""

import logging
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, timedelta
from typing import Any

from asistrader.market_data.fx.port import (
    MAX_FALLBACK_DAYS,
    Fx,
    FxRate,
    FxRateTable,
    FxUnavailableError,
    pairs_for,
)
from asistrader.market_data.service_client import ServiceClient, ServiceUnavailableError

logger = logging.getLogger(__name__)

# Tickbase's limit per request, for both `fx/rates` and `track`.
MAX_CURRENCIES_PER_REQUEST = 100

UNTRACKED = "untracked"
PENDING = "pending"

# A range open towards the past (`date.min`) is tracked from here, not from
# year 1: Yahoo's FX pairs start in the early 2000s.
EARLIEST_TRACKED = date(2000, 1, 1)


class ServiceFx(Fx):
    """FX rates from Tickbase."""

    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    def rate_table(self, currencies: Sequence[str], start: date, end: date) -> FxRateTable:
        wanted = pairs_for(currencies)
        if not wanted:
            return FxRateTable(start=start, end=end)

        stored, statuses = self._read(wanted, start, end)
        untracked = [c for c in wanted if statuses[c] == UNTRACKED]
        if untracked:
            self._track(untracked, start)
            retried, retried_statuses = self._read(untracked, start, end)
            stored.update(retried)
            statuses.update(retried_statuses)

        missing = sorted(c for c in wanted if statuses[c] in (UNTRACKED, PENDING) and not stored.get(c))
        if missing:
            logger.warning(
                "No FX rates yet for %s on the market-data service (%s); conversions "
                "in them are unavailable until its load finishes",
                ", ".join(missing),
                ", ".join(f"{c}: {statuses[c]}" for c in missing),
            )
        return FxRateTable.select(start, end, stored)

    def _read(
        self, currencies: list[str], start: date, end: date
    ) -> tuple[dict[str, list[FxRate]], dict[str, str]]:
        """Each currency's rates (with the latest one before `start`) and status."""
        stored: dict[str, list[FxRate]] = {}
        statuses: dict[str, str] = {}
        for chunk in _chunks(currencies):
            try:
                body = self._client.get_fx_rates(chunk, start, end)
            except ServiceUnavailableError as e:
                logger.warning("FX rates for %s unavailable: %s", ", ".join(chunk), e)
                raise FxUnavailableError(str(e)) from e
            for currency in chunk:
                statuses[currency], stored[currency] = _series(body, currency)
        return stored, statuses

    def _track(self, currencies: list[str], start: date) -> None:
        since = max(start, EARLIEST_TRACKED) - timedelta(days=MAX_FALLBACK_DAYS)
        for chunk in _chunks(currencies):
            try:
                self._client.track(since, currencies=chunk)
            except ServiceUnavailableError as e:
                logger.warning("Tracking FX for %s failed: %s", ", ".join(chunk), e)
                raise FxUnavailableError(str(e)) from e
        logger.info("Tracked FX for %s from %s", ", ".join(currencies), since.isoformat())


def _series(body: Mapping[str, Any], currency: str) -> tuple[str, list[FxRate]]:
    """(status, rates) of `currency` in an `fx/rates` answer. An answer
    without it, or one that can't be read, is the service failing: Tickbase
    answers for every currency asked for."""
    try:
        series = body["rates"][currency]
        status = series["status"]
        dates, rates = series["date"], series["rate"]
        if not isinstance(status, str) or len(dates) != len(rates):
            raise ValueError("misaligned series")
        return status, [
            FxRate(currency, date.fromisoformat(day), float(rate)) for day, rate in zip(dates, rates)
        ]
    except (KeyError, TypeError, ValueError) as e:
        reason = f"market-data service sent an FX answer that can't be read for {currency}"
        logger.warning("%s: %r", reason, e)
        raise FxUnavailableError(reason) from e


def _chunks(items: list[str]) -> Iterator[list[str]]:
    for i in range(0, len(items), MAX_CURRENCIES_PER_REQUEST):
        yield items[i : i + MAX_CURRENCIES_PER_REQUEST]
