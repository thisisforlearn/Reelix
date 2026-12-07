"""Tests for the Reelix finance engine.

The important test is :func:`test_future_perturbation_proof`: bars after a
cutoff are multiplied by a large factor and the run must stay identical up to
the cutoff.  A straddling trade (entered before the cutoff, exited after it)
keeps an identical entry; only its exit is a future observation and may move.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import numpy as np
import polars as pl
import pytest

from reelix_brain.finance import (
    DATA_ROOT,
    STRATEGIES,
    BacktestResult,
    Trade,
    compute_metrics,
    get_strategy,
    list_symbols,
    load_symbol,
    pick_symbol,
    run_backtest,
    signals,
)

STRATEGY_CASES = [
    ("sma_cross", {"fast": 10, "slow": 30}),
    ("ema_cross", {"fast": 8, "slow": 21}),
    ("rsi_reversion", {"period": 14, "oversold": 35, "overbought": 65}),
    ("momentum", {"lookback": 60}),
    ("breakout", {"entry": 20, "exit": 10}),
]

REQUIRED_METRICS = {
    "total_return",
    "cagr",
    "volatility",
    "sharpe",
    "sortino",
    "max_drawdown",
    "calmar",
    "win_rate",
    "profit_factor",
    "trades",
    "exposure",
    "benchmark_return",
    "excess_return",
    "oos_return",
    "var95",
    "cvar95",
}

SMALL_ROOT = DATA_ROOT / "macroTXT-FORMATE" / "data" / "daily" / "macro" / "at"
AAPL_PATH = (
    DATA_ROOT
    / "US -TXT-FORMATE"
    / "data"
    / "daily"
    / "us"
    / "nasdaq stocks"
    / "1"
    / "aapl.us.txt"
)

requires_data = pytest.mark.skipif(not DATA_ROOT.is_dir(), reason="market data tree not available")


def make_bars(n: int = 700, seed: int = 11) -> pl.DataFrame:
    """Deterministic synthetic daily bars with trends and noise."""
    rng = np.random.default_rng(seed)
    rets = 0.0003 + 0.008 * np.sin(np.arange(n) / 13.0) + rng.normal(0, 0.011, n)
    close = 50.0 * np.exp(np.cumsum(rets))
    open_ = close * (1 + rng.normal(0, 0.003, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.004, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.004, n)))
    return pl.DataFrame(
        {
            "date": [datetime(2016, 1, 1) + timedelta(days=i) for i in range(n)],
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": rng.integers(100_000, 1_000_000, n).astype(float),
            "openint": np.zeros(n),
        }
    )


@pytest.fixture(scope="module")
def bars() -> pl.DataFrame:
    return make_bars()


# --------------------------------------------------------------------------- #
# strategies
# --------------------------------------------------------------------------- #


def test_strategy_registry():
    for name in ("sma_cross", "ema_cross", "rsi_reversion", "momentum", "breakout"):
        assert name in STRATEGIES
        spec = get_strategy(name)
        assert spec.name == name
        assert isinstance(spec.default_params, dict)
    with pytest.raises(KeyError):
        get_strategy("does_not_exist")


@pytest.mark.parametrize("name,params", STRATEGY_CASES)
def test_signals_are_binary_and_aligned(bars, name, params):
    sig = signals(bars, name, params)
    assert len(sig) == bars.height
    assert sig.null_count() == 0
    assert set(sig.unique().to_list()) <= {0, 1}


@pytest.mark.parametrize("name,params", STRATEGY_CASES)
def test_signals_do_not_look_ahead(bars, name, params):
    """A bar's signal is the same whether or not later bars exist."""
    cutoff = 450
    full = signals(bars, name, params)
    prefix = signals(bars.head(cutoff), name, params)
    assert full.head(cutoff).equals(prefix)


def test_signal_executes_next_open():
    """A signal on bar i must be traded at bar i+1's open, not bar i's."""
    n = 120
    close = np.linspace(100.0, 160.0, n)
    df = pl.DataFrame(
        {
            "date": [datetime(2020, 1, 1) + timedelta(days=i) for i in range(n)],
            "open": close * 1.001,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": np.full(n, 1000.0),
            "openint": np.zeros(n),
        }
    )
    name, params = "sma_cross", {"fast": 5, "slow": 20}
    sig = signals(df, name, params)
    first = int(np.flatnonzero(sig.to_numpy() == 1)[0])
    result = run_backtest(df, name, params)
    assert result.trades, "expected at least one trade"
    trade = result.trades[0]
    assert trade.entry_date == result.dates[first + 1]
    assert trade.entry_price == pytest.approx(df["open"][first + 1])
    # Nothing can happen before the first signal.
    assert result.equity[: first + 1] == pytest.approx([1.0] * (first + 1))


# --------------------------------------------------------------------------- #
# backtest
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name,params", STRATEGY_CASES)
def test_future_perturbation_proof(bars, name, params):
    """Perturbing the future must not change the past."""
    cutoff = 450
    factor = 1.9
    perturbed = bars.with_columns(
        [
            pl.when(pl.int_range(pl.len()) >= cutoff)
            .then(pl.col(col) * factor)
            .otherwise(pl.col(col))
            .alias(col)
            for col in ("open", "high", "low", "close")
        ]
    )
    base = run_backtest(bars, name, params)
    after = run_backtest(perturbed, name, params)

    # (a) trades entered before the cutoff are identical (entries always;
    # exits too when they happened before the cutoff).
    index = {date: i for i, date in enumerate(base.dates)}
    base_trades = [t for t in base.trades if index[t.entry_date] < cutoff]
    after_trades = [t for t in after.trades if index[t.entry_date] < cutoff]
    assert len(base_trades) == len(after_trades)
    for before, later in zip(base_trades, after_trades):
        assert before.entry_date == later.entry_date
        assert before.entry_price == pytest.approx(later.entry_price, rel=1e-12)
        if index[before.exit_date] < cutoff:
            assert before == later

    # (b) equity up to the cutoff is unchanged.
    np.testing.assert_allclose(base.equity[:cutoff], after.equity[:cutoff], atol=1e-9, rtol=0)


def test_costs_reduce_returns(bars):
    name, params = "sma_cross", {"fast": 10, "slow": 30}
    free = run_backtest(bars, name, params, cost_bps=0.0, slippage_bps=0.0)
    paid = run_backtest(bars, name, params, cost_bps=5.0, slippage_bps=5.0)
    assert free.trades and paid.trades
    assert len(free.trades) == len(paid.trades)
    assert paid.metrics["total_return"] < free.metrics["total_return"]
    assert paid.metrics["excess_return"] <= free.metrics["excess_return"]


@pytest.mark.parametrize("name,params", STRATEGY_CASES)
def test_backtest_has_no_nans(bars, name, params):
    result = run_backtest(bars, name, params, symbol="TEST.US")
    assert isinstance(result, BacktestResult)
    assert len(result.dates) == bars.height
    assert len(result.equity) == bars.height
    assert len(result.benchmark) == bars.height
    assert all(math.isfinite(v) and v > 0 for v in result.equity)
    assert all(math.isfinite(v) and v > 0 for v in result.benchmark)
    assert REQUIRED_METRICS <= set(result.metrics)
    assert all(math.isfinite(v) for v in result.metrics.values())


def test_metrics_are_sane(bars):
    result = run_backtest(bars, "sma_cross", {"fast": 10, "slow": 30}, symbol="TEST.US")
    m = result.metrics
    assert m["total_return"] == pytest.approx(result.equity[-1] - 1.0)
    assert m["benchmark_return"] == pytest.approx(result.benchmark[-1] / result.benchmark[0] - 1.0)
    # excess_return is annualised (strategy CAGR - benchmark CAGR), not a naive
    # difference of compounded returns.
    from datetime import date

    years = max(
        (date.fromisoformat(result.end) - date.fromisoformat(result.start)).days / 365.25,
        1 / 365.25,
    )
    bench_cagr = result.benchmark[-1] ** (1 / years) - 1
    assert m["excess_return"] == pytest.approx(m["cagr"] - bench_cagr, rel=0.02)
    assert -1.0 <= m["max_drawdown"] <= 0.0
    assert 0.0 <= m["win_rate"] <= 1.0
    assert 0.0 <= m["exposure"] <= 1.0
    assert m["trades"] == len(result.trades)
    assert m["profit_factor"] >= 0.0
    assert m["cvar95"] <= m["var95"] + 1e-12
    assert m["volatility"] >= 0.0


def test_oos_return_matches_isolated_run(bars):
    name, params = "sma_cross", {"fast": 10, "slow": 30}
    result = run_backtest(bars, name, params)
    split = int(bars.height * 0.7)
    isolated = run_backtest(bars.slice(split, bars.height - split), name, params)
    assert result.metrics["oos_return"] == pytest.approx(isolated.metrics["total_return"], abs=1e-12)


def test_trades_are_consistent(bars):
    result = run_backtest(bars, "ema_cross", {"fast": 8, "slow": 21})
    index = {date: i for i, date in enumerate(result.dates)}
    assert result.trades
    for trade in result.trades:
        assert isinstance(trade, Trade)
        assert trade.entry_date in index and trade.exit_date in index
        assert index[trade.exit_date] >= index[trade.entry_date]
        assert trade.bars == index[trade.exit_date] - index[trade.entry_date]
        assert trade.entry_price > 0 and trade.exit_price > 0
        assert math.isfinite(trade.pnl_pct)


def test_non_positive_prices_are_safe(bars):
    """Macro series can be zero or negative; the engine must stay finite."""
    weird = bars.with_columns(
        pl.when(pl.int_range(pl.len()) % 37 == 0)
        .then(-1.0)
        .when(pl.int_range(pl.len()) % 53 == 0)
        .then(0.0)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    for name, params in STRATEGY_CASES:
        result = run_backtest(weird, name, params)
        assert all(math.isfinite(v) for v in result.equity)
        assert all(math.isfinite(v) for v in result.metrics.values())


def test_empty_inputs_are_safe():
    df = pl.DataFrame(
        schema={
            "date": pl.Datetime,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
        }
    )
    result = run_backtest(df, "sma_cross", {})
    assert result.equity == [] and result.trades == []
    assert REQUIRED_METRICS <= set(result.metrics)
    assert all(math.isfinite(v) for v in result.metrics.values())

    metrics = compute_metrics([], [], [], [])
    assert REQUIRED_METRICS <= set(metrics)
    assert all(math.isfinite(v) for v in metrics.values())


# --------------------------------------------------------------------------- #
# data
# --------------------------------------------------------------------------- #


@requires_data
def test_list_symbols_small_root():
    symbols = list_symbols(SMALL_ROOT)
    assert symbols == sorted(symbols)
    assert len(symbols) == len(set(symbols))
    assert "CPABAT.M" in symbols
    assert list_symbols(SMALL_ROOT) == symbols  # cached in-process


@requires_data
def test_load_symbol_aapl():
    df = load_symbol("AAPL.US")
    assert df.columns == ["date", "open", "high", "low", "close", "volume", "openint"]
    assert df.schema["date"] == pl.Datetime
    for col in ("open", "high", "low", "close", "volume", "openint"):
        assert df.schema[col] == pl.Float64
    assert df.height > 1000
    assert df["date"].is_sorted()
    assert df["date"].n_unique() == df.height
    assert df["close"].null_count() == 0

    if AAPL_PATH.is_file():
        raw = pl.read_csv(AAPL_PATH, has_header=True, infer_schema_length=0)
        assert float(raw[raw.columns[7]][-1]) == pytest.approx(df["close"][-1])


@requires_data
def test_load_symbol_is_case_insensitive_and_accepts_short_name():
    long_form = load_symbol("AAPL.US")
    assert load_symbol("aapl.us").equals(long_form)
    assert load_symbol("AAPL").equals(long_form)


@requires_data
def test_load_symbol_short_series():
    df = load_symbol("CPABAT.M", root=SMALL_ROOT)
    assert df.height >= 1
    assert df.columns == ["date", "open", "high", "low", "close", "volume", "openint"]


@requires_data
def test_load_symbol_unknown_raises():
    with pytest.raises(KeyError):
        load_symbol("NOPE.US", root=SMALL_ROOT)


@requires_data
def test_pick_symbol_uses_ticker_from_topic():
    assert pick_symbol("Is CPABAT.M inflation?", root=SMALL_ROOT) == "CPABAT.M"
    assert pick_symbol("AAPL earnings", root=DATA_ROOT) == "AAPL.US"


@requires_data
def test_pick_symbol_fallback_is_deterministic():
    topic = "why inflation feels expensive"
    first = pick_symbol(topic, root=SMALL_ROOT)
    assert first == pick_symbol(topic, root=SMALL_ROOT)
    assert first in list_symbols(SMALL_ROOT)
