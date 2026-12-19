"""Bulk import of instruments into a Personal Basket.

The text (a file's contents, or pasted) lists entries separated by commas,
semicolons, whitespace or newlines. Each entry is a Yahoo symbol (`NVDA`,
`SAN.MC`) or a TradingView Code (`NASDAQ:NVDA`, `BME:SAN`), told apart by the
colon. Surrounding quotes are dropped, and so are the `###Section` headers of
a TradingView watchlist export, so one imports as is.

`preview` resolves every entry and writes nothing. The imports resolve again
and then write all or nothing, like the Transactions import: an entry that is
unknown or ambiguous refuses the whole import; an entry already in the Basket,
or listed earlier in the text, is skipped. An instrument AsisTrader doesn't
know yet is stored from its facts and its history loaded, as when a member is
added by hand.

Resolution, through the Instruments port (GLOSSARY.md: TradingView Code):
  * a Yahoo symbol is a ticker AsisTrader knows, or one the market has facts
    for;
  * a TradingView Code is the ticker whose copy of its facts carries it;
    failing that, the listings it may name (the Yahoo Symbols the derivation
    tables give read backwards, `tradingview.yahoo_symbols`; then the
    instrument search's results for its symbol part), kept only when their
    facts carry that same code. One listing resolves it; several make it
    ambiguous; none, unknown.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from enum import StrEnum

from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.market_data.instruments import InstrumentFacts
from asistrader.market_data.instruments.tradingview import same_code, yahoo_symbols
from asistrader.models.db import Basket, BasketKind, BasketMember, Ticker
from asistrader.services.basket_service import (
    MEMBER_HISTORY_DAYS,
    ensure_name_free,
    own_personal_basket,
)
from asistrader.services.ticker_service import load_new_ticker_history, ticker_from_facts

# Entries one import may hold: each unknown one costs market lookups.
MAX_ENTRIES = 200

_LIST_SEPARATORS = re.compile(r"[,;\r\n]+")
# A TradingView watchlist export's section header (`###Tech`), which may hold spaces.
_SECTION_HEADER = "###"
_QUOTES = "\"'"


class EntryStatus(StrEnum):
    """`ok`: will be added. `duplicate`: already in the Basket or listed
    earlier, skipped. `unknown`/`ambiguous`: resolves to no listing / to
    several, and refuses the import."""

    OK = "ok"
    DUPLICATE = "duplicate"
    UNKNOWN = "unknown"
    AMBIGUOUS = "ambiguous"


BLOCKING = frozenset({EntryStatus.UNKNOWN, EntryStatus.AMBIGUOUS})


class ImportTextError(Exception):
    """The text as a whole can't be imported (no entries, too many); nothing
    is resolved."""


@dataclass(frozen=True)
class ImportEntry:
    """One entry of the text, as resolved.

    `symbol`, `name` and `market` (the listing's ISO-2 country) describe the
    listing it resolved to, when it resolved. `new` marks an instrument
    AsisTrader doesn't store yet, created with its history on import; its
    `facts` are what it's created from. `candidates` are the listings an
    ambiguous entry may name; `reason` says why an entry isn't `ok`.
    """

    input: str
    status: EntryStatus
    symbol: str | None = None
    name: str | None = None
    market: str | None = None
    new: bool = False
    candidates: tuple[str, ...] = ()
    reason: str | None = None
    facts: InstrumentFacts | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class ImportPlan:
    """Every entry of the text, in order, as resolved against one Basket's
    members (none for a new Basket)."""

    entries: list[ImportEntry]

    @property
    def to_add(self) -> list[ImportEntry]:
        return [e for e in self.entries if e.status == EntryStatus.OK]

    @property
    def skipped(self) -> int:
        return sum(e.status == EntryStatus.DUPLICATE for e in self.entries)

    @property
    def blocked(self) -> int:
        return sum(e.status in BLOCKING for e in self.entries)


@dataclass(frozen=True)
class ImportResult:
    """What an import did: the plan it followed, and the Basket it wrote to,
    or None when an unresolved entry refused it (nothing written)."""

    plan: ImportPlan
    basket: Basket | None


def parse_entries(text: str) -> list[str]:
    """The entries of the text, in order, as written (blank ones dropped)."""
    entries: list[str] = []
    for chunk in _LIST_SEPARATORS.split(text.removeprefix("﻿")):
        if chunk.strip().startswith(_SECTION_HEADER):
            continue
        entries += [token.strip(_QUOTES) for token in chunk.split()]
    return [entry for entry in entries if entry]


def _is_tradingview_code(entry: str) -> bool:
    return ":" in entry


class _Resolver:
    """Resolves entries to listings for one import, asking the market at most
    once per Symbol."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._instruments = market_data.instruments(db)
        self._facts: dict[str, InstrumentFacts | None] = {}
        self._coded: list[Ticker] | None = None

    def resolve(self, entry: str) -> ImportEntry:
        if _is_tradingview_code(entry):
            return self._resolve_code(entry)
        return self._resolve_symbol(entry)

    def _get_facts(self, symbol: str) -> InstrumentFacts | None:
        symbol = symbol.upper()
        if symbol not in self._facts:
            self._facts[symbol] = self._instruments.get_facts(symbol)
        return self._facts[symbol]

    def _listing(self, entry: str, facts: InstrumentFacts) -> ImportEntry:
        """An entry resolved to the listing these facts describe: the stored
        ticker when there is one, else a new one made from them."""
        ticker = self._db.get(Ticker, facts.symbol)
        if ticker is not None:
            return ImportEntry(
                entry, EntryStatus.OK, ticker.symbol, ticker.name or facts.name, ticker.listing_country
            )
        return ImportEntry(
            entry, EntryStatus.OK, facts.symbol, facts.name, facts.listing_country, new=True, facts=facts
        )

    def _resolve_symbol(self, entry: str) -> ImportEntry:
        symbol = entry.upper()
        ticker = self._db.get(Ticker, symbol)
        if ticker is not None:
            return ImportEntry(entry, EntryStatus.OK, ticker.symbol, ticker.name, ticker.listing_country)
        facts = self._get_facts(symbol)
        if facts is None:
            return ImportEntry(entry, EntryStatus.UNKNOWN, reason=f"No instrument has the symbol {symbol}")
        return self._listing(entry, facts)

    def _resolve_code(self, entry: str) -> ImportEntry:
        code = entry.upper()
        exchange, _, symbol = code.partition(":")
        if not exchange or not symbol.rstrip(".") or ":" in symbol:
            return ImportEntry(
                entry, EntryStatus.UNKNOWN, reason=f"{entry} isn't a TradingView Code (EXCHANGE:SYMBOL)"
            )
        stored = [t for t in self._coded_tickers() if same_code(t.tradingview_code, code)]
        if len(stored) == 1:
            [ticker] = stored
            return ImportEntry(entry, EntryStatus.OK, ticker.symbol, ticker.name, ticker.listing_country)
        if stored:
            return self._ambiguous(entry, code, [t.symbol for t in stored])

        listings = self._listings_with_code(code, yahoo_symbols(code))
        if not listings:
            search = self._instruments.search(symbol.rstrip("."))
            listings = self._listings_with_code(code, (m.symbol for m in search))
        if len(listings) == 1:
            return self._listing(entry, listings[0])
        if listings:
            return self._ambiguous(entry, code, [f.symbol for f in listings])
        return ImportEntry(
            entry, EntryStatus.UNKNOWN, reason=f"No listing found with the TradingView Code {code}"
        )

    def _coded_tickers(self) -> list[Ticker]:
        """The stored tickers whose copy of their facts has a TradingView Code."""
        if self._coded is None:
            self._coded = self._db.query(Ticker).filter(Ticker.tradingview_code.isnot(None)).all()
        return self._coded

    def _listings_with_code(self, code: str, symbols: Iterable[str]) -> list[InstrumentFacts]:
        """The facts of those of `symbols` the market says carry `code`."""
        found: dict[str, InstrumentFacts] = {}
        for symbol in symbols:
            facts = self._get_facts(symbol)
            if facts is not None and same_code(facts.tradingview_code, code):
                found.setdefault(facts.symbol, facts)
        return list(found.values())

    @staticmethod
    def _ambiguous(entry: str, code: str, symbols: list[str]) -> ImportEntry:
        symbols = sorted(symbols)
        return ImportEntry(
            entry,
            EntryStatus.AMBIGUOUS,
            candidates=tuple(symbols),
            reason=f"Several listings have the TradingView Code {code}: {', '.join(symbols)}",
        )


def plan_import(db: Session, text: str, members: Iterable[str] = ()) -> ImportPlan:
    """Resolve every entry of the text against a Basket's `members`, writing
    nothing (the market's facts aren't copied either).

    Raises `ImportTextError` when the text holds no entry or more than
    `MAX_ENTRIES`, and `InstrumentsUnavailableError` when the market can't be
    asked.
    """
    entries = parse_entries(text)
    if not entries:
        raise ImportTextError("No symbols or TradingView Codes found")
    if len(entries) > MAX_ENTRIES:
        raise ImportTextError(f"Too many entries ({len(entries)}): at most {MAX_ENTRIES} per import")

    resolver = _Resolver(db)
    resolved: dict[str, ImportEntry] = {}
    members = set(members)
    first_input: dict[str, str] = {}
    plan: list[ImportEntry] = []
    for entry in entries:
        key = entry.upper()
        if key not in resolved:
            resolved[key] = resolver.resolve(entry)
        result = replace(resolved[key], input=entry)
        if result.status == EntryStatus.OK and result.symbol in members:
            result = _duplicate(result, "Already in the Basket")
        elif result.status == EntryStatus.OK and result.symbol in first_input:
            result = _duplicate(result, f"Listed earlier as {first_input[result.symbol]}")
        elif result.status == EntryStatus.OK:
            first_input[result.symbol] = entry
        plan.append(result)
    return ImportPlan(plan)


def _duplicate(entry: ImportEntry, reason: str) -> ImportEntry:
    return ImportEntry(
        entry.input, EntryStatus.DUPLICATE, entry.symbol, entry.name, entry.market, reason=reason
    )


def preview(db: Session, user_id: int, text: str, basket_id: int | None = None) -> ImportPlan:
    """What importing the text would do: into the user's Personal Basket
    `basket_id`, or into a new Basket when None. Writes nothing.

    Raises `BasketNotFoundError` / `BasketReadOnlyError` for a Basket the user
    can't change.
    """
    members: set[str] = set()
    if basket_id is not None:
        members = {m.ticker for m in own_personal_basket(db, user_id, basket_id).members}
    return plan_import(db, text, members)


def import_into(db: Session, user_id: int, basket_id: int, text: str) -> ImportResult:
    """Import the text into the user's Personal Basket, all or nothing."""
    basket = own_personal_basket(db, user_id, basket_id)
    plan = plan_import(db, text, {m.ticker for m in basket.members})
    if plan.blocked:
        return ImportResult(plan, None)
    return ImportResult(plan, _write(db, basket, plan))


def import_as_new_basket(
    db: Session, user_id: int, name: str, description: str | None, text: str
) -> ImportResult:
    """Create a Personal Basket holding the text's instruments, all or
    nothing: when any entry doesn't resolve, no Basket is created.

    Raises `BasketNameExistsError` before resolving anything when the user
    already has a Basket with that name.
    """
    ensure_name_free(db, user_id, name)
    plan = plan_import(db, text)
    if plan.blocked:
        return ImportResult(plan, None)
    basket = Basket(
        kind=BasketKind.PERSONAL.value, owner_user_id=user_id, name=name, description=description
    )
    db.add(basket)
    return ImportResult(plan, _write(db, basket, plan))


def _write(db: Session, basket: Basket, plan: ImportPlan) -> Basket:
    """Store the plan's new tickers and add its members to the Basket in one
    commit, then load the new tickers' history (as `add_member` does)."""
    new = [entry.facts for entry in plan.to_add if entry.new and entry.facts is not None]
    for facts in new:
        if db.get(Ticker, facts.symbol) is None:
            db.add(ticker_from_facts(facts))
    basket.members.extend(BasketMember(ticker=entry.symbol) for entry in plan.to_add)
    db.commit()
    db.refresh(basket)
    since = date.today() - timedelta(days=MEMBER_HISTORY_DAYS)
    load_new_ticker_history(db, [facts.symbol for facts in new], since)
    return basket
