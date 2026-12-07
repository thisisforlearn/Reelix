"""Vectorised backtesting.

Execution model (the no-look-ahead contract):

* a signal decided on bar *i* becomes the held position at bar *i+1*'s OPEN,
* the equity curve is marked to market every close,
* every position change pays ``(cost_bps + slippage_bps) / 10000`` of the
  traded notional.

The first 70% of bars are in-sample, the last 30% out-of-sample.  OOS is a
fresh run of the same rules on the OOS slice only, starting flat.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from .metrics import compute_metrics
from .strategies import get_strategy, signals


@dataclass
class Trade:
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    pnl_pct: float
    bars: int


@dataclass
class BacktestResult:
    symbol: str = ""
    strategy: str = ""
    params: dict = field(default_factory=dict)
    start: str = ""
    end: str = ""
    dates: list[str] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    benchmark: list[float] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)


def _prepare(df: pl.DataFrame) -> pl.DataFrame:
    if not isinstance(df, pl.DataFrame):
        raise TypeError(f"run_backtest expects a polars DataFrame, got {type(df)!r}")
    missing = [c for c in ("date", "open", "high", "low", "close") if c not in df.columns]
    if missing:
        raise ValueError(f"missing required columns: {missing}")

    out = df
    dtype = out.schema["date"]
    if dtype == pl.Date:
        out = out.with_columns(pl.col("date").cast(pl.Datetime))
    elif dtype == pl.Utf8:
        out = out.with_columns(pl.col("date").str.strptime(pl.Datetime, strict=False))
    elif dtype not in (pl.Datetime,):
        out = out.with_columns(pl.col("date").cast(pl.Datetime))

    out = out.drop_nulls("date").sort("date")
    out = out.unique(subset="date", keep="last", maintain_order=True).sort("date")
    return out


def _clean_prices(values: Any) -> np.ndarray:
    """Positive, finite price path: bad points are carried forward."""
    arr = np.asarray(values, dtype=np.float64).ravel()
    good = np.isfinite(arr) & (arr > 0)
    if not good.any():
        return np.ones_like(arr)
    idx = np.where(good, np.arange(arr.size), 0)
    np.maximum.accumulate(idx, out=idx)
    # forward fill only: the caller drops the prefix before the first valid bar
    return arr[idx]


def _simulate(
    open_px: np.ndarray,
    close_px: np.ndarray,
    target: np.ndarray,
    fee: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Equity curve plus held/previous position arrays.

    ``target[i]`` is the position decided on bar *i*; it is held from bar
    *i+1*'s open.  Hence ``held[t] = target[t-1]`` and trades happen at
    ``open[t]`` whenever ``held[t] != held[t-1]``.
    """
    n = close_px.size
    if n == 0:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64), np.array([], dtype=np.float64)

    held = np.zeros(n, dtype=np.float64)
    if n > 1:
        held[1:] = target[:-1]
    prev = np.zeros(n, dtype=np.float64)
    if n > 1:
        prev[1:] = held[:-1]

    gap = np.zeros(n, dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        gap[1:] = open_px[1:] / close_px[:-1] - 1.0
        intraday = close_px / open_px - 1.0
    gap = np.nan_to_num(gap, nan=0.0, posinf=0.0, neginf=0.0)
    intraday = np.nan_to_num(intraday, nan=0.0, posinf=0.0, neginf=0.0)

    gross = (1.0 + prev * gap) * (1.0 + held * intraday)
    turnover = np.abs(held - prev)
    factor = gross * (1.0 - turnover * fee)
    factor = np.where(np.isfinite(factor), factor, 1.0)
    equity = np.cumprod(factor)
    equity = np.where(np.isfinite(equity), equity, 1.0)
    if equity.size:
        equity[0] = 1.0
    return equity, held, prev


def _trade(
    entry_idx: int,
    exit_idx: int,
    entry_price: float,
    exit_price: float,
    fee: float,
    date_strs: list[str],
) -> Trade:
    entry_eff = entry_price * (1.0 + fee)
    exit_eff = exit_price * (1.0 - fee)
    pnl = (exit_eff / entry_eff - 1.0) * 100.0 if entry_eff else 0.0
    return Trade(
        entry_date=date_strs[entry_idx],
        exit_date=date_strs[exit_idx],
        entry_price=float(entry_price),
        exit_price=float(exit_price),
        pnl_pct=float(pnl),
        bars=int(exit_idx - entry_idx),
    )


def _extract_trades(
    held: np.ndarray,
    prev: np.ndarray,
    open_px: np.ndarray,
    close_px: np.ndarray,
    fee: float,
    date_strs: list[str],
) -> list[Trade]:
    trades: list[Trade] = []
    entry_idx: int | None = None
    for idx in np.flatnonzero(held != prev):
        idx = int(idx)
        if held[idx] > 0:
            entry_idx = idx
        elif entry_idx is not None:
            trades.append(_trade(entry_idx, idx, open_px[entry_idx], open_px[idx], fee, date_strs))
            entry_idx = None
    if entry_idx is not None and close_px.size:
        last = int(close_px.size - 1)
        trades.append(_trade(entry_idx, last, open_px[entry_idx], close_px[last], fee, date_strs))
    return trades


def _oos_return(df: pl.DataFrame, name: str, params: dict, fee: float, oos_split: float) -> float:
    n = df.height
    if n < 2:
        return 0.0
    split = int(n * float(oos_split))
    split = max(1, min(n - 1, split))
    sub = df.slice(split, n - split)
    target = signals(sub, name, params).to_numpy().astype(np.float64)
    open_px = _clean_prices(sub["open"])
    close_px = _clean_prices(sub["close"])
    equity, _, _ = _simulate(open_px, close_px, target, fee)
    return float(equity[-1] - 1.0) if equity.size else 0.0


def _periods_per_year(dates: list[str]) -> float:
    """Bars per calendar year from the real date span (daily equities ~252)."""
    try:
        from datetime import date

        d0 = date.fromisoformat(str(dates[0]))
        d1 = date.fromisoformat(str(dates[-1]))
        years = max((d1 - d0).days / 365.25, 1.0 / 365.25)
        return max(len(dates) / years, 1.0)
    except (ValueError, TypeError, IndexError):
        return 252.0


def run_backtest(
    df: pl.DataFrame,
    name: str,
    params: dict | None = None,
    *,
    symbol: str = "",
    cost_bps: float = 5.0,
    slippage_bps: float = 5.0,
    oos_split: float = 0.7,
    risk_free: float = 0.0,
) -> BacktestResult:
    """Run one strategy over one symbol and return equity, trades and metrics."""
    spec = get_strategy(name)
    merged = {**spec.default_params, **(params or {})}
    frame = _prepare(df)
    fee = (float(cost_bps) + float(slippage_bps)) / 10000.0

    if frame.height == 0:
        metrics = compute_metrics([], [], [], [])
        metrics["oos_return"] = 0.0
        metrics["is_return"] = 0.0
        return BacktestResult(symbol=symbol, strategy=name, params=merged, metrics=metrics)

    raw_close = frame["close"].to_numpy().astype(np.float64)
    valid = np.isfinite(raw_close) & (raw_close > 0)
    # Drop any prefix before the first real price instead of backfilling it
    # from the future (that would be look-ahead by construction).
    first = int(np.argmax(valid)) if valid.any() else 0
    if first > 0:
        frame = frame.slice(first)

    date_strs = frame["date"].dt.strftime("%Y-%m-%d").to_list()
    open_px = _clean_prices(frame["open"])
    close_px = _clean_prices(frame["close"])
    target = signals(frame, name, merged).to_numpy().astype(np.float64)

    equity, held, prev = _simulate(open_px, close_px, target, fee)
    benchmark = close_px / close_px[0]
    trades = _extract_trades(held, prev, open_px, close_px, fee, date_strs)
    daily_returns = equity[1:] / equity[:-1] - 1.0 if equity.size > 1 else np.array([], dtype=np.float64)

    metrics = compute_metrics(
        daily_returns,
        equity,
        trades,
        benchmark,
        risk_free=risk_free,
        periods_per_year=_periods_per_year(date_strs),
        held=held,
    )
    metrics["oos_return"] = _oos_return(frame, name, merged, fee, oos_split)
    split = (
        min(max(int(equity.size * oos_split), 1), equity.size - 1)
        if equity.size > 1
        else 0
    )
    metrics["is_return"] = float(equity[split] / equity[0] - 1.0) if split else 0.0

    return BacktestResult(
        symbol=symbol,
        strategy=name,
        params=merged,
        start=date_strs[0],
        end=date_strs[-1],
        dates=list(date_strs),
        equity=[float(v) for v in equity],
        benchmark=[float(v) for v in benchmark],
        trades=trades,
        metrics=metrics,
    )
