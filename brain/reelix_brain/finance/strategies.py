"""Trading strategies.

Every strategy turns OHLCV bars into a target position in ``{0, 1}``: long or
flat.  The single hard rule is **no look-ahead** - the value at bar *i* may only
use bars ``0..i``.  All windows below are trailing windows and every ``shift``
moves information *forward* (past -> present), never backward.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl


@dataclass(frozen=True)
class StrategySpec:
    name: str
    label: str
    default_params: dict


STRATEGIES: dict[str, StrategySpec] = {
    "sma_cross": StrategySpec(
        name="sma_cross",
        label="SMA crossover",
        default_params={"fast": 20, "slow": 50},
    ),
    "ema_cross": StrategySpec(
        name="ema_cross",
        label="EMA crossover",
        default_params={"fast": 12, "slow": 26},
    ),
    "rsi_reversion": StrategySpec(
        name="rsi_reversion",
        label="RSI mean reversion",
        default_params={"period": 14, "oversold": 30, "overbought": 70},
    ),
    "momentum": StrategySpec(
        name="momentum",
        label="Momentum",
        default_params={"lookback": 126},
    ),
    "breakout": StrategySpec(
        name="breakout",
        label="Donchian breakout",
        default_params={"entry": 20, "exit": 10},
    ),
}


def get_strategy(name: str) -> StrategySpec:
    try:
        return STRATEGIES[name]
    except KeyError:
        available = ", ".join(sorted(STRATEGIES))
        raise KeyError(f"unknown strategy {name!r}; available: {available}") from None


def _position(values: pl.Series) -> pl.Series:
    """Cast a boolean/state series to the 0/1 position series."""
    return values.cast(pl.Int8).fill_null(0).clip(0, 1).alias("position")


def _stateful(entry: pl.Series, exit_: pl.Series) -> pl.Series:
    """Hold 1 after *entry* until *exit*; fully vectorised forward fill."""
    enter = entry.fill_null(False).to_numpy().astype(bool)
    leave = exit_.fill_null(False).to_numpy().astype(bool)
    raw = np.where(enter, 1.0, np.where(leave, 0.0, np.nan))
    state = pl.Series("state", raw).fill_nan(None).forward_fill().fill_null(0.0)
    return state.cast(pl.Int8)


def _rsi(close: pl.Series, period: int) -> pl.Series:
    delta = close.diff()
    gain = delta.clip(lower_bound=0.0)
    loss = (-delta).clip(lower_bound=0.0)
    alpha = 1.0 / float(period)
    avg_gain = gain.ewm_mean(alpha=alpha, adjust=False, min_samples=period)
    avg_loss = loss.ewm_mean(alpha=alpha, adjust=False, min_samples=period)
    rs = avg_gain / avg_loss
    rsi = 100.0 - 100.0 / (1.0 + rs)
    return rsi.fill_nan(50.0).fill_null(50.0)


def signals(df: pl.DataFrame, name: str, params: dict | None = None) -> pl.Series:
    """Target position for each bar, decided with data up to that bar only."""
    spec = get_strategy(name)
    p = {**spec.default_params, **(params or {})}
    n = df.height
    if n == 0:
        return pl.Series("position", [], dtype=pl.Int8)

    close = df["close"].cast(pl.Float64)

    if name == "sma_cross":
        fast_w = max(1, int(p["fast"]))
        slow_w = max(1, int(p["slow"]))
        fast = close.rolling_mean(fast_w, min_samples=fast_w)
        slow = close.rolling_mean(slow_w, min_samples=slow_w)
        return _position(fast > slow)

    if name == "ema_cross":
        fast_w = max(1, int(p["fast"]))
        slow_w = max(1, int(p["slow"]))
        fast = close.ewm_mean(span=fast_w, adjust=False)
        slow = close.ewm_mean(span=slow_w, adjust=False)
        return _position(fast > slow)

    if name == "rsi_reversion":
        period = max(2, int(p["period"]))
        rsi = _rsi(close, period)
        return _position(_stateful(rsi < float(p["oversold"]), rsi > float(p["overbought"])))

    if name == "momentum":
        lookback = max(1, int(p["lookback"]))
        base = close.shift(lookback).to_numpy()
        now = close.to_numpy()
        with np.errstate(divide="ignore", invalid="ignore"):
            mom = np.where(base > 0, now / np.where(base > 0, base, 1.0) - 1.0, np.nan)
        return _position(pl.Series("mom", mom) > 0)

    if name == "breakout":
        entry_w = max(1, int(p["entry"]))
        exit_w = max(1, int(p["exit"]))
        high = df["high"].cast(pl.Float64)
        low = df["low"].cast(pl.Float64)
        upper = high.rolling_max(entry_w, min_samples=entry_w).shift(1)
        lower = low.rolling_min(exit_w, min_samples=exit_w).shift(1)
        return _position(_stateful(close > upper, close < lower))

    # get_strategy() already rejected unknown names.
    raise KeyError(f"unknown strategy {name!r}")
