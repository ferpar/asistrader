"""What a Simulation shows its Player (ADR 0011): a pure mapping.

Stored Radars (`radar_store`) are the engine's cards, in the Simulation's
currency and as traded on their day. This turns them into what a Player
sees, by mode, from what `simulation.service` reads for it (the
instruments' facts, a Blind Simulation's aliases and price scales, the
sessions elapsed). It reads and writes nothing itself.

  * **Named**: the Symbols, with names, Markets and Exchanges, and real
    dates.
  * **Blind**: every instrument under its alias ("Instrument 17"), the
    Benchmark as "Benchmark A"; no symbol, name, currency, Market or
    Exchange; no calendar date; prices rebased to 100 (every absolute field
    — closes, SMAs, slopes, average changes, pivot prices — times the
    instrument's scale; ratios, percentages, RSI, the Momentum Score and
    Clean Momentum are unchanged by rebasing). And every card's session-indexed data on one
    grid: the Benchmark's last `BLIND_SESSIONS` sessions. Its RSI series is
    read on those sessions (carrying its last value over a session it didn't
    trade) and its pivots are placed on them, so neither a series' length
    nor its gaps show a Market's holidays or a listing's age. The card's
    figures are still computed on its whole window.

Two counts of sessions, never calendar days (which would show weekdays and
holidays):

  * a Simulation's `sessions_elapsed`: the Benchmark's sessions since the
    start date, up to the Simulation Date (0 at the start);
  * a card's `session_offset`: sessions back from the card's last close
    (0), negative before it.

Nothing after the Simulation Date reaches these: the stored cards end on it,
and dates on a Named card are on or before it. Only a revealed Simulation's
Reveal (`reveal_view`, #155) discloses what a Blind one hid.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from asistrader.market_data.splits import Split
from asistrader.models.db import SelectionRule, Simulation, SimulationMode, SimulationOrder
from asistrader.models.schemas import (
    SimulationCardSchema,
    SimulationDivergenceSchema,
    SimulationDivergencesSchema,
    SimulationLastCloseSchema,
    SimulationCleanFitSchema,
    SimulationCleanMomentumSchema,
    SimulationMomentumSchema,
    SimulationPivotSchema,
    SelectionRuleSchema,
    SimulationBacktestSchema,
    SimulationPlayerSchema,
    TrainingRecordPlayerSchema,
    SimulationPriceChangesSchema,
    SimulationBaselineReturnSchema,
    SimulationRadarResponse,
    SimulationRegressionSchema,
    SimulationRegressionsSchema,
    SimulationRevealBaselineSchema,
    SimulationRevealInstrumentSchema,
    SimulationRevealOrderSchema,
    SimulationRevealResponse,
    SimulationRevealScoreSchema,
    SimulationRevealSummarySchema,
    SimulationRevealSessionSchema,
    SimulationRsiPivotsSchema,
    SimulationRsiSchema,
    SimulationSchema,
    SimulationSmaProportionSchema,
    SimulationSmaSchema,
)
from asistrader.simulation.calendar import horizon_date
from asistrader.simulation.players import PlayerId
from asistrader.simulation.split_basis import rebasis
from asistrader.simulation.engine.cards import RadarCard
from asistrader.simulation.engine.indicators import CleanFit, DivergenceLine, LinearRegression, RsiPivot
from asistrader.simulation.engine.baselines import Score
from asistrader.simulation.engine.radar import SimulationCard, SimulationRadar
from asistrader.simulation.engine.reveal import RevealScores
from asistrader.simulation.simulated_portfolio import transaction_fx, transaction_money

INSTRUMENT = "instrument"
BENCHMARK = "benchmark"
BENCHMARK_ALIAS = "Benchmark A"
REBASED_TO = 100.0
#: The sessions every Blind card's series spans: the Momentum Score's year.
BLIND_SESSIONS = 253

#: A card's key: (`INSTRUMENT` or `BENCHMARK`, upper-cased Symbol).
Key = tuple[str, str]


@dataclass(frozen=True)
class Facts:
    """What a Named Simulation shows of an instrument besides its Symbol."""

    name: str | None = None
    market: str | None = None
    exchange: str | None = None


@dataclass(frozen=True)
class Disguise:
    """How a Blind Simulation shows an instrument: its alias number (None
    for the Benchmark) and the factor its prices are multiplied by (100 /
    its base, in the shown day's Split basis; None without a base)."""

    alias: int | None
    scale: float | None


def scale_on(base: float | None, base_day: date, day: date, splits: Iterable[Split]) -> float | None:
    """The factor a Blind Simulation multiplies an instrument's prices as
    traded on `day` by: 100 / its `base` (a close as traded on `base_day`)
    brought to `day`'s Split basis. None without a base."""
    if not base:
        return None
    return REBASED_TO * float(rebasis(splits, base_day, day)) / base


def is_blind(simulation: Simulation) -> bool:
    return simulation.mode is SimulationMode.BLIND


#: Why a Blind Simulation's Portfolio can't be replayed, as it says it.
BLIND_REPLAY_FAILURE = "The Simulated Portfolio can't be valued right now"


def replay_failure(simulation: Simulation, error: Exception) -> str:
    """Why the Simulated Portfolio can't be replayed or valued (a missing FX
    rate, say). The error names Symbols and dates, so a Blind Simulation
    says it generically."""
    return BLIND_REPLAY_FAILURE if is_blind(simulation) else str(error)


def instrument_alias(number: int) -> str:
    return f"Instrument {number}"


def blind_id(key: Key, disguise: Disguise) -> str:
    """A card's id in a Blind Simulation: its instrument's alias, or the
    Benchmark's."""
    return instrument_alias(disguise.alias) if key[0] == INSTRUMENT else BENCHMARK_ALIAS


def player_view(player: PlayerId, name: str | None) -> SimulationPlayerSchema:
    """A Player as a Simulation names it: its kind, ids and name (none for the user)."""
    return SimulationPlayerSchema(
        kind=player.kind,
        api_key_id=player.api_key_id,
        selection_rule_id=player.selection_rule_id,
        name=name,
    )


def record_player_view(
    player: PlayerId, name: str | None, *, revoked: bool = False, deleted: bool = False
) -> TrainingRecordPlayerSchema:
    """A Player as the Training Record names it, a revoked key or a deleted rule marked."""
    return TrainingRecordPlayerSchema(**player_view(player, name).model_dump(), revoked=revoked, deleted=deleted)


def selection_rule_view(rule: SelectionRule, problem: str | None) -> SelectionRuleSchema:
    """A Selection Rule (#159), with what stops it running a Backtest now."""
    return SelectionRuleSchema(
        id=rule.id,
        name=rule.name,
        preset_id=rule.preset_id,
        preset_name=rule.preset.name if rule.preset is not None else None,
        top_n=rule.top_n,
        rebalance_sessions=rule.rebalance_sessions,
        problem=problem,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
    )


def simulation_view(
    simulation: Simulation,
    radar_ready: bool,
    sessions_elapsed: int,
    scores: RevealScores | None = None,
) -> SimulationSchema:
    """A Simulation as its Player sees it; with its Reveal's `scores` once
    revealed (pass none before: nothing about its result shows)."""
    blind = is_blind(simulation)
    key = simulation.api_key_rel
    rule = simulation.selection_rule_rel
    backtest = simulation.backtest
    return SimulationSchema(
        id=simulation.id,
        mode=simulation.mode,
        status=simulation.status,
        player=player_view(PlayerId.of(simulation), key.name if key is not None else rule.name if rule else None),
        backtest=None
        if backtest is None
        else SimulationBacktestSchema(
            preset_name=backtest.preset_name,
            top_n=backtest.top_n,
            rebalance_sessions=backtest.rebalance_sessions,
        ),
        horizon_months=simulation.horizon_months,
        benchmark=BENCHMARK_ALIAS if blind else simulation.benchmark,
        currency=simulation.currency,
        capital=float(simulation.capital),
        fee=float(simulation.fee),
        sessions_elapsed=sessions_elapsed,
        start_date=None if blind else simulation.start_date,
        simulation_date=None if blind else simulation.simulation_date,
        horizon_date=None if blind else horizon_date(simulation.start_date, simulation.horizon_months),
        radar="ready" if radar_ready else "pending",
        reveal=None if scores is None else reveal_summary(scores),
    )


# --- Cards -------------------------------------------------------------------


@dataclass(frozen=True)
class _Grid:
    """The sessions a Blind card's series is served on: the last
    `BLIND_SESSIONS` of `sessions` (the Benchmark's window)."""

    sessions: tuple[date, ...]

    @property
    def served(self) -> tuple[date, ...]:
        return self.sessions[-BLIND_SESSIONS:]

    def index(self, day: date) -> int:
        """`day`'s position in the served series: its last session on or
        before it, negative before the series starts."""
        return bisect_right(self.sessions, day) - 1 - (len(self.sessions) - len(self.served))

    def series(self, values: Sequence[float | None], dates: Sequence[date]) -> list[float | None]:
        """`values` (on `dates`) read on each served session, carrying the
        last one; None before the first."""
        return carried(values, dates, self.served)


def carried(values: Sequence[float | None], dates: Sequence[date], sessions: Iterable[date]) -> list[float | None]:
    """`values` (on `dates`) read on each of `sessions`, carrying the last
    one over a session it lacks; None before the first."""
    out: list[float | None] = []
    for session in sessions:
        i = bisect_right(dates, session) - 1
        out.append(values[i] if i >= 0 else None)
    return out


@dataclass(frozen=True)
class _Look:
    """How one card is shown."""

    id: str
    scale: float | None
    grid: _Grid | None  # Blind: dates hidden, series on the grid
    symbol: str | None = None
    facts: Facts = Facts()

    def price(self, value: float | None) -> float | None:
        if value is None or self.scale is None:
            return None
        return value * self.scale


def _regression(lr: LinearRegression, look: _Look) -> SimulationRegressionSchema:
    return SimulationRegressionSchema(
        slope=look.price(lr.slope), slope_pct=lr.slope_pct, annualized_tir=lr.annualized_tir, r2=lr.r2
    )


def present_card(entry: SimulationCard, look: _Look) -> SimulationCardSchema:
    """`entry`'s card as `look` shows it."""
    card: RadarCard = entry.card
    grid = look.grid
    if grid is None:
        series = list(card.rsi.series)
    else:
        series = grid.series(card.rsi.series, entry.dates)
    last = len(series) - 1

    def pivot(p: RsiPivot) -> SimulationPivotSchema:
        index = grid.index(p.date) if grid is not None and p.date is not None else p.index
        return SimulationPivotSchema(
            index=index,
            rsi=p.rsi,
            price=look.price(p.price),
            date=None if grid is not None else p.date,
            session_offset=index - last,
        )

    def divergence(line: DivergenceLine | None) -> SimulationDivergenceSchema | None:
        if line is None:
            return None
        return SimulationDivergenceSchema(
            pivots=[pivot(p) for p in line.pivots],
            rsi_slope=line.rsi_slope,
            price_slope_pct=line.price_slope_pct,
            touch_count=line.touch_count,
            strength=line.strength,
        )

    def fit(f: CleanFit) -> SimulationCleanFitSchema:
        return SimulationCleanFitSchema(trend=f.trend, r2=f.r2)

    sma, changes, lr, rsi = card.sma, card.price_changes, card.linear_regression, card.rsi
    m, clean = card.momentum, card.clean_momentum
    return SimulationCardSchema(
        id=look.id,
        symbol=look.symbol,
        name=look.facts.name,
        market=look.facts.market,
        exchange=look.facts.exchange,
        last_close=None
        if card.last_close is None
        else SimulationLastCloseSchema(
            close=look.price(card.last_close.close),
            date=None if grid is not None else card.last_close.date,
            session_offset=0,
        ),
        sma=SimulationSmaSchema(
            sma5=look.price(sma.sma5),
            sma20=look.price(sma.sma20),
            sma50=look.price(sma.sma50),
            sma200=look.price(sma.sma200),
            structure=sma.structure,
            bullish_score=sma.bullish_score,
        ),
        sma_proportions=[
            SimulationSmaProportionSchema(key=p.key, value=look.price(p.value), position=p.position)
            for p in card.sma_proportions
        ],
        price_changes=SimulationPriceChangesSchema(
            avg_change_50d=look.price(changes.avg_change_50d),
            avg_change_pct_50d=changes.avg_change_pct_50d,
            avg_change_5d=look.price(changes.avg_change_5d),
            avg_change_pct_5d=changes.avg_change_pct_5d,
        ),
        linear_regression=SimulationRegressionsSchema(
            lr20=_regression(lr.lr20, look), lr50=_regression(lr.lr50, look), lr200=_regression(lr.lr200, look)
        ),
        rsi=SimulationRsiSchema(
            series=series,
            latest=rsi.latest,
            pivots=SimulationRsiPivotsSchema(
                highs=[pivot(p) for p in rsi.pivots.highs], lows=[pivot(p) for p in rsi.pivots.lows]
            ),
            divergence=SimulationDivergencesSchema(
                bearish=divergence(rsi.divergence.bearish), bullish=divergence(rsi.divergence.bullish)
            ),
        ),
        momentum=None
        if m is None
        else SimulationMomentumSchema(r1m=m.r1m, r3m=m.r3m, r6m=m.r6m, r1y=m.r1y, score=m.score),
        clean_momentum=None
        if clean is None
        else SimulationCleanMomentumSchema(
            fit1m=fit(clean.fit1m),
            fit3m=fit(clean.fit3m),
            fit6m=fit(clean.fit6m),
            fit1y=fit(clean.fit1y),
            score=clean.score,
        ),
        error=card.error,
    )


def shown_cards(simulation: Simulation, radar: SimulationRadar) -> dict[Key, SimulationCard]:
    """The cards a Simulation shows of `radar`: its instruments' and its
    Benchmark's (when the Radar has it)."""
    shown: dict[Key, SimulationCard] = {(INSTRUMENT, s): e for s, e in radar.instruments.items()}
    if simulation.benchmark in radar.benchmarks:
        shown[(BENCHMARK, simulation.benchmark)] = radar.benchmarks[simulation.benchmark]
    return shown


def blind_sessions(simulation: Simulation, radar: SimulationRadar) -> tuple[date, ...]:
    """The sessions a Blind Simulation serves `radar`'s series on: its
    Benchmark's in the card window (of which a card's RSI series takes the
    last `BLIND_SESSIONS`)."""
    return _blind_grid(simulation, radar).sessions


def _blind_grid(simulation: Simulation, radar: SimulationRadar) -> _Grid:
    entry = radar.benchmarks.get(simulation.benchmark)
    if entry is not None and entry.dates:
        return _Grid(entry.dates)
    # No Benchmark card: every instrument's sessions.
    return _Grid(tuple(sorted({d for e in radar.instruments.values() for d in e.dates})))


def radar_view(
    simulation: Simulation,
    radar: SimulationRadar | None,
    sessions_elapsed: int,
    *,
    facts: Mapping[Key, Facts] | None = None,
    disguises: Mapping[Key, Disguise] | None = None,
) -> SimulationRadarResponse:
    """The Simulation Date's Radar as the Simulation's Player sees it, or
    `pending` without one. A Named Simulation's takes its instruments'
    `facts`; a Blind one's needs every shown card's `disguises`."""
    blind = is_blind(simulation)
    instruments: list[SimulationCardSchema] = []
    benchmark: SimulationCardSchema | None = None
    if radar is not None:
        shown = shown_cards(simulation, radar)
        if blind:
            grid = _blind_grid(simulation, radar)
            disguised = disguises or {}

            def look(key: Key) -> _Look:
                d = disguised[key]
                return _Look(blind_id(key, d), d.scale, grid)

            order = sorted(radar.instruments, key=lambda s: disguised[(INSTRUMENT, s)].alias)
        else:
            known = facts or {}

            def look(key: Key) -> _Look:
                return _Look(key[1], 1.0, None, symbol=key[1], facts=known.get(key, Facts()))

            order = sorted(radar.instruments)
        instruments = [present_card(shown[(INSTRUMENT, s)], look((INSTRUMENT, s))) for s in order]
        key = (BENCHMARK, simulation.benchmark)
        if key in shown:
            benchmark = present_card(shown[key], look(key))
    return SimulationRadarResponse(
        simulation_id=simulation.id,
        status="pending" if radar is None else "ready",
        sessions_elapsed=sessions_elapsed,
        date=None if blind else simulation.simulation_date,
        instruments=instruments,
        benchmark=benchmark,
    )


# --- The Reveal (#155) -------------------------------------------------------

#: How a Reveal is scored, as it says.
REVEAL_STATEMENTS = (
    "Scored on total return: adjusted closes, dividends reinvested, in the Simulation's currency, "
    "from each fill's price (the open of the session it filled at). Cash earns nothing.",
    "Benchmark: price return (a Benchmark is a price index, without dividends); "
    "the Player and the other baselines: total return.",
    "The universe is today's survivors: instruments that have stopped trading since aren't in it, "
    "for the Player or for the baselines.",
    "Every baseline is bought at each instrument's next session's open after the start date, with the "
    "same fee and capital, in fractional units, and held to the Horizon. A Named Simulation buys whole "
    "units, and what they leave stays Cash.",
)
#: Why a Blind Simulation's Reveal failed, as it says it (the stored reason
#: may name instruments or dates).
BLIND_REVEAL_FAILURE = "The Reveal couldn't be computed"


def baseline_returns(scores: RevealScores) -> list[SimulationBaselineReturnSchema]:
    """Each baseline's return and the Player's excess over it."""
    return [
        SimulationBaselineReturnSchema(
            kind=b.kind,
            measure=b.measure,
            applicable=b.score is not None,
            total_return=None if b.score is None else b.score.total_return,
            excess_return=b.excess_return,
        )
        for b in scores.baselines
    ]


def reveal_summary(scores: RevealScores) -> SimulationRevealSummarySchema:
    """A Reveal's scores without their series (#157): the Player's total
    return and its excess over each baseline. Discloses no date or name."""
    return SimulationRevealSummarySchema(total_return=scores.player.total_return, baselines=baseline_returns(scores))


@dataclass(frozen=True)
class RevealDisclosure:
    """What a revealed Simulation discloses besides its scores, as
    `simulation.reveal` reads it: a Blind Simulation's alias number per
    Symbol, the names of those and of the traded instruments, the
    Benchmark's name, and the orders (with their Transactions)."""

    aliases: Mapping[str, int]
    names: Mapping[str, str | None]
    benchmark_name: str | None
    orders: Sequence[SimulationOrder]


def reveal_view(
    simulation: Simulation,
    scores: RevealScores | None,
    failure: str | None = None,
    disclosure: RevealDisclosure | None = None,
) -> SimulationRevealResponse:
    """A Simulation's Reveal as its Player reads it: `pending` without
    `scores` (nothing disclosed), `failed` with a `failure`, else the scores
    and the `disclosure`."""
    blind = is_blind(simulation)
    settings = dict(
        simulation_id=simulation.id,
        mode=simulation.mode,
        scored_on="total_return",
        statements=list(REVEAL_STATEMENTS),
        currency=simulation.currency,
        capital=float(simulation.capital),
        fee=float(simulation.fee),
    )
    if scores is None or disclosure is None:
        return SimulationRevealResponse(
            **settings,
            status="failed" if failure is not None else "pending",
            failure=(BLIND_REVEAL_FAILURE if blind else failure) if failure is not None else None,
            method_version=None,
            instruments_bought=None,
            start_date=None,
            end_date=None,
            benchmark=None,
            sessions=[],
            player=None,
            baselines=[],
            instruments=[],
            orders=[],
        )

    def session_of(day: date) -> int:
        return bisect_right(scores.dates, day) - 1

    def instrument(symbol: str) -> SimulationRevealInstrumentSchema:
        symbol = symbol.upper()
        alias = disclosure.aliases.get(symbol)
        return SimulationRevealInstrumentSchema(
            alias=instrument_alias(alias) if alias is not None else None,
            symbol=symbol,
            name=disclosure.names.get(symbol),
        )

    def order_view(order: SimulationOrder) -> SimulationRevealOrderSchema:
        fill = order.transaction
        fx = transaction_fx(fill) if fill is not None else None
        return SimulationRevealOrderSchema(
            id=order.id,
            side=order.side.value,
            status=order.status.value,
            instrument=instrument(order.symbol),
            placed_session=session_of(order.placed_on),
            placed_date=order.placed_on,
            filled_date=fill.date if fill is not None else None,
            amount=None if order.amount is None else float(order.amount),
            units=None if fill is None else float(fill.units),
            price=None if fill is None else float(Decimal(fill.price) * fx),
            fees=None if fill is None else float(Decimal(fill.fees or 0) * fx),
            total=None if fill is None else float(transaction_money(fill)),
            rationale=order.rationale,
            note=order.note,
        )

    def score_view(score: Score | None) -> SimulationRevealScoreSchema | None:
        if score is None:
            return None
        return SimulationRevealScoreSchema(total_return=score.total_return, index=list(score.index))

    traded = {o.symbol.upper() for o in disclosure.orders}
    shown = sorted({*disclosure.aliases, *traded}, key=lambda s: (disclosure.aliases.get(s, 0), s))
    return SimulationRevealResponse(
        **settings,
        status="ready",
        failure=None,
        method_version=scores.method_version,
        instruments_bought=scores.instruments_bought,
        start_date=scores.dates[0],
        end_date=scores.dates[-1],
        benchmark=SimulationRevealInstrumentSchema(
            alias=BENCHMARK_ALIAS if blind else None, symbol=simulation.benchmark, name=disclosure.benchmark_name
        ),
        sessions=[SimulationRevealSessionSchema(session=i, date=d) for i, d in enumerate(scores.dates)],
        player=score_view(scores.player),
        baselines=[
            SimulationRevealBaselineSchema(
                kind=b.kind,
                measure=b.measure,
                applicable=b.score is not None,
                members=list(b.members),
                filled=list(b.filled),
                score=score_view(b.score),
                excess_return=b.excess_return,
            )
            for b in scores.baselines
        ],
        instruments=[instrument(s) for s in shown],
        orders=[order_view(o) for o in disclosure.orders],
    )
