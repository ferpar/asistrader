"""An Instrument's TradingView Code (`EXCHANGE:SYMBOL`, e.g. `BME:SAN`),
derived from its Yahoo Symbol and the exchange code Yahoo reports, for the
Yahoo Instruments adapter.

A port of Tickbase's derivation (tickbase `tradingview.py`); the service
adapter gets the code already worked out. TradingView is never asked: the
code comes from these tables, and whatever they don't cover stays None.

- a Yahoo suffix maps to a TradingView prefix (`SAN.MC` → `BME:SAN`);
- a US listing has no suffix, so its prefix comes from the exchange code
  (`AAPL` on `NMS` → `NASDAQ:AAPL`);
- Yahoo writes share classes with a hyphen; TradingView uses a dot or an
  underscore depending on the venue (`BRK-B` → `NYSE:BRK.B`, `VOLV-B.ST` →
  `OMXSTO:VOLV_B`). A share class on a venue not listed here stays None;
- indices come from a hand-kept table.

Read backwards (`yahoo_symbols`), the same tables give the Yahoo Symbols a
TradingView Code may name, which the Basket import checks against their facts.
"""

from __future__ import annotations

# Yahoo suffix (after the last dot) → TradingView prefix.
SUFFIX_PREFIXES = {
    "MC": "BME",
    "DE": "XETR",
    "F": "FWB",
    "AS": "EURONEXT",
    "PA": "EURONEXT",
    "BR": "EURONEXT",
    "LS": "EURONEXT",
    "IR": "EURONEXT",  # Euronext Dublin
    "MI": "MIL",
    "L": "LSE",
    "SW": "SIX",
    "VI": "VIE",
    "OL": "OSL",
    "ST": "OMXSTO",
}

# Yahoo exchange code of a US listing (no suffix) → TradingView prefix.
US_EXCHANGE_PREFIXES = {
    "NMS": "NASDAQ",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "NYQ": "NYSE",
    "PCX": "AMEX",
    "ASE": "AMEX",
    "BTS": "CBOE",
}

# TradingView prefix → what replaces Yahoo's share-class hyphen there.
SHARE_CLASS_SEPARATORS = {
    "NASDAQ": ".",
    "NYSE": ".",
    "AMEX": ".",
    "CBOE": ".",
    "LSE": ".",
    "OMXSTO": "_",
}

# Index Symbol → TradingView Code, kept by hand.
INDEX_CODES = {
    "^IBEX": "BME:IBC",
    "^GSPC": "SP:SPX",
    "^STOXX50E": "STOXX:SX5E",
    "^GDAXI": "XETR:DAX",
    "^FCHI": "EURONEXT:PX1",
    "^AEX": "EURONEXT:AEX",
    "^FTSE": "FTSE:UKX",
    "^NDX": "NASDAQ:NDX",
    "^IXIC": "NASDAQ:IXIC",
    "^DJI": "DJ:DJI",
    "^N225": "TVC:NI225",
}


def tradingview_code(symbol: str, exchange: str | None) -> str | None:
    """The TradingView Code derived for `symbol` (upper-cased), or None when
    the tables don't cover it."""
    if symbol.startswith("^"):
        return INDEX_CODES.get(symbol)
    if "=" in symbol:  # currency pairs (`EURUSD=X`), futures (`ES=F`)
        return None
    base, dot, suffix = symbol.rpartition(".")
    if dot:
        prefix = SUFFIX_PREFIXES.get(suffix)
    else:
        base, prefix = symbol, US_EXCHANGE_PREFIXES.get(exchange or "")
    if prefix is None or not base:
        return None
    if "-" in base:
        separator = SHARE_CLASS_SEPARATORS.get(prefix)
        if separator is None:
            return None
        base = base.replace("-", separator)
    return f"{prefix}:{base}"


def same_code(a: str | None, b: str | None) -> bool:
    """Whether two TradingView Codes name the same listing: compared
    case-insensitively, ignoring a trailing dot on the symbol (TradingView
    writes some LSE symbols with one, `LSE:BA.`, which the derivation above
    doesn't produce)."""
    if not a or not b:
        return False
    return a.strip().upper().rstrip(".") == b.strip().upper().rstrip(".")


def yahoo_symbols(code: str) -> list[str]:
    """The Yahoo Symbols whose derived TradingView Code would be `code`: the
    tables above read backwards.

    Candidates only: a TradingView prefix several Yahoo suffixes share gives
    one per suffix (`EURONEXT:MT` → `MT.AS`, `MT.PA`, ...) and a US prefix
    gives the bare symbol, so the caller checks each against its facts.
    Empty when the tables don't cover the prefix, or `code` isn't
    `EXCHANGE:SYMBOL`.
    """
    prefix, colon, base = code.strip().upper().partition(":")
    base = base.rstrip(".")
    if not colon or not prefix or not base:
        return []
    indices = [symbol for symbol, index_code in INDEX_CODES.items() if same_code(index_code, code)]
    separator = SHARE_CLASS_SEPARATORS.get(prefix)
    if separator is not None and separator in base:
        base = base.replace(separator, "-")
    listings = [f"{base}.{suffix}" for suffix, p in SUFFIX_PREFIXES.items() if p == prefix]
    if prefix in US_EXCHANGE_PREFIXES.values():
        listings.insert(0, base)
    return indices + listings
