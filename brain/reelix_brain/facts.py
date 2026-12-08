"""LLM-ready fact sheets for Reelix finance videos.

``build_facts`` flattens a :class:`~reelix_brain.finance.BacktestResult` into a
small, JSON-safe dict; ``facts_to_text`` renders that dict as one compact fact
per line for a prompt.  Everything is derived defensively: empty or single-row
series, NaN/inf inputs and mismatched dates never leak a non-finite float, and
every number is rounded to 6 decimals.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

__all__ = ["build_facts", "facts_to_text"]


# --------------------------------------------------------------------------- #
# small numeric guards
# --------------------------------------------------------------------------- #


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _round(value: Any) -> float:
    number = round(_finite(value), 6)
    return 0.0 if number == 0 else number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(value, high))


def _series(values: Any) -> list[float]:
    """Coerce a list-like into finite floats (bad points become 0.0)."""
    if values is None:
        return []
    try:
        items = list(values)
    except TypeError:
        return []
    out: list[float] = []
    for value in items:
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = 0.0
        out.append(number if math.isfinite(number) else 0.0)
    return out


def _metric(metrics: Any, key: str) -> float | None:
    if not isinstance(metrics, dict) or key not in metrics:
        return None
    try:
        number = float(metrics[key])
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _pick(metric: float | None, fallback: float | None, default: float = 0.0) -> float:
    if metric is not None:
        return metric
    if fallback is not None:
        return fallback
    return default


# --------------------------------------------------------------------------- #
# dates, returns, risk
# --------------------------------------------------------------------------- #


def _as_date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if value is None:
        return None
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _date_str(dates: list[dt.date | None], index: int | None) -> str:
    if index is None or not 0 <= index < len(dates):
        return ""
    day = dates[index]
    return day.isoformat() if day is not None else ""


def _years(dates: list[dt.date | None], start: str, end: str) -> float:
    first, last = _as_date(start), _as_date(end)
    valid = [day for day in dates if day is not None]
    if first is None and valid:
        first = valid[0]
    if last is None and valid:
        last = valid[-1]
    if first is None or last is None:
        return 0.0
    days = (last - first).days
    return days / 365.25 if days > 0 else 0.0


def _series_return(series: list[float]) -> float | None:
    if len(series) < 2 or series[0] <= 0:
        return None
    return series[-1] / series[0] - 1.0


def _returns(series: list[float]) -> list[float]:
    out: list[float] = []
    for previous, current in zip(series, series[1:]):
        if previous <= 0:
            out.append(0.0)
            continue
        value = current / previous - 1.0
        out.append(value if math.isfinite(value) else 0.0)
    return out


def _cagr(total_return: float, years: float) -> float:
    if years <= 0:
        return 0.0
    growth = 1.0 + total_return
    if growth <= 0:
        return -1.0
    try:
        value = growth ** (1.0 / years) - 1.0
    except (OverflowError, ValueError):
        return 0.0
    return value if math.isfinite(value) else 0.0


def _periods_per_year(n: int, years: float) -> float:
    if n > 1 and years > 0:
        return max((n - 1) / years, 1.0)
    return 252.0


def _sharpe(returns: list[float], periods: float) -> float:
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    std = math.sqrt(variance)
    if std <= 0:
        return 0.0
    value = mean / std * math.sqrt(periods)
    return value if math.isfinite(value) else 0.0


def _sortino(returns: list[float], periods: float) -> float:
    if len(returns) < 2:
        return 0.0
    mean = sum(returns) / len(returns)
    downside = math.sqrt(sum(min(r, 0.0) ** 2 for r in returns) / len(returns))
    if downside > 0:
        value = mean / downside * math.sqrt(periods)
        return value if math.isfinite(value) else 0.0
    return 99.0 if mean > 0 else 0.0


def _drawdown(equity: list[float]) -> tuple[float, int | None, int | None]:
    """Worst peak-to-trough drop plus the indices of peak and trough."""
    if not equity:
        return 0.0, None, None
    peak = equity[0]
    peak_index = 0
    worst = 0.0
    start_index: int | None = None
    end_index: int | None = None
    for index, value in enumerate(equity):
        if value > peak:
            peak = value
            peak_index = index
        drop = value / peak - 1.0 if peak > 0 else 0.0
        if drop < worst:
            worst = drop
            start_index = peak_index
            end_index = index
    return worst, start_index, end_index


def _year_return(last: float, base: float) -> float:
    if base <= 0:
        return 0.0
    value = last / base - 1.0
    return value if math.isfinite(value) else 0.0


def _yearly_returns(
    dates: list[dt.date | None], equity: list[float]
) -> list[tuple[str, float]]:
    pairs = [(day, value) for day, value in zip(dates, equity) if day is not None]
    if len(pairs) < 2:
        return []
    out: list[tuple[str, float]] = []
    year: int | None = None
    base = 1.0
    last = 1.0
    for day, value in pairs:
        if year is None:
            year = day.year
            base = value
        elif day.year != year:
            out.append((str(year), _year_return(last, base)))
            year = day.year
            base = last
        last = value
    if year is not None:
        out.append((str(year), _year_return(last, base)))
    return out


def _win_rate(trades: list[Any]) -> float:
    pnls = [_finite(getattr(trade, "pnl_pct", 0.0)) for trade in trades]
    if not pnls:
        return 0.0
    return sum(1 for pnl in pnls if pnl > 0) / len(pnls)


def _exposure(trades: list[Any], bars: int) -> float:
    if bars <= 0 or not trades:
        return 0.0
    held = sum(max(_finite(getattr(trade, "bars", 0)), 0.0) for trade in trades)
    return min(1.0, held / bars)


def _is_return(equity: list[float]) -> float:
    """Mirror the backtester's 70/30 in-sample split when metrics are absent."""
    if len(equity) < 2 or equity[0] <= 0:
        return 0.0
    split = min(max(int(len(equity) * 0.7), 1), len(equity) - 1)
    return equity[split] / equity[0] - 1.0


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #


def _plain(value: Any) -> Any:
    """Best-effort conversion to JSON-native values (params, labels...)."""
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else 0.0
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _plain(item())
        except (TypeError, ValueError):
            pass
    return str(value)


def build_facts(result: Any) -> dict:
    """Flatten a BacktestResult into a compact, JSON-safe fact sheet."""
    metrics = getattr(result, "metrics", None)
    equity = _series(getattr(result, "equity", None))
    benchmark = _series(getattr(result, "benchmark", None))
    trade_list = list(getattr(result, "trades", None) or [])
    dates = [_as_date(day) for day in (getattr(result, "dates", None) or [])]

    start = str(getattr(result, "start", "") or "")
    end = str(getattr(result, "end", "") or "")
    if not start and dates:
        start = _date_str(dates, 0)
    if not end and dates:
        end = _date_str(dates, len(dates) - 1)

    years = _years(dates, start, end)
    total_return = _pick(_metric(metrics, "total_return"), _series_return(equity))
    cagr = _clamp(_pick(_metric(metrics, "cagr"), _cagr(total_return, years)), -1.0, 10.0)
    bench_total = _pick(_metric(metrics, "benchmark_return"), _series_return(benchmark))
    bench_cagr = _clamp(_cagr(bench_total, years), -0.99, 10.0)
    excess_cagr = cagr - bench_cagr

    returns = _returns(equity)
    periods = _periods_per_year(len(equity), years)
    sharpe = _pick(_metric(metrics, "sharpe"), _sharpe(returns, periods))
    sortino = _pick(_metric(metrics, "sortino"), _sortino(returns, periods))

    drawdown, peak_index, trough_index = _drawdown(equity)
    max_drawdown = drawdown if equity else _pick(_metric(metrics, "max_drawdown"), 0.0)
    max_drawdown = min(max_drawdown, 0.0)

    yearly = _yearly_returns(dates, equity)
    if yearly:
        best_label, best_return = max(yearly, key=lambda item: item[1])
        worst_label, worst_return = min(yearly, key=lambda item: item[1])
    else:
        best_label, best_return = "", 0.0
        worst_label, worst_return = "", 0.0

    trade_count = max(
        0, int(round(_pick(_metric(metrics, "trades"), float(len(trade_list)))))
    )
    win_rate = _clamp(_pick(_metric(metrics, "win_rate"), _win_rate(trade_list)), 0.0, 1.0)
    exposure = _clamp(
        _pick(
            _metric(metrics, "exposure"),
            _exposure(trade_list, max(0, len(equity) - 1)),
        ),
        0.0,
        1.0,
    )
    oos_return = _pick(_metric(metrics, "oos_return"), 0.0)
    is_return = _pick(_metric(metrics, "is_return"), _is_return(equity))

    return {
        "symbol": str(getattr(result, "symbol", "") or ""),
        "strategy": str(getattr(result, "strategy", "") or ""),
        "params": _plain(dict(getattr(result, "params", None) or {})),
        "start": start,
        "end": end,
        "years": _round(years),
        "total_return": _round(total_return),
        "cagr": _round(cagr),
        "bench_total_return": _round(bench_total),
        "bench_cagr": _round(bench_cagr),
        "excess_cagr": _round(excess_cagr),
        "sharpe": _round(sharpe),
        "sortino": _round(sortino),
        "max_drawdown": _round(max_drawdown),
        "dd_start": _date_str(dates, peak_index),
        "dd_end": _date_str(dates, trough_index),
        "best_year": {"label": best_label, "return": _round(best_return)},
        "worst_year": {"label": worst_label, "return": _round(worst_return)},
        "trades": trade_count,
        "win_rate": _round(win_rate),
        "exposure": _round(exposure),
        "oos_return": _round(oos_return),
        "is_return": _round(is_return),
        "final_10k": _round(10000.0 * (1.0 + total_return)),
        "bench_10k": _round(10000.0 * (1.0 + bench_total)),
    }


def _pct(value: Any, digits: int = 1, signed: bool = False) -> str:
    number = _finite(value) * 100.0
    sign = "+" if signed and number > 0 else ""
    return f"{sign}{number:.{digits}f}%"


def _money(value: Any) -> str:
    return f"${_finite(value):,.0f}"


def facts_to_text(facts: dict) -> str:
    """Render a fact sheet as one compact line per fact for an LLM prompt."""
    best = facts.get("best_year")
    best = best if isinstance(best, dict) else {}
    worst = facts.get("worst_year")
    worst = worst if isinstance(worst, dict) else {}
    dd_start = str(facts.get("dd_start") or "")
    dd_end = str(facts.get("dd_end") or "")
    drawdown = f"Max drawdown: {_pct(facts.get('max_drawdown'))}"
    if dd_start or dd_end:
        drawdown += f" ({dd_start or '?'} to {dd_end or '?'})"

    lines = [
        f"{facts.get('symbol') or '-'} · {facts.get('strategy') or '-'}",
        (
            f"Period: {facts.get('start') or '?'} to {facts.get('end') or '?'} "
            f"({_finite(facts.get('years')):.2f} years)"
        ),
        (
            f"Total return: {_pct(facts.get('total_return'))} | "
            f"CAGR: {_pct(facts.get('cagr'), 2)}"
        ),
        (
            f"Buy & hold: {_pct(facts.get('bench_total_return'))} | "
            f"CAGR: {_pct(facts.get('bench_cagr'), 2)}"
        ),
        f"Excess CAGR: {_pct(facts.get('excess_cagr'), 2, signed=True)}",
        (
            f"Sharpe: {_finite(facts.get('sharpe')):.2f} | "
            f"Sortino: {_finite(facts.get('sortino')):.2f}"
        ),
        drawdown,
        f"Best year: {best.get('label') or '-'} {_pct(best.get('return'), signed=True)}",
        f"Worst year: {worst.get('label') or '-'} {_pct(worst.get('return'), signed=True)}",
        (
            f"Trades: {int(_finite(facts.get('trades')))} | "
            f"Win rate: {_pct(facts.get('win_rate'))} | "
            f"Exposure: {_pct(facts.get('exposure'))}"
        ),
        (
            f"In sample: {_pct(facts.get('is_return'))} | "
            f"Out of sample: {_pct(facts.get('oos_return'))}"
        ),
        (
            f"$10,000 became {_money(facts.get('final_10k'))} | "
            f"Buy & hold: {_money(facts.get('bench_10k'))}"
        ),
    ]
    params = facts.get("params")
    if isinstance(params, dict) and params:
        lines.append("Params: " + ", ".join(f"{key}={value}" for key, value in params.items()))
    return "\n".join(lines)
