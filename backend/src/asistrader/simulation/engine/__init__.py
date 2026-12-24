"""The simulation engine (ADR 0011): pure computation over market data,
read only through the market-data ports (Bars, FX, Splits), with everything
else taken as plain data, so it can later become a backtesting service.
`tests/test_engine_architecture.py` enforces this on the engine's imports.

Known limitation: importing a port runs `asistrader/market_data/__init__.py`,
which loads FastAPI, SQLAlchemy, the database module, the models and yfinance,
so the engine isn't yet light at runtime (see that test's docstring).
"""
