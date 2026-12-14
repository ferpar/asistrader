"""Conversions of many amounts read FX through the port once (ADR 0004/0005).

Each reader asks for one rate table covering every currency and date it
converts, never a rate per conversion. Rates here come from the in-memory
FX adapter, which records its calls.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from asistrader.market_data.fx.fake import FakeFx
from asistrader.models.db import (
    FundEvent,
    FundEventType,
    Portfolio,
    PortfolioTransaction,
    Ticker,
    Trade,
    TradeStatus,
    User,
)
from asistrader.services import fund_service, irr_service
from asistrader.services.portfolio_computation_service import replay

D1, D2, D3 = date(2026, 4, 6), date(2026, 4, 15), date(2026, 5, 4)


@pytest.fixture
def eur_rates(fake_fx: FakeFx) -> FakeFx:
    fake_fx.set_rate("EUR", D1, 1.10)
    fake_fx.set_rate("EUR", D2, 1.20)
    fake_fx.set_rate("EUR", D3, 1.25)
    fake_fx.set_rate("EUR", date.today() - timedelta(days=1), 1.30)
    return fake_fx


def test_fund_balance_reads_one_rate_table(
    db_session: Session, sample_user: User, eur_rates: FakeFx
) -> None:
    for day, amount, ccy in [(D1, 100.0, "EUR"), (D2, 100.0, "EUR"), (D3, 50.0, "USD")]:
        db_session.add(
            FundEvent(
                user_id=sample_user.id,
                event_type=FundEventType.DEPOSIT,
                amount=amount,
                currency=ccy,
                event_date=day,
            )
        )
    db_session.commit()

    balance = fund_service.compute_balance(db_session, sample_user.id)

    assert balance["equity"] == pytest.approx(110.0 + 120.0 + 50.0)
    assert len(eur_rates.calls) == 1
    currencies, start, end = eur_rates.calls[0]
    assert set(currencies) == {"EUR", "USD"}
    assert (start, end) == (D1, D3)


def test_irr_analysis_reads_one_rate_table(
    db_session: Session, sample_user: User, eur_rates: FakeFx
) -> None:
    db_session.add(Ticker(symbol="EUX", currency="EUR"))
    for planned, exit_date in [(D1, D2), (D2, D3)]:
        db_session.add(
            Trade(
                ticker="EUX",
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
    db_session.commit()

    analysis = irr_service.compute_analysis(db_session, sample_user.id)

    assert [t.investment_base for t in analysis.realized.transactions] == pytest.approx(
        [1100.0, 1200.0]
    )
    assert len(eur_rates.calls) == 1
    currencies, start, end = eur_rates.calls[0]
    assert set(currencies) == {"EUR", "USD"}
    assert (start, end) == (D1, date.today())


def test_portfolio_replay_reads_one_rate_table(
    db_session: Session, sample_user: User, eur_rates: FakeFx
) -> None:
    db_session.add(Ticker(symbol="SAP.DE", currency="EUR"))
    portfolio = Portfolio(user_id=sample_user.id, name="Broker", currency="USD")
    db_session.add(portfolio)
    db_session.commit()
    for day in (D1, D2, D3):
        db_session.add(
            PortfolioTransaction(
                portfolio_id=portfolio.id,
                kind="buy",
                date=day,
                ticker="SAP.DE",
                units=Decimal("1"),
                price=Decimal("100"),
                fees=Decimal("0"),
            )
        )
    db_session.commit()

    ledger = replay(db_session, portfolio)

    assert [lot.cost for lot in ledger.lots["SAP.DE"]] == pytest.approx([110.0, 120.0, 125.0])
    assert len(eur_rates.calls) == 1
    currencies, start, end = eur_rates.calls[0]
    assert set(currencies) == {"EUR", "USD"}
    assert (start, end) == (D1, D3)
