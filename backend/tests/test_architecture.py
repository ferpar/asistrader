"""Only the Yahoo adapter reaches Yahoo or the market-data tables (ADR 0005).

AsisTrader reads market data through the market-data port
(`asistrader.market_data`). The Yahoo adapter is the one place that talks to
Yahoo and to the tables Yahoo mode fills. This test walks every module under
`src/asistrader/` and fails, naming file:line, on any of these outside the
Yahoo adapter:

  * importing `yfinance` (including `importlib.import_module("yfinance")`);
  * a Yahoo Finance URL (`finance.yahoo.com`: the search endpoint and the
    other Yahoo HTTP APIs) in a string that isn't a docstring;
  * referencing a market-data table: the `MarketData`, `TickerSplit`,
    `FxRate` and `BenchmarkMarketData` models of `asistrader.models.db`
    (imported, or reached as an attribute of that module), the
    `Ticker.market_data`/`Benchmark.market_data` relationships (any
    `<expr>.market_data` other than the `asistrader.market_data` package),
    or one of their table names in a raw SQL `text(...)`.

The Yahoo adapter is every capability's `market_data/<capability>/yahoo.py`
and the `market_data/yahoo_sync/` package (Yahoo mode's sync, restatement and
maintenance). `models/db.py`, which defines the models, may name them. Alembic
migrations live outside `src/` and are not walked.

Everything else reaches market data through the port. The Yahoo adapter's
modules themselves may only be imported by the `market_data/` package (its
wiring and the adapters) and by Yahoo-mode maintenance, which calls them
explicitly: the CLIs (`cli/`) and the market-data endpoints' fetch, extend
and force-refresh (`api/market_data.py`).
"""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

import asistrader

SRC = Path(asistrader.__file__).parent

TABLE_MODELS = frozenset({"MarketData", "TickerSplit", "FxRate", "BenchmarkMarketData"})
TABLE_NAMES = re.compile(r"\b(market_data|ticker_splits|fx_rates|benchmark_market_data)\b")
MODELS_MODULES = frozenset({"asistrader.models.db", "asistrader.models"})
YAHOO_URL = "finance.yahoo.com"


def is_yahoo_adapter(relpath: str) -> bool:
    """Whether a module (path relative to `src/asistrader/`, '/'-separated) is
    Yahoo adapter code."""
    parts = relpath.split("/")
    if parts[:2] == ["market_data", "yahoo_sync"]:
        return True
    return len(parts) == 3 and parts[0] == "market_data" and parts[2] == "yahoo.py"


def defines_the_models(relpath: str) -> bool:
    return relpath == "models/db.py"


def may_import_the_yahoo_adapter(relpath: str) -> bool:
    """The port's own package and Yahoo-mode maintenance entry points."""
    return relpath.startswith(("market_data/", "cli/")) or relpath == "api/market_data.py"


def _is_yahoo_adapter_module(module: str) -> bool:
    """`asistrader.market_data.yahoo_sync[...]` or `asistrader.market_data.<capability>.yahoo`."""
    parts = module.split(".")
    if parts[:2] != ["asistrader", "market_data"] or len(parts) < 3:
        return False
    return parts[2] == "yahoo_sync" or (len(parts) == 4 and parts[3] == "yahoo")


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    what: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.what}"


def _module_name(relpath: str) -> str:
    parts = ["asistrader", *relpath.removesuffix(".py").split("/")]
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve_from(node: ast.ImportFrom, relpath: str) -> str:
    """The absolute module an `ImportFrom` imports from."""
    if not node.level:
        return node.module or ""
    package = _module_name(relpath).split(".")
    if not relpath.endswith("__init__.py"):
        package.pop()
    base = package[: len(package) - (node.level - 1)]
    return ".".join([*base, node.module] if node.module else base)


def _dotted(node: ast.expr) -> str | None:
    """`a.b.c` for a chain of attributes on a name, else None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return ".".join(reversed(parts))


def _docstrings(tree: ast.Module) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def find_violations(source: str, relpath: str) -> list[Violation]:
    """Every reach into Yahoo or the market-data tables in one module's source.

    `relpath` is the module's path relative to `src/asistrader/`; it decides
    which rules apply and resolves relative imports.
    """
    if is_yahoo_adapter(relpath):
        return []
    check_tables = not defines_the_models(relpath)
    check_adapter_imports = not may_import_the_yahoo_adapter(relpath)
    tree = ast.parse(source, filename=relpath)
    found: list[Violation] = []

    def flag(node: ast.AST, what: str) -> None:
        found.append(Violation(relpath, node.lineno, what))

    # Names bound to the models module (`from asistrader.models import db`,
    # `import asistrader.models.db as m`, `import asistrader`), so attribute
    # access through them can be resolved to `asistrader.models.db.<Model>`.
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "yfinance" or alias.name.startswith("yfinance."):
                    flag(node, f"imports {alias.name}")
                if check_adapter_imports and _is_yahoo_adapter_module(alias.name):
                    flag(node, f"imports the Yahoo adapter ({alias.name})")
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    root = alias.name.split(".")[0]
                    aliases[root] = root
        elif isinstance(node, ast.ImportFrom):
            module = _resolve_from(node, relpath)
            if module == "yfinance" or module.startswith("yfinance."):
                flag(node, f"imports from {module}")
            if check_adapter_imports and _is_yahoo_adapter_module(module):
                flag(node, f"imports the Yahoo adapter ({module})")
            for alias in node.names:
                full = f"{module}.{alias.name}"
                if (
                    check_adapter_imports
                    and not _is_yahoo_adapter_module(module)
                    and _is_yahoo_adapter_module(full)
                ):
                    flag(node, f"imports the Yahoo adapter ({full})")
                if check_tables and module in MODELS_MODULES and alias.name in TABLE_MODELS:
                    flag(node, f"imports the market-data table model {alias.name}")
                aliases[alias.asname or alias.name] = full

    docstrings = _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if YAHOO_URL in node.value and id(node) not in docstrings:
                flag(node, f"names a Yahoo Finance URL ({node.value!r})")
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            first = node.args[0] if node.args else None
            literal = first.value if isinstance(first, ast.Constant) else None
            if not isinstance(literal, str):
                continue
            if name in {"import_module", "__import__"} and literal.split(".")[0] == "yfinance":
                flag(node, f"imports {literal}")
            if check_tables and name == "text" and TABLE_NAMES.search(literal):
                flag(node, "queries a market-data table in raw SQL")
        elif check_tables and isinstance(node, ast.Attribute):
            dotted = _dotted(node)
            if dotted is not None and node.attr in TABLE_MODELS:
                head, _, rest = dotted.partition(".")
                resolved = f"{aliases.get(head, head)}.{rest}" if rest else dotted
                if resolved.rsplit(".", 1)[0] in MODELS_MODULES:
                    flag(node, f"references the market-data table model {node.attr}")
            if node.attr == "market_data":
                base = _dotted(node.value)
                if base is None or aliases.get(base, base) != "asistrader":
                    flag(node, "reaches market-data rows through a `.market_data` relationship")
    return sorted(found, key=lambda v: v.line)


def scan(root: Path) -> list[Violation]:
    """Every violation in the modules under `root` (a copy of `src/asistrader/`)."""
    found: list[Violation] = []
    for path in sorted(root.rglob("*.py")):
        relpath = path.relative_to(root).as_posix()
        found.extend(find_violations(path.read_text(), relpath))
    return found


# ── The rule ──


def test_only_the_yahoo_adapter_reaches_yahoo_or_the_market_data_tables() -> None:
    violations = scan(SRC)
    assert not violations, (
        "Outside the Yahoo adapter (market_data/*/yahoo.py, market_data/yahoo_sync/), "
        "go through the market-data port instead:\n" + "\n".join(map(str, violations))
    )


# ── The checker catches what it should ──


@pytest.mark.parametrize(
    "source",
    [
        "import yfinance\n",
        "import yfinance as yf\n",
        "from yfinance import Ticker\n",
        "import importlib\nimportlib.import_module('yfinance')\n",
        "URL = 'https://query1.finance.yahoo.com/v1/finance/search'\n",
        "from asistrader.models.db import Ticker, MarketData\n",
        "from asistrader.models.db import FxRate as Row\n",
        "from ..models.db import TickerSplit\n",
        "from asistrader.models import db\ndb.BenchmarkMarketData\n",
        "import asistrader.models.db as m\nm.FxRate\n",
        "import asistrader.models.db\nasistrader.models.db.MarketData\n",
        "from sqlalchemy import text\ntext('SELECT close FROM market_data')\n",
        "def f(ticker):\n    return ticker.market_data\n",
        "from asistrader.market_data.fx import yahoo as yahoo_fx\n",
        "from asistrader.market_data.bars.yahoo import YahooBars\n",
        "from asistrader.market_data.yahoo_sync import tickers\n",
        "import asistrader.market_data.yahoo_sync.fx\n",
        "def f():\n    from asistrader.market_data.yahoo_sync.tickers import sync_all\n",
    ],
)
def test_a_reach_into_yahoo_or_the_tables_is_a_violation(source: str) -> None:
    assert find_violations(source, "services/some_service.py")


@pytest.mark.parametrize(
    "source",
    [
        '"""Synced from yfinance via https://finance.yahoo.com."""\n',
        "from asistrader.models.db import Ticker, Benchmark\n",
        "from asistrader.market_data.fx import FxRate\nFxRate\n",
        "from asistrader import market_data\nmarket_data.FxRate\n",
        "from asistrader import market_data\nmarket_data.bars(None)\n",
        "import asistrader.market_data\nasistrader.market_data.bars(None)\n",
        "from sqlalchemy import text\ntext('SELECT 1 FROM tickers')\n",
        "from asistrader.market_data.fx import FxRateTable, normalize_currency\n",
        "from asistrader.market_data.bars.fake import FakeBars\n",
    ],
)
def test_the_port_and_other_tables_are_not_violations(source: str) -> None:
    assert find_violations(source, "services/some_service.py") == []


def test_the_yahoo_adapter_and_the_models_module_are_exempt() -> None:
    reach = "import yfinance\nfrom asistrader.models.db import MarketData\n"

    assert find_violations(reach, "market_data/bars/yahoo.py") == []
    assert find_violations(reach, "market_data/yahoo_sync/tickers.py") == []
    assert [v.what for v in find_violations(reach, "models/db.py")] == ["imports yfinance"]
    assert len(find_violations(reach, "market_data/bars/fake.py")) == 2
    assert len(find_violations(reach, "market_data/wiring.py")) == 2


def test_only_the_port_and_maintenance_may_import_the_yahoo_adapter() -> None:
    source = "from asistrader.market_data.yahoo_sync import tickers\n"

    assert find_violations(source, "market_data/wiring.py") == []
    assert find_violations(source, "market_data/coverage/yahoo.py") == []
    assert find_violations(source, "cli/backfill_adj_close.py") == []
    assert find_violations(source, "api/market_data.py") == []
    assert find_violations(source, "api/benchmarks.py")
    assert find_violations(source, "services/fx_service.py")


def test_a_violation_added_to_the_tree_fails_the_scan_naming_file_and_line(tmp_path: Path) -> None:
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "clean.py").write_text("from asistrader import market_data\n")
    (tmp_path / "services" / "sneaky.py").write_text(
        '"""Reads bars."""\n\nfrom asistrader.models.db import MarketData, Ticker\n'
    )
    (tmp_path / "market_data" / "bars").mkdir(parents=True)
    (tmp_path / "market_data" / "bars" / "yahoo.py").write_text("import yfinance\n")

    assert [str(v) for v in scan(tmp_path)] == [
        "services/sneaky.py:3: imports the market-data table model MarketData"
    ]
