"""What the MCP tools read beyond the REST endpoints (#156): the Radar
through a Preset (`simulation.radar_rows`) and a card's closes
(`simulation.closes`).

A Blind Radar is filtered and sorted as its Player knows it: by alias,
without names, on rebased slopes. So neither the order nor the search
follows the real Symbols.
"""

import random
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from asistrader import market_data
from asistrader.auth.dependencies import Player
from asistrader.models.db import Simulation, SimulationInstrument, SimulationMode, User
from asistrader.simulation import closes, radar_rows, radar_store, service

from .conftest import DAYS, INSTRUMENTS, price

DAY = date(2019, 6, 3)


class Reversing(random.Random):
    """Assigns aliases in the reverse of the order they come in."""

    def shuffle(self, x) -> None:  # type: ignore[override]
        x.reverse()


def simulation_on(db: Session, user: User, mode: SimulationMode) -> Simulation:
    simulation = service.start_simulation(
        db,
        Player(user=user),
        service.SimulationSettings(mode=SimulationMode.NAMED, horizon_months=3, currency="USD", start_date=DAY),
    )
    simulation.mode = mode
    db.commit()
    radar_store.compute_and_store(db, DAY, "USD")
    return simulation


def symbols_of(db: Session, simulation: Simulation) -> dict[str, str]:
    rows = db.scalars(select(SimulationInstrument).where(SimulationInstrument.simulation_id == simulation.id))
    return {f"Instrument {r.alias}": r.symbol for r in rows if r.alias is not None}


def test_a_blind_radar_sorts_by_alias_not_by_symbol(db_session: Session, sample_user: User) -> None:
    simulation = simulation_on(db_session, sample_user, SimulationMode.BLIND)

    shown = radar_rows.preset_radar(db_session, simulation, {}, rng=Reversing())

    ids = [card.id for card in shown.rows]
    assert ids == ["Instrument 1", "Instrument 2", "Instrument 3"]
    symbols = [symbols_of(db_session, simulation)[i] for i in ids]
    assert symbols != sorted(symbols)
    assert all(card.symbol is None and card.name is None for card in shown.rows)


def test_a_blind_search_matches_aliases_only(db_session: Session, sample_user: User) -> None:
    simulation = simulation_on(db_session, sample_user, SimulationMode.BLIND)

    for real in ("ACME", "acme", "Acme Corp", "Bolt", "CRUX"):
        assert radar_rows.preset_radar(db_session, simulation, {"ticker": {"search": real}}).rows == []
    found = radar_rows.preset_radar(db_session, simulation, {"ticker": {"search": "instrument 2"}})
    assert [card.id for card in found.rows] == ["Instrument 2"]


def test_a_blind_slope_sort_reads_rebased_slopes(db_session: Session, sample_user: User) -> None:
    simulation = simulation_on(db_session, sample_user, SimulationMode.BLIND)

    shown = radar_rows.preset_radar(db_session, simulation, {"sort": {"key": "lrSlope50", "dir": "desc"}})

    slopes = [card.linear_regression.lr50.slope for card in shown.rows]
    assert slopes == sorted(slopes, reverse=True)
    # By raw slope the order would differ: ACME's (20 a share) rises less
    # per day than CRUX's (5 a share) does in percent, but more in price.
    by_symbol = symbols_of(db_session, simulation)
    assert [by_symbol[card.id] for card in shown.rows] == ["CRUX", "ACME", "BOLT"]


def test_a_preset_reports_its_trade_settings_and_inline_filters_override_it(
    db_session: Session, sample_user: User
) -> None:
    simulation = simulation_on(db_session, sample_user, SimulationMode.BLIND)
    stored = {"ticker": {"search": "nothing"}, "trade": {"status": "open"}, "sort": {"key": "rsi"}}

    config = radar_rows.preset_config(stored, radar_rows.InlineFilters(search="instrument 3", sort_dir="asc"))
    found = radar_rows.preset_radar(db_session, simulation, config)

    assert config["ticker"] == {"search": "instrument 3"} and config["sort"] == {"key": "rsi", "dir": "asc"}
    assert stored["ticker"] == {"search": "nothing"}
    assert [card.id for card in found.rows] == ["Instrument 3"]
    assert found.total == 3
    assert found.ignored_trade_settings == {"trade.status": "open"}
    assert found.benchmark is not None and found.benchmark.id == "Benchmark A"


def test_only_blind_simulations_are_read_here(db_session: Session, sample_user: User) -> None:
    simulation = simulation_on(db_session, sample_user, SimulationMode.NAMED)

    with pytest.raises(ValueError):
        radar_rows.preset_radar(db_session, simulation, {})
    with pytest.raises(ValueError):
        closes.card_closes(db_session, simulation, "ACME", 10)


def test_a_pending_radar_has_no_rows(db_session: Session, sample_user: User) -> None:
    simulation = simulation_on(db_session, sample_user, SimulationMode.BLIND)
    simulation.simulation_date = date(2019, 6, 4)
    db_session.commit()

    assert radar_rows.preset_radar(db_session, simulation, {}).status == "pending"
    assert closes.card_closes(db_session, simulation, "Instrument 1", 10) is None


def test_the_stored_radar_keeps_each_cards_closes(db_session: Session, sample_user: User) -> None:
    simulation_on(db_session, sample_user, SimulationMode.BLIND)

    entry = radar_store.stored(db_session, DAY, "USD").instruments["ACME"]

    i = DAYS.index(DAY)
    assert entry.dates[-1] == DAY and len(entry.closes) == len(entry.dates)
    assert entry.closes[-20:] == pytest.approx([price(*INSTRUMENTS["ACME"][:2], j) for j in range(i - 19, i + 1)])


def test_blind_closes_are_rebased_like_the_card_from_the_stored_radar(
    db_session: Session, sample_user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    simulation = simulation_on(db_session, sample_user, SimulationMode.BLIND)
    radar = service.radar_response(db_session, simulation)

    def unreachable(*args, **kwargs):
        raise AssertionError("closes are read from the stored Radar, never from market data")

    for port in ("bars", "fx", "splits"):
        monkeypatch.setattr(market_data, port, unreachable)

    for card in [*radar.instruments, radar.benchmark]:
        found = closes.card_closes(db_session, simulation, card.id.upper(), closes.MAX_SESSIONS)
        assert found.id == card.id and len(found.closes) == closes.MAX_SESSIONS
        assert found.closes[-1] == pytest.approx(card.last_close.close)

    with pytest.raises(closes.UnknownCardError):
        closes.card_closes(db_session, simulation, "ACME", 10)
    with pytest.raises(ValueError):
        closes.card_closes(db_session, simulation, "Instrument 1", closes.MAX_SESSIONS + 1)
