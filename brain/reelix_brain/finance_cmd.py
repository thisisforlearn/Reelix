"""Standalone finance summary used by `reelix`-level tooling and tests."""

from __future__ import annotations

from pathlib import Path

from .config import data_dir, load_config
from .plan import detect_strategy


def finance_summary(project: Path, topic: str) -> dict:
    from .finance import get_strategy, load_symbol, pick_symbol, run_backtest

    cfg = load_config(project)
    root = data_dir(cfg)
    symbol = pick_symbol(topic or "AAPL", root=root)
    frame = load_symbol(symbol, root=root)
    strategy = detect_strategy(topic)
    spec = get_strategy(strategy)
    result = run_backtest(
        frame,
        strategy,
        dict(spec.default_params),
        symbol=symbol,
        risk_free=float(cfg.get("finance", {}).get("risk_free", 0.0)),
    )
    return {
        "symbol": symbol,
        "strategy": strategy,
        "params": result.params,
        "start": result.start,
        "end": result.end,
        "metrics": result.metrics,
    }
