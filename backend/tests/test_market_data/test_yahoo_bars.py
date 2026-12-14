"""Yahoo Bars adapter specifics, beyond the contract: which table a Symbol is
read from, and that a read costs a fixed number of queries."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date

from sqlalchemy import event
from sqlalchemy.orm import Session

from asistrader.market_data.bars import CloseSeries, DateBounds
from asistrader.market_data.bars.yahoo import YahooBars
from asistrader.models.db import Benchmark, BenchmarkMarketData, MarketData, Ticker

D1, D2 = date(2024, 1, 2), date(2024, 1, 3)


@contextmanager
def counted_queries(db: Session) -> Iterator[list[str]]:
    statements: list[str] = []
    engine = db.get_bind()

    def record(_conn, _cursor, statement, *_args) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def test_a_benchmark_that_is_also_a_ticker_is_read_from_the_tickers_bars(
    db_session: Session,
) -> None:
    db_session.add_all([Ticker(symbol="^IDX"), Benchmark(symbol="^IDX")])
    db_session.add(MarketData(ticker="^IDX", date=D1, close=10.0, adj_close=9.0))
    db_session.add(BenchmarkMarketData(benchmark="^IDX", date=D2, close=99.0))
    db_session.commit()

    bars = YahooBars(db_session)

    assert bars.get_closes(["^IDX"]) == {"^IDX": CloseSeries((D1,), (10.0,), (9.0,))}
    assert bars.get_bounds(["^IDX"]) == {"^IDX": DateBounds(D1, D1)}


def test_reads_cost_the_same_queries_for_one_symbol_or_many(db_session: Session) -> None:
    symbols = [f"T{i}" for i in range(40)]
    db_session.add_all(Ticker(symbol=s) for s in symbols)
    db_session.add_all(MarketData(ticker=s, date=D1, close=1.0) for s in symbols)
    db_session.add(Benchmark(symbol="^IDX"))
    db_session.add(BenchmarkMarketData(benchmark="^IDX", date=D1, close=1.0))
    db_session.commit()
    bars = YahooBars(db_session)

    for read in (bars.get_closes, bars.get_bars, bars.get_bounds):
        with counted_queries(db_session) as one:
            read(["T0", "^IDX"])
        with counted_queries(db_session) as many:
            read([*symbols, "^IDX"])
        # One to tell index Instruments apart, one per table.
        assert len(one) == len(many) == 3
