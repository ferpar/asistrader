"""The simulation engine reads market data only through the ports (ADR 0011).

The engine (`src/asistrader/simulation/engine/`) is the pure computation over
market data behind Simulations and Backtests: past-date Radar cards, and later
Preset filters and sorts, Backtests and baseline indexes. It must be
extractable as a backtesting service the way Tickbase was (ADR 0004), so it
reads market data only through the market-data ports (Bars, FX, Splits) and
takes everything else (Presets, Selection Rules, universes) as plain data.

This test walks every module under the engine and fails, naming file:line, on
any import of AsisTrader code other than:

  * the engine's own modules (`asistrader.simulation.engine[...]`);
  * a market-data port: `asistrader.market_data.bars`, `.fx` or `.splits`,
    or that capability's `port` module.

So no models, services, API, database, auth, the market-data package root
(its wiring opens database sessions) or any adapter, however it's named
(`from asistrader.market_data.bars import yahoo` too). Third-party and
standard library imports aren't checked.

Known limitation, for the later extraction: the rule covers the engine's own
imports, not what Python loads on the way. Importing a port runs its parent
package, `asistrader/market_data/__init__.py`, whose wiring imports FastAPI,
SQLAlchemy, `asistrader.db.database` and, through the Yahoo adapters,
`asistrader.models.db` and yfinance. So `import asistrader.simulation.engine`
loads all of them at runtime. Extracting the engine will need the ports out
of that package (or its `__init__` made import-light) first.
"""

import ast
from dataclasses import dataclass
from pathlib import Path

import pytest

import asistrader

SRC = Path(asistrader.__file__).parent
ENGINE = SRC / "simulation" / "engine"
ENGINE_PACKAGE = "asistrader.simulation.engine"
PORTS = frozenset(
    f"asistrader.market_data.{capability}{suffix}"
    for capability in ("bars", "fx", "splits")
    for suffix in ("", ".port")
)


def allowed(module: str) -> bool:
    """Whether the engine may import `module` (an absolute dotted name)."""
    if module != "asistrader" and not module.startswith("asistrader."):
        return True
    return module in PORTS or module == ENGINE_PACKAGE or module.startswith(ENGINE_PACKAGE + ".")


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    module: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: imports {self.module}"


def _is_submodule(module: str) -> bool:
    """Whether `module` (dotted) is a module or package under `src/asistrader/`."""
    parts = module.split(".")
    if parts[0] != "asistrader":
        return False
    path = SRC.joinpath(*parts[1:])
    return path.with_suffix(".py").is_file() or (path / "__init__.py").is_file()


def _package_of(relpath: str) -> list[str]:
    """The package a module (path relative to the engine) lives in."""
    parts = [*ENGINE_PACKAGE.split("."), *relpath.removesuffix(".py").split("/")]
    parts.pop()  # the module itself, or `__init__` of the package
    return parts


def find_violations(source: str, relpath: str) -> list[Violation]:
    """Every import of AsisTrader code the engine may not use in one module.

    `relpath` is the module's path relative to the engine package; it
    resolves relative imports.
    """
    tree = ast.parse(source, filename=relpath)
    found: list[Violation] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not allowed(alias.name):
                    found.append(Violation(relpath, node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package = _package_of(relpath)
                base = package[: len(package) - (node.level - 1)]
                module = ".".join([*base, node.module] if node.module else base)
            else:
                module = node.module or ""
            # `from asistrader.market_data import bars` names a port module;
            # `from asistrader.market_data import Bars` reaches the package
            # root; `from asistrader.market_data.bars import yahoo` imports an
            # adapter from an allowed port package.
            for alias in node.names:
                full = f"{module}.{alias.name}"
                if allowed(module) and not _is_submodule(full):
                    continue
                if not allowed(full):
                    found.append(Violation(relpath, node.lineno, full))
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            first = node.args[0] if node.args else None
            if (
                name in {"import_module", "__import__"}
                and isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and not allowed(first.value)
            ):
                found.append(Violation(relpath, node.lineno, first.value))
    return sorted(found, key=lambda v: v.line)


def scan(root: Path) -> list[Violation]:
    """Every violation in the modules under `root` (a copy of the engine)."""
    found: list[Violation] = []
    for path in sorted(root.rglob("*.py")):
        found.extend(find_violations(path.read_text(), path.relative_to(root).as_posix()))
    return found


# ── The rule ──


def test_the_engine_imports_only_the_market_data_ports_and_itself() -> None:
    assert ENGINE.is_dir()
    violations = scan(ENGINE)
    assert not violations, (
        "The simulation engine reads market data only through the ports "
        "(asistrader.market_data.bars/fx/splits) and takes everything else as "
        "plain data (ADR 0011):\n" + "\n".join(map(str, violations))
    )


# ── The checker catches what it should ──


@pytest.mark.parametrize(
    "source",
    [
        "from asistrader.models.db import Ticker\n",
        "from asistrader.models import schemas\n",
        "import asistrader.models.db\n",
        "from asistrader.services.vigor import indicators\n",
        "from asistrader.services import ticker_service\n",
        "from asistrader.api import market_data\n",
        "from asistrader.db.database import get_db\n",
        "from asistrader import market_data\n",
        "from asistrader.market_data import Bars\n",
        "from asistrader.market_data.bars.yahoo import YahooBars\n",
        "from asistrader.market_data.bars.fake import FakeBars\n",
        "from asistrader.market_data.quotes import Quotes\n",
        "from asistrader.market_data.instruments import Instruments\n",
        "from asistrader.market_data.coverage import Coverage\n",
        "from asistrader.market_data import wiring\n",
        "from asistrader.market_data.bars import yahoo\n",
        "from asistrader.market_data.bars import service\n",
        "from asistrader.market_data.bars import fake\n",
        "from asistrader.market_data.bars import Bars, yahoo\n",
        "from asistrader.market_data.fx import yahoo\n",
        "from asistrader.market_data.splits import service as tickbase\n",
        "from ...services import vigor\n",
        "from ... import models\n",
        "def f():\n    from asistrader.models.db import Ticker\n",
        "import importlib\nimportlib.import_module('asistrader.services.vigor')\n",
    ],
)
def test_a_reach_outside_the_ports_is_a_violation(source: str) -> None:
    assert find_violations(source, "cards.py")


@pytest.mark.parametrize(
    "source",
    [
        "from collections.abc import Sequence\nfrom datetime import date\n",
        "import math\n",
        "from asistrader.market_data.bars import Bars, CloseSeries\n",
        "from asistrader.market_data.bars.port import Bar\n",
        "from asistrader.market_data.bars import port\n",
        "from asistrader.market_data.fx import FxRateTable\n",
        "from asistrader.market_data.splits import Split, Splits\n",
        "from asistrader.market_data import bars, fx, splits\n",
        "from asistrader.simulation.engine import indicators\n",
        "from asistrader.simulation.engine.indicators import sma\n",
        "from . import indicators\n",
        "from .indicators import sma\n",
    ],
)
def test_the_ports_and_the_engine_itself_are_not_violations(source: str) -> None:
    assert find_violations(source, "cards.py") == []


def test_relative_imports_resolve_from_the_module_s_package() -> None:
    assert find_violations("from .. import indicators\n", "sub/module.py") == []
    assert [v.module for v in find_violations("from ... import models\n", "cards.py")] == [
        "asistrader.models"
    ]


def test_a_violation_added_to_the_engine_fails_the_scan_naming_file_and_line(
    tmp_path: Path,
) -> None:
    (tmp_path / "clean.py").write_text("from asistrader.market_data.bars import Bars\n")
    (tmp_path / "sneaky.py").write_text(
        '"""Reads tickers."""\n\nfrom asistrader.models.db import Ticker\n'
    )

    assert [str(v) for v in scan(tmp_path)] == [
        "sneaky.py:3: imports asistrader.models.db.Ticker"
    ]
