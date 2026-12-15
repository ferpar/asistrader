"""In-memory Coverage adapter, for tests (and offline runs)."""

from collections.abc import Iterable, Sequence
from datetime import date

from asistrader.market_data.bars.fake import FakeBars
from asistrader.market_data.bars.port import Bar
from asistrader.market_data.coverage.port import Coverage, CoverageReport, TrackStatus
from asistrader.market_data.fx.fake import FakeFx
from asistrader.market_data.fx.port import ANCHOR, normalize_currency
from asistrader.market_data.instruments.fake import FakeInstruments
from asistrader.market_data.instruments.port import STOCK, InstrumentFacts


class FakeCoverage(Coverage):
    """Tracking over an in-memory market.

    The market starts empty. `list_instrument` makes it know an Instrument
    (its facts and every bar it has), `list_rate` gives a currency a rate.
    Tracking copies what the market has from `since` onwards into `bars`,
    `instruments` and `fx`: the fakes it was given, so a test can read what
    was tracked through the other ports, or its own. `fail` makes one Symbol
    or currency unreachable, `throttle` makes the source rate-limit its next
    tracking(s); `calls` records every `track` call.
    """

    def __init__(
        self,
        bars: FakeBars | None = None,
        instruments: FakeInstruments | None = None,
        fx: FakeFx | None = None,
    ) -> None:
        self.bars = bars if bars is not None else FakeBars()
        self.instruments = instruments if instruments is not None else FakeInstruments()
        self.fx = fx if fx is not None else FakeFx()
        self.calls: list[tuple[tuple[str, ...], tuple[str, ...], date]] = []
        self._facts: dict[str, InstrumentFacts] = {}
        self._market_bars: dict[str, dict[date, Bar]] = {}
        self._market_rates: dict[str, dict[date, float]] = {}
        self._failures: dict[str, str] = {}
        self._throttles: dict[str, int] = {}
        # Rates copied into `fx` so far (FakeFx can't be read without
        # recording a call).
        self._copied_rates: dict[str, set[date]] = {}

    # ── The market (test controls) ──

    def list_instrument(
        self,
        symbol: str,
        bars: Iterable[Bar] = (),
        currency: str | None = "USD",
        instrument_type: str | None = STOCK,
        name: str | None = None,
    ) -> None:
        """Make the market know `symbol`, with these facts and bars."""
        sym = symbol.upper()
        self._facts[sym] = InstrumentFacts(
            symbol=sym, name=name, currency=currency, instrument_type=instrument_type, price_hint=2
        )
        listed = self._market_bars.setdefault(sym, {})
        for bar in bars:
            listed[bar.date] = bar

    def list_rate(self, currency: str, day: date, rate_to_usd: float) -> None:
        """Give the market `currency`'s rate on `day`."""
        self._market_rates.setdefault(currency, {})[day] = rate_to_usd

    def fail(self, key: str, reason: str = "source unavailable") -> None:
        """Make tracking of a Symbol (any case) or a currency fail."""
        self._failures[key] = reason
        self._failures[key.upper()] = reason

    def throttle(self, key: str, times: int = 1) -> None:
        """Make the next `times` trackings of a Symbol (any case) or a
        currency report it throttled, as a rate-limiting source would."""
        self._throttles[key.upper()] = times

    def _throttled(self, key: str) -> TrackStatus | None:
        left = self._throttles.get(key.upper(), 0)
        if left <= 0:
            return None
        self._throttles[key.upper()] = left - 1
        return TrackStatus(error="Too Many Requests: rate limited", throttled=True)

    # ── The port ──

    def track(
        self, symbols: Sequence[str], currencies: Sequence[str], since: date
    ) -> CoverageReport:
        self.calls.append((tuple(symbols), tuple(currencies), since))
        requested = list(dict.fromkeys(s.upper() for s in symbols))
        tracked = {s: self._track_symbol(s, since) for s in requested}
        own = sorted(
            {
                facts.currency
                for s in requested
                if (facts := self._facts.get(s)) is not None and facts.currency
            }
        )
        involved = list(dict.fromkeys([*currencies, *own]))
        return CoverageReport(
            symbols=tracked,
            currencies={c: self._track_currency(c, since) for c in involved},
        )

    def _track_symbol(self, symbol: str, since: date) -> TrackStatus:
        if (throttled := self._throttled(symbol)) is not None:
            return throttled
        if symbol in self._failures:
            return TrackStatus(error=self._failures[symbol])
        facts = self._facts.get(symbol)
        if facts is None:
            return TrackStatus()
        self.instruments.add(
            symbol,
            name=facts.name,
            currency=facts.currency,
            instrument_type=facts.instrument_type,
            listing_country=facts.listing_country,
            price_hint=facts.price_hint,
        )
        held = {b.date for b in self.bars.get_bars([symbol])[symbol]}
        new = [b for day, b in sorted(self._market_bars[symbol].items()) if day >= since and day not in held]
        self.bars.add_bars(symbol, new)
        return TrackStatus(stored=len(new))

    def _track_currency(self, currency: str, since: date) -> TrackStatus:
        if (throttled := self._throttled(currency)) is not None:
            return throttled
        if currency in self._failures:
            return TrackStatus(error=self._failures[currency])
        canonical, _ = normalize_currency(currency)
        if canonical == ANCHOR:
            return TrackStatus()
        held = self._copied_rates.setdefault(canonical, set())
        new = [
            (day, rate)
            for day, rate in sorted(self._market_rates.get(canonical, {}).items())
            if day >= since and day not in held
        ]
        for day, rate in new:
            self.fx.set_rate(canonical, day, rate)
            held.add(day)
        return TrackStatus(stored=len(new))
