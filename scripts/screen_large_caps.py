"""Generate the list of large caps that `asistrader.cli.import_tickers` imports (#131).

Screens every market Yahoo covers for common stock worth at least
`--threshold` USD (default 50 billion) and keeps one primary listing per
company:

1. Only *local lines* count: a listing on a main exchange that trades in that
   exchange's own currency. That leaves out OTC lines, Frankfurt/Stuttgart/
   Munich, the LSE's international order book and its USD/EUR lines, Vienna's
   and Buenos Aires' foreign lines, NEO, and the like.
2. Local lines are grouped by company (Yahoo's `longName`, normalised).
3. A company with local lines in more than one country (an ADR next to its home
   listing, a Canadian or Brazilian depositary receipt, a dual listing) keeps
   the ones in its headquarters' country, from Yahoo's company profile. If none
   is there (a Luxembourg company listed in New York), all of them stay.
4. Among what's left, the most traded listing (3-month average value) wins,
   which also picks one share class (GOOGL over GOOG, BRK-B over BRK-A).
5. The chosen listing's market cap must reach the threshold. Market caps are
   converted to USD with Yahoo's `<CCY>USD=X` closes, and one that disagrees
   with shares x price is reported and skipped.

`OVERRIDES` corrects what these rules get wrong, by the symbol they chose. The output is
meant to be reviewed before it's committed:

    python scripts/screen_large_caps.py > backend/src/asistrader/db/large_caps.json

This is a maintenance script: it reaches Yahoo directly and lives outside the
`asistrader` package on purpose (the architecture rule). It caches company
profiles in `--cache` so a rerun doesn't fetch them again.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import yfinance as yf
from yfinance import EquityQuery

REGIONS = [
    "us", "ca", "mx", "br", "ar", "cl", "pe", "co",
    "gb", "ie", "de", "fr", "nl", "be", "es", "pt", "it", "ch", "at",
    "se", "dk", "no", "fi", "pl", "cz", "hu", "gr", "tr",
    "jp", "cn", "hk", "tw", "kr", "in", "sg", "th", "my", "id", "ph", "vn",
    "au", "nz", "sa", "ae", "qa", "kw", "il", "eg", "za",
]

# Main exchanges: Yahoo's exchange code -> (the currency a local line trades
# in, the countries whose companies list there at home).
EXCHANGES: dict[str, tuple[str, set[str]]] = {
    **{code: ("USD", {"United States"}) for code in ("NMS", "NYQ", "NGM", "NCM", "ASE")},
    "TOR": ("CAD", {"Canada"}),
    "MEX": ("MXN", {"Mexico"}),
    "SAO": ("BRL", {"Brazil"}),
    "BUE": ("ARS", {"Argentina"}),
    "SGO": ("CLP", {"Chile"}),
    "LSE": ("GBP", {"United Kingdom", "Jersey", "Guernsey", "Isle of Man"}),
    "ISE": ("EUR", {"Ireland"}),
    "GER": ("EUR", {"Germany"}),
    "PAR": ("EUR", {"France"}),
    "AMS": ("EUR", {"Netherlands"}),
    "BRU": ("EUR", {"Belgium"}),
    "MCE": ("EUR", {"Spain"}),
    "LIS": ("EUR", {"Portugal"}),
    "MIL": ("EUR", {"Italy"}),
    "HEL": ("EUR", {"Finland"}),
    "VIE": ("EUR", {"Austria"}),
    "EBS": ("CHF", {"Switzerland"}),
    "STO": ("SEK", {"Sweden"}),
    "CPH": ("DKK", {"Denmark"}),
    "OSL": ("NOK", {"Norway"}),
    "WSE": ("PLN", {"Poland"}),
    "PRA": ("CZK", {"Czech Republic", "Czechia"}),
    "BUD": ("HUF", {"Hungary"}),
    "IST": ("TRY", {"Turkey", "Türkiye"}),
    "JPX": ("JPY", {"Japan"}),
    "SHH": ("CNY", {"China"}),
    "SHZ": ("CNY", {"China"}),
    "HKG": ("HKD", {"Hong Kong", "China", "Macau"}),
    "TAI": ("TWD", {"Taiwan"}),
    "TWO": ("TWD", {"Taiwan"}),
    "KSC": ("KRW", {"South Korea"}),
    "KOE": ("KRW", {"South Korea"}),
    "NSI": ("INR", {"India"}),
    "BSE": ("INR", {"India"}),
    "SES": ("SGD", {"Singapore"}),
    "SET": ("THB", {"Thailand"}),
    "KLS": ("MYR", {"Malaysia"}),
    "JKT": ("IDR", {"Indonesia"}),
    "PHS": ("PHP", {"Philippines"}),
    "ASX": ("AUD", {"Australia"}),
    "NZE": ("NZD", {"New Zealand"}),
    "SAU": ("SAR", {"Saudi Arabia"}),
    "DFM": ("AED", {"United Arab Emirates"}),
    "ADX": ("AED", {"United Arab Emirates"}),
    "DOH": ("QAR", {"Qatar"}),
    "KUW": ("KWD", {"Kuwait"}),
    "TLV": ("ILS", {"Israel"}),
    "JNB": ("ZAR", {"South Africa"}),
}

# Sub-unit currencies Yahoo quotes prices in: (parent, units per parent). The
# market cap of such a listing is in the parent currency.
SUB_UNITS = {"GBp": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100), "KWF": ("KWD", 1000)}

# Brazilian depositary receipts (BDRs) trade in BRL on B3 but are foreign
# companies' cross-listings: their symbols end in 32-35 or 39 (AAPL34.SA).
BDR = re.compile(r"(3[2-5]|39)\.SA$")

# Where the rules above pick wrongly, found by reviewing their output: the
# symbol they chose -> the one to keep instead, or None to leave the company
# out (not common stock, not listed, or a cross-line under another name).
OVERRIDES: dict[str, str | None] = {
    "GCP.DE": None,  # GE Aerospace's Xetra line, still named General Electric
    "SPCX.WA": None,  # a certificate, not a share
    "TIMB.BA": None,  # TIM S.A. (Brazil) on Buenos Aires
    "FORION20.MX": None,  # a Fibra-E trust, with a bad market cap
    "NSE.BO": None,  # the National Stock Exchange of India isn't listed
    "CPGN.MX": "CPG.L",  # Compass Group
    "TCS.BO": "TCS.NS",  # Tata Consultancy Services
    "ANZ.NZ": "ANZ.AX",  # ANZ Group
    "ROP.SW": "ROG.SW",  # Roche: the non-voting Genussschein is the traded line
    "ARGX": "ARGX.BR",  # argenx: Euronext Brussels is home, Nasdaq an ADR
}

_fx: dict[str, float | None] = {"USD": 1.0}


def parent(currency: str) -> str:
    return SUB_UNITS[currency][0] if currency in SUB_UNITS else currency


def usd_per_unit(currency: str | None) -> float | None:
    if currency is None:
        return None
    if currency in SUB_UNITS:
        name, units = SUB_UNITS[currency]
        rate = usd_per_unit(name)
        return rate / units if rate else None
    if currency not in _fx:
        try:
            closes = yf.Ticker(f"{currency}USD=X").history(period="5d")["Close"]
            _fx[currency] = float(closes.iloc[-1]) if len(closes) else None
        except Exception:
            _fx[currency] = None
    return _fx[currency]


def market_cap_usd(quote: dict) -> float | None:
    """The listing's market cap in USD, or None if Yahoo's figure is unusable."""
    currency, cap = quote.get("currency"), quote.get("marketCap")
    cap_rate, price_rate = usd_per_unit(parent(currency)) if currency else None, usd_per_unit(currency)
    if not (cap and cap_rate):
        return None
    shares, price = quote.get("sharesOutstanding"), quote.get("regularMarketPrice")
    if shares and price and price_rate:
        implied = shares * price * price_rate
        if not 1 / 3 <= cap * cap_rate / implied <= 3:
            print(f"market cap disagrees with shares x price, skipped: {quote['symbol']}", file=sys.stderr)
            return None
    return cap * cap_rate


def is_local_line(quote: dict) -> bool:
    exchange = EXCHANGES.get(quote.get("exchange", ""))
    return (
        exchange is not None
        and parent(quote.get("currency") or "") == exchange[0]
        and not BDR.search(quote["symbol"])
    )


def screen(region: str, floor: float) -> list[dict]:
    """Every local line in `region` worth at least `floor` USD."""
    found, offset = [], 0
    while True:
        page = with_retries(
            lambda: yf.screen(
                EquityQuery("eq", ["region", region]),
                size=250, offset=offset, sortField="intradaymarketcap", sortAsc=False,
            ),
            f"screen {region}@{offset}",
        )
        quotes = page.get("quotes", [])
        far_below = True
        for quote in quotes:
            if (quote.get("marketCap") or 0) * (usd_per_unit(parent(quote.get("currency") or "USD")) or 0) >= floor / 10:
                far_below = False
            if not is_local_line(quote):
                continue
            cap = market_cap_usd(quote)
            if cap and cap >= floor:
                rate = usd_per_unit(quote["currency"]) or 0
                value = (quote.get("averageDailyVolume3Month") or 0) * (quote.get("regularMarketPrice") or 0) * rate
                found.append({**quote, "_usd": cap, "_value": value})
        # Sorted by market cap in local terms, and a region mixes currencies,
        # so stop only once a whole page is far below.
        offset += 250
        if not quotes or far_below or offset >= (page.get("total") or 0):
            return found


def with_retries(call, what: str):
    for attempt in range(5):
        try:
            return call()
        except Exception as exc:  # throttled or flaky: back off and retry
            print(f"{what}: {exc}; retrying", file=sys.stderr)
            time.sleep(30 * (attempt + 1))
    raise SystemExit(f"Yahoo kept failing: {what}")


def company_key(name: str) -> str:
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower())
    name = re.sub(
        r"\b(inc|incorporated|corp|corporation|co|company|ltd|limited|plc|p l c|ag|se|sa|s a|nv|n v|"
        r"spa|s p a|asa|ab|publ|oyj|kgaa|the|holdings?|group|class [a-z])\b",
        " ",
        name,
    )
    return " ".join(name.split())


def headquarters(symbol: str, cache: dict[str, str | None]) -> str | None:
    if symbol not in cache:
        info = with_retries(lambda: yf.Ticker(symbol).info, f"profile {symbol}")
        cache[symbol] = info.get("country")
        time.sleep(0.5)
    return cache[symbol]


def primary_listing(listings: list[dict], cache: dict[str, str | None]) -> dict:
    countries = {frozenset(EXCHANGES[q["exchange"]][1]) for q in listings}
    if len(countries) > 1:
        busiest = max(listings, key=lambda q: q["_value"])
        hq = headquarters(busiest["symbol"], cache)
        at_home = [q for q in listings if hq in EXCHANGES[q["exchange"]][1]]
        listings = at_home or listings
    return max(listings, key=lambda q: q["_value"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--threshold", type=float, default=50e9, help="minimum market cap in USD")
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()) / "large_caps_profiles.json", help="company profile cache")
    args = parser.parse_args()
    cache: dict[str, str | None] = json.loads(args.cache.read_text()) if args.cache.exists() else {}

    # A cross-listing's market cap can be off, so screen below the threshold
    # and hold the chosen listing to it.
    by_company: dict[str, list[dict]] = {}
    for region in REGIONS:
        listings = screen(region, args.threshold / 2)
        print(f"{region}: {len(listings)} local lines", file=sys.stderr)
        for quote in listings:
            name = quote.get("longName") or quote.get("shortName")
            if name:
                by_company.setdefault(company_key(name), []).append(quote)

    tickers = []
    try:
        for listings in by_company.values():
            name = max(listings, key=lambda q: q["_value"]).get("longName") or listings[0].get("shortName")
            chosen = primary_listing(listings, cache)
            if chosen["_usd"] < args.threshold:
                continue
            symbol = OVERRIDES.get(chosen["symbol"], chosen["symbol"])
            if symbol is None:
                continue
            tickers.append({
                "symbol": symbol,
                "name": name,
                "exchange": chosen["exchange"],
                "market_cap_usd_bn": round(chosen["_usd"] / 1e9),
            })
    finally:
        args.cache.write_text(json.dumps(cache, indent=1, sort_keys=True))
    tickers.sort(key=lambda t: -t["market_cap_usd_bn"])

    print(f"{len(tickers)} companies", file=sys.stderr)
    json.dump(
        {
            "description": f"Common stock worth at least {args.threshold / 1e9:g} billion USD, one primary listing per company (scripts/screen_large_caps.py).",
            "generated": date.today().isoformat(),
            "tickers": tickers,
        },
        sys.stdout,
        indent=2,
        ensure_ascii=False,
    )
    print()


if __name__ == "__main__":
    main()
