"""The simulation engine (ADR 0011): pure computation over market data,
read only through the market-data ports (Bars, FX, Splits), with everything
else taken as plain data, so it can later become a backtesting service.
`tests/test_engine_architecture.py` enforces this.
"""
