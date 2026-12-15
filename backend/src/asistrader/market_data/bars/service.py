"""Service Bars adapter: stored daily bars from the market-data service
(Tickbase's `POST /v1/bars/query` and `GET /v1/bars/bounds`, ADR 0004).

Tickbase's `close` is Yahoo's Close with `auto_adjust=False` (the raw close:
split-adjusted, not dividend-adjusted) and `adj_close` its Adj Close (split-
and dividend-adjusted), exactly the two closes the Yahoo adapter stores
(ADR 0002); they map onto the port's `close` and `adj_close` as they are. An
index Instrument's Adj Close is its Close at Yahoo, so its adjusted close is
its close here too. `get_bars_before` asks for one day with
`include_prior`, which leads each series with its latest bar before that
day, however far back.

Tickbase reports each Symbol's status: `ok`, `stale` (no new bars lately),
`pending` (tracked, its first load not finished: bars may be partial) or
`untracked`. Reads never fetch (ADR 0004): an untracked Symbol has no bars.
So a read that finds Symbols untracked tracks them (from the read's start, or
`EARLIEST_TRACKED` for an open one) and reads those again, once, as the FX
service adapter does; a Symbol Tickbase doesn't know stays empty. A Symbol
still `pending` or `untracked` without bars is logged.

When Tickbase can't be asked, or answers what can't be read, every read
raises `BarsUnavailableError`; there is no fallback to Yahoo (ADR 0005).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from asistrader.market_data.bars.port import Bar, Bars, BarsUnavailableError, CloseSeries, DateBounds
from asistrader.market_data.coverage.service import EARLIEST_TRACKED, read_tracking_untracked
from asistrader.market_data.service_client import ServiceClient, ServiceUnavailableError

logger = logging.getLogger(__name__)

# Tickbase takes 500 Symbols per request; bars are asked for in smaller
# batches, so a long range doesn't make one huge answer (Tickbase and this
# process hold each answer whole).
MAX_SYMBOLS_PER_QUERY = 100
MAX_SYMBOLS_PER_BOUNDS = 500

# A read open towards the past asks from the earliest date there is.
OPEN_START = date.min
# The bar before a day is tracked this far before it (over long holidays).
BEFORE_TRACKED_DAYS = 31

BAR_FIELDS = ("open", "high", "low", "close", "adj_close", "volume")
CLOSE_FIELDS = ("close", "adj_close")


@dataclass
class _Series:
    status: str
    dates: list[date] = field(default_factory=list)
    columns: dict[str, list[Any]] = field(default_factory=dict)


class ServiceBars(Bars):
    """Bars from Tickbase."""

    def __init__(self, client: ServiceClient) -> None:
        self._client = client

    # ── The port ──

    def get_closes(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, CloseSeries]:
        out: dict[str, CloseSeries] = {}
        for symbol, series in self._query(symbols, start, end, CLOSE_FIELDS).items():
            kept = [i for i, close in enumerate(series.columns["close"]) if close is not None]
            out[symbol] = CloseSeries(
                dates=tuple(series.dates[i] for i in kept),
                close=tuple(float(series.columns["close"][i]) for i in kept),
                adj_close=tuple(_float(series.columns["adj_close"][i]) for i in kept),
            )
        return out

    def get_bars(
        self,
        symbols: Sequence[str],
        start: date | None = None,
        end: date | None = None,
    ) -> dict[str, list[Bar]]:
        return {
            symbol: _bars(series)
            for symbol, series in self._query(symbols, start, end, BAR_FIELDS).items()
        }

    def get_bars_before(self, symbols: Sequence[str], day: date) -> dict[str, Bar | None]:
        answered = self._query(
            symbols,
            day,
            day,
            BAR_FIELDS,
            include_prior=True,
            track_since=day - timedelta(days=BEFORE_TRACKED_DAYS),
        )
        out: dict[str, Bar | None] = {}
        for symbol, series in answered.items():
            before = [bar for bar in _bars(series) if bar.date < day]
            out[symbol] = before[-1] if before else None
        return out

    def get_bounds(self, symbols: Sequence[str]) -> dict[str, DateBounds]:
        requested = _requested(symbols)
        answered = self._read_with_tracking(
            requested, self._fetch_bounds, EARLIEST_TRACKED, MAX_SYMBOLS_PER_BOUNDS
        )
        return {s: answered[s][1] for s in requested}

    # ── Reading ──

    def _query(
        self,
        symbols: Sequence[str],
        start: date | None,
        end: date | None,
        fields: Sequence[str],
        include_prior: bool = False,
        track_since: date | None = None,
    ) -> dict[str, _Series]:
        requested = _requested(symbols)
        since = start if start is not None else OPEN_START
        if track_since is None:
            track_since = start if start is not None else EARLIEST_TRACKED

        def fetch(chunk: list[str]) -> dict[str, tuple[str, _Series]]:
            return self._fetch_bars(chunk, since, end, fields, include_prior)

        answered = self._read_with_tracking(requested, fetch, track_since, MAX_SYMBOLS_PER_QUERY)
        return {s: answered[s][1] for s in requested}

    def _read_with_tracking(
        self,
        requested: list[str],
        fetch: Callable[[list[str]], Mapping[str, tuple[str, Any]]],
        track_since: date,
        chunk_size: int,
    ) -> dict[str, tuple[str, Any]]:
        try:
            return read_tracking_untracked(
                self._client, requested, fetch, track_since, chunk_size, _has_data, "bars"
            )
        except ServiceUnavailableError as e:
            raise BarsUnavailableError(str(e)) from e

    def _fetch_bars(
        self,
        symbols: list[str],
        since: date,
        until: date | None,
        fields: Sequence[str],
        include_prior: bool,
    ) -> dict[str, tuple[str, _Series]]:
        try:
            body = self._client.query_bars(symbols, since, until, fields, include_prior=include_prior)
        except ServiceUnavailableError as e:
            logger.warning("Bars of %d Symbol(s) unavailable: %s", len(symbols), e)
            raise BarsUnavailableError(str(e)) from e
        out: dict[str, tuple[str, _Series]] = {}
        for symbol in symbols:
            series = _series(body, symbol, fields)
            out[symbol] = (series.status, series)
        return out

    def _fetch_bounds(self, symbols: list[str]) -> dict[str, tuple[str, DateBounds]]:
        try:
            body = self._client.get_bar_bounds(symbols)
        except ServiceUnavailableError as e:
            logger.warning("Bar bounds of %d Symbol(s) unavailable: %s", len(symbols), e)
            raise BarsUnavailableError(str(e)) from e
        out: dict[str, tuple[str, DateBounds]] = {}
        for symbol in symbols:
            try:
                entry = body["bounds"][symbol]
                status = entry["status"]
                if not isinstance(status, str):
                    raise ValueError("no status")
                out[symbol] = (status, DateBounds(_date(entry["first"]), _date(entry["last"])))
            except (KeyError, TypeError, ValueError) as e:
                raise _unreadable("bar bounds", symbol, e) from e
        return out


def _series(body: Mapping[str, Any], symbol: str, fields: Sequence[str]) -> _Series:
    """`symbol`'s series in a `bars/query` answer. An answer without it, or
    one that can't be read, is the service failing: Tickbase answers for
    every Symbol asked for."""
    try:
        entry = body["bars"][symbol]
        status = entry["status"]
        dates = [date.fromisoformat(d) for d in entry["date"]]
        columns = {f: list(entry[f]) for f in fields}
        if not isinstance(status, str) or any(len(c) != len(dates) for c in columns.values()):
            raise ValueError("misaligned series")
        for f, values in columns.items():
            columns[f] = [_float(v) for v in values]
    except (KeyError, TypeError, ValueError) as e:
        raise _unreadable("bars", symbol, e) from e
    return _Series(status, dates, columns)


def _bars(series: _Series) -> list[Bar]:
    c = series.columns
    return [
        Bar(day, c["open"][i], c["high"][i], c["low"][i], c["close"][i], c["adj_close"][i], c["volume"][i])
        for i, day in enumerate(series.dates)
    ]


def _has_data(answer: Any) -> bool:
    if isinstance(answer, _Series):
        return bool(answer.dates)
    return answer != DateBounds()


def _unreadable(what: str, symbol: str, e: Exception) -> BarsUnavailableError:
    reason = f"market-data service sent {what} that can't be read for {symbol}"
    logger.warning("%s: %r", reason, e)
    return BarsUnavailableError(reason)


def _float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"not a number: {value!r}")
    return float(value)


def _date(value: Any) -> date | None:
    return None if value is None else date.fromisoformat(value)


def _requested(symbols: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(s.upper() for s in symbols))


def _chunks(items: list[str], size: int) -> Iterator[list[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]
