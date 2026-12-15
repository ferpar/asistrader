"""FX: daily FX Rates against USD, for currency conversion.

Stored data: an adapter serves the rates it holds and never fetches during a
read. Callers ask for every currency and day they need as one `FxRateTable`
and do their lookups and conversions on it.

The port (value types and interface) lives in `port`; it is re-exported
here, so callers import from `asistrader.market_data.fx`.

Adapters:
  * `yahoo.YahooFx` — AsisTrader's own `fx_rates` table, filled by the
    request-driven Yahoo sync in `services.fx_service`.
  * `service.ServiceFx` — the market-data service's rates (Tickbase's
    `GET /v1/fx/rates`, ADR 0004).
  * `fake.FakeFx`   — in-memory, for tests.

Every adapter must pass `tests/test_market_data/test_fx_contract.py`.
"""

from asistrader.market_data.fx.port import (
    MAX_FALLBACK_DAYS,
    SUBUNIT_CURRENCIES,
    Fx,
    FxRate,
    FxRateTable,
    FxRateUnavailable,
    FxUnavailableError,
    normalize_currency,
    pairs_for,
)

__all__ = [
    "MAX_FALLBACK_DAYS",
    "SUBUNIT_CURRENCIES",
    "Fx",
    "FxRate",
    "FxRateTable",
    "FxRateUnavailable",
    "FxUnavailableError",
    "normalize_currency",
    "pairs_for",
]
