"""Finance engine for Reelix: data, strategies, backtests and metrics."""

from .backtest import BacktestResult, Trade, run_backtest
from .data import DATA_ROOT, list_symbols, load_symbol, pick_symbol
from .metrics import compute_metrics
from .strategies import STRATEGIES, StrategySpec, get_strategy, signals

__all__ = [
    "DATA_ROOT",
    "list_symbols",
    "load_symbol",
    "pick_symbol",
    "STRATEGIES",
    "StrategySpec",
    "get_strategy",
    "signals",
    "Trade",
    "BacktestResult",
    "run_backtest",
    "compute_metrics",
]
