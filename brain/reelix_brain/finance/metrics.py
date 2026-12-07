"""Performance metrics.

Conventions used across Reelix (``script.py`` formats them as percentages):

* returns, drawdowns, win rates and exposures are **fractions** (0.12 == 12%),
* ``max_drawdown`` is negative (peak-to-trough return), ``calmar`` divides by
  its absolute value,
* everything is annualised with 252 trading days,
* every value is a finite float - no NaN/inf leaks into JSON.
"""

from __future__ import annotations

import math

import numpy as np

TRADING_DAYS = 252


def _vec(values) -> np.ndarray:
    if values is None:
        return np.array([], dtype=np.float64)
    if hasattr(values, "to_numpy"):
        values = values.to_numpy()
    arr = np.asarray(values, dtype=np.float64).ravel()
    return np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)


def _finite(value: float, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def compute_metrics(
    returns,
    equity,
    trades,
    benchmark_equity,
    risk_free: float = 0.0,
    periods_per_year: float = TRADING_DAYS,
    held=None,
) -> dict[str, float]:
    """Summarise a backtest.

    ``returns`` are daily strategy returns, ``equity`` the equity curve
    (starting near 1.0), ``trades`` a list of :class:`~.backtest.Trade` and
    ``benchmark_equity`` the buy-and-hold curve.  ``risk_free`` is annual.
    """
    eq = _vec(equity)
    if eq.size == 0:
        eq = np.array([1.0])
    if eq[0] == 0:
        eq = np.concatenate([[1.0], eq[1:]]) if eq.size > 1 else np.array([1.0])
    bench = _vec(benchmark_equity)
    rets = _vec(returns)
    if rets.size != eq.size - 1:
        rets = eq[1:] / eq[:-1] - 1.0 if eq.size > 1 else np.array([], dtype=np.float64)
    rets = np.nan_to_num(rets, nan=0.0, posinf=0.0, neginf=0.0)

    trade_list = list(trades or [])
    n_bars = max(0, eq.size - 1)
    ppy = max(float(periods_per_year), 1.0)
    years = n_bars / ppy

    total_return = float(eq[-1] / eq[0] - 1.0)
    if years > 0 and eq[-1] > 0:
        cagr = float((eq[-1] / eq[0]) ** (1.0 / years) - 1.0)
        if not math.isfinite(cagr):
            cagr = 10.0
        cagr = max(-1.0, min(cagr, 10.0))
    elif years > 0:
        cagr = -1.0
    else:
        cagr = 0.0

    if rets.size > 1:
        std = float(rets.std(ddof=1))
        vol = std * math.sqrt(ppy)
        mean_excess = float(rets.mean()) - risk_free / ppy
        sharpe = mean_excess / std * math.sqrt(ppy) if std > 0 else 0.0
        downside = np.minimum(rets, 0.0)
        downside_std = float(math.sqrt(float(np.mean(downside**2))))
        if downside_std > 0:
            sortino = mean_excess / downside_std * math.sqrt(ppy)
        else:
            # no downside at all: a perfect monotone winner must not rank as 0
            sortino = 99.0 if mean_excess > 0 else 0.0
    else:
        vol = sharpe = sortino = 0.0

    peak = np.maximum.accumulate(eq)
    with np.errstate(divide="ignore", invalid="ignore"):
        drawdown = np.where(peak > 0, eq / peak - 1.0, 0.0)
    max_drawdown = float(np.min(drawdown)) if drawdown.size else 0.0
    calmar = float(cagr / abs(max_drawdown)) if max_drawdown < 0 else 0.0

    pnls = np.array([_finite(getattr(t, "pnl_pct", 0.0)) for t in trade_list], dtype=np.float64)
    wins = pnls[pnls > 0]
    losses = pnls[pnls < 0]
    win_rate = float(wins.size / pnls.size) if pnls.size else 0.0
    gross_profit = float(wins.sum())
    gross_loss = float(-losses.sum())
    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    else:
        # no losing trade: cap it, never report gross profit as if it were a ratio
        profit_factor = 99.0 if gross_profit > 0 else 0.0

    if held is not None:
        h = _vec(held)
        exposure = float(np.mean(h)) if h.size else 0.0
    elif n_bars > 0 and trade_list:
        exposure = float(sum(max(getattr(t, "bars", 0), 0) for t in trade_list) / n_bars)
    elif n_bars > 0:
        exposure = float(np.mean(rets != 0.0)) if rets.size else 0.0
    else:
        exposure = 0.0
    exposure = min(1.0, max(0.0, exposure))

    benchmark_return = float(bench[-1] / bench[0] - 1.0) if bench.size and bench[0] != 0 else 0.0
    if bench.size > 1 and bench[0] > 0 and bench[-1] > 0 and years > 0:
        bench_cagr = float((bench[-1] / bench[0]) ** (1.0 / years) - 1.0)
    else:
        bench_cagr = 0.0
    # compare like with like: annualised strategy vs annualised benchmark
    excess_return = cagr - bench_cagr

    if rets.size:
        var95 = float(np.percentile(rets, 5))
        tail = rets[rets <= var95]
        cvar95 = float(tail.mean()) if tail.size else var95
    else:
        var95 = cvar95 = 0.0

    raw = {
        "total_return": total_return,
        "cagr": cagr,
        "volatility": vol,
        "sharpe": sharpe,
        "sortino": sortino,
        "max_drawdown": max_drawdown,
        "calmar": calmar,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "trades": float(len(trade_list)),
        "exposure": exposure,
        "benchmark_return": benchmark_return,
        "excess_return": excess_return,
        "oos_return": 0.0,
        "var95": var95,
        "cvar95": cvar95,
    }
    return {key: _finite(value) for key, value in raw.items()}
