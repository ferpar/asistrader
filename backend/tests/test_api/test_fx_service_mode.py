"""With FX set to `service`, fund balances, IRR and Portfolio values convert
currencies with the market-data service's rates (a stubbed Tickbase here),
by the same lookup rules as Yahoo mode, and an outage fails those features
with a 503 that says so (ADR 0004, 0005)."""

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from asistrader.market_data import wiring
from asistrader.market_data.fx import FxUnavailableError
from asistrader.market_data.fx.service import ServiceFx
from asistrader.market_data.fx.yahoo import YahooFx
from asistrader.models.db import (
    FundEvent,
    FundEventType,
    FxRate,
    Portfolio,
    PortfolioTransaction,
    Ticker,
    Trade,
    TradeStatus,
    User,
)
from asistrader.services import fund_service, irr_service
from asistrader.services.portfolio_computation_service import replay
from tests.test_market_data.tickbase_stub import TickbaseStub

FRI = date(2026, 4, 3)
SAT = date(2026, 4, 4)  # the data's first day: looked up with Friday's rate
WED = date(2026, 4, 15)
MON = date(2026, 5, 4)

RATES = [
    ("EUR", date(2026, 3, 20), 1.05),
    ("EUR", FRI, 1.10),
    ("EUR", WED, 1.20),
    ("EUR", MON, 1.25),
    ("GBP", FRI, 1.30),
    ("GBP", date(2026, 4, 14), 1.32),
    ("GBP", MON, 1.35),
]


@pytest.fixture
def tickbase() -> TickbaseStub:
    stub = TickbaseStub()
    for currency, day, rate in RATES:
        stub.given_rate(currency, day, rate)
    return stub


@pytest.fixture
def same_rates_stored(db_session: Session) -> None:
    """Yahoo mode's copy of the same rates: rows of `fx_rates`."""
    for currency, day, rate in RATES:
        db_session.add(FxRate(currency=currency, date=day, rate_to_usd=rate))
    db_session.commit()


@pytest.fixture
def fx_mode(tickbase: TickbaseStub) -> Iterator[Callable[[str], None]]:
    """Switch the FX adapter between `yahoo` and `service` mid-test."""
    adapters = {"yahoo": lambda db: YahooFx(db), "service": wiring.shared(ServiceFx(tickbase.client()))}
    previous = wiring.current()

    def use(mode: str) -> None:
        wiring.install(replace(previous, fx=adapters[mode]))

    yield use
    wiring.install(previous)


@pytest.fixture
def multi_currency_user(db_session: Session, sample_user: User) -> User:
    for day, amount, currency in [(SAT, 1000.0, "EUR"), (WED, 500.0, "GBp"), (MON, 200.0, "USD")]:
        db_session.add(
            FundEvent(
                user_id=sample_user.id,
                event_type=FundEventType.DEPOSIT,
                amount=amount,
                currency=currency,
                event_date=day,
            )
        )
    db_session.add(Ticker(symbol="SAP.DE", currency="EUR"))
    db_session.add(Ticker(symbol="VOD.L", currency="GBp"))
    for symbol, planned, exit_date in [("SAP.DE", SAT, WED), ("VOD.L", WED, MON)]:
        db_session.add(
            Trade(
                ticker=symbol,
                status=TradeStatus.CLOSE,
                amount=1000.0,
                units=10,
                entry_price=100.0,
                exit_price=110.0,
                date_planned=planned,
                date_ordered=planned,
                exit_date=exit_date,
                user_id=sample_user.id,
            )
        )
    portfolio = Portfolio(user_id=sample_user.id, name="Broker", currency="USD")
    db_session.add(portfolio)
    db_session.commit()
    for day, symbol in [(SAT, "SAP.DE"), (WED, "VOD.L"), (MON, "SAP.DE")]:
        db_session.add(
            PortfolioTransaction(
                portfolio_id=portfolio.id,
                kind="buy",
                date=day,
                ticker=symbol,
                units=Decimal("1"),
                price=Decimal("100"),
                fees=Decimal("0"),
            )
        )
    db_session.commit()
    return sample_user


def _converted_totals(db: Session, user: User) -> dict:
    portfolio = db.query(Portfolio).filter(Portfolio.user_id == user.id).one()
    balance = fund_service.compute_balance(db, user.id)
    analysis = irr_service.compute_analysis(db, user.id)
    ledger = replay(db, portfolio)
    return {
        "equity": balance["equity"],
        "investments": [t.investment_base for t in analysis.realized.transactions],
        "lot_costs": {symbol: [lot.cost for lot in lots] for symbol, lots in ledger.lots.items()},
    }


@pytest.mark.usefixtures("same_rates_stored")
def test_converted_totals_match_yahoo_mode_on_the_same_data(
    db_session: Session, multi_currency_user: User, fx_mode, tickbase: TickbaseStub
) -> None:
    fx_mode("yahoo")
    yahoo = _converted_totals(db_session, multi_currency_user)
    fx_mode("service")
    service = _converted_totals(db_session, multi_currency_user)

    assert tickbase.requests, "service mode read the service"
    assert service == yahoo
    # And they are real conversions: Saturday's EUR deposit at Friday's rate.
    assert service["equity"] == pytest.approx(1000 * 1.10 + 5.0 * 1.32 + 200.0)
    assert service["lot_costs"]["SAP.DE"] == pytest.approx([110.0, 125.0])


class TestWhileTheServiceIsDown:
    @pytest.fixture(autouse=True)
    def down(self, fx_mode, multi_currency_user: User, tickbase: TickbaseStub) -> None:
        fx_mode("service")
        tickbase.down = True

    @pytest.mark.usefixtures("signed_in")
    def test_a_withdrawal_says_market_data_is_unavailable(self, client: TestClient) -> None:
        response = client.post("/api/fund/withdrawal", json={"amount": 10.0, "currency": "EUR"})

        assert response.status_code == 503
        assert "Market data is unavailable right now" in response.json()["detail"]
        assert "unreachable" in response.json()["detail"]

    def test_the_balance_is_not_computed_without_rates(
        self, db_session: Session, multi_currency_user: User
    ) -> None:
        with pytest.raises(FxUnavailableError):
            fund_service.compute_balance(db_session, multi_currency_user.id)
