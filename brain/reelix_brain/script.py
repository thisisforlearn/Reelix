"""Script writing.

Finance scripts are data-driven: every number comes from the backtest result,
never from a language model. Essay/facts scripts can be written by the local
LLM (llama.cpp server) or taken verbatim from a user script file.
"""

from __future__ import annotations

from typing import Any


def _fmt_pct(x: float, digits: int = 1) -> str:
    v = x * 100
    if not v == v:  # NaN
        return "n/a"
    if abs(v) >= 10_000:
        return f"{v / 1000:,.1f}k%"
    if abs(v) >= 1_000:
        return f"{v:,.0f}%"
    return f"{v:.{digits}f}%"


def _fmt_money(x: float) -> str:
    return f"${x:,.0f}"


STRATEGY_LABELS = {
    "sma_cross": "SMA crossover",
    "ema_cross": "EMA crossover",
    "rsi_reversion": "RSI mean reversion",
    "momentum": "momentum",
    "breakout": "breakout",
}


def build_finance_script(result: Any, topic: str) -> dict:
    """Turn a BacktestResult into a hook / beats / payoff script."""
    m = result.metrics
    ret = m["total_return"]
    dd = m["max_drawdown"]
    sharpe = m["sharpe"]
    trades = int(m["trades"])
    symbol = result.symbol
    raw_strategy = result.strategy or "strategy"
    strategy = STRATEGY_LABELS.get(raw_strategy, raw_strategy.replace("_", " "))

    equity = result.equity or [1.0]
    split = max(1, min(len(equity) - 1, int(len(equity) * 0.7))) if len(equity) > 1 else 0
    is_ret = equity[split] / equity[0] - 1.0 if split else ret

    bench_total = m["benchmark_return"]
    bench = result.benchmark
    bench_final = bench[-1] if bench else 1.0 + bench_total
    years = max(len(bench) / 252.0, 1.0)
    bench_cagr = bench_final ** (1.0 / years) - 1.0
    bench_cagr = max(-0.99, min(bench_cagr, 10.0))
    final_value = 10000 * (1 + ret)
    bench_value = 10000 * (1 + bench_total)

    hook = (
        f"{strategy.title()} on {symbol}: {_fmt_pct(ret)} total return, "
        f"but a {_fmt_pct(abs(dd))} drawdown."
    )

    beats = [
        {
            "text": f"$10,000 became {_fmt_money(final_value)}. Buy and hold would have made {_fmt_money(bench_value)}.",
            "visual": {
                "kind": "chart",
                "title": "Equity curve",
                "series": [round(v, 4) for v in result.equity],
                "baseline": 1.0,
            },
        },
        {
            "text": f"It compounded at {_fmt_pct(m['cagr'])} a year, against {_fmt_pct(bench_cagr)} for buy and hold.",
            "visual": {
                "kind": "bars3d",
                "title": "Yearly compounding",
                "values": [round(m["cagr"] * 100, 2), round(bench_cagr * 100, 2)],
                "labels": ["Strategy", "Buy & hold"],
                "unit": "%",
            },
        },
        {
            "text": f"Sharpe {sharpe:.2f}, win rate {_fmt_pct(m['win_rate'])}, worst drawdown {_fmt_pct(abs(dd))}.",
            "visual": {
                "kind": "stats",
                "title": "The honest numbers",
                "items": [
                    {"label": "Sharpe", "value": f"{sharpe:.2f}", "tone": "good" if sharpe > 1 else "warn"},
                    {"label": "Win rate", "value": _fmt_pct(m["win_rate"]), "tone": "neutral"},
                    {"label": "Max drawdown", "value": _fmt_pct(abs(dd)), "tone": "bad" if dd < -0.2 else "warn"},
                    {"label": "Trades", "value": str(trades), "tone": "neutral"},
                ],
            },
        },
        {
            "text": f"In sample it returned {_fmt_pct(is_ret)}; out of sample, {_fmt_pct(m.get('oos_return', 0.0))}.",
            "visual": {
                "kind": "cards",
                "title": "In vs out of sample",
                "cards": [
                    {"title": "In sample", "body": _fmt_pct(is_ret), "accent": "cyan"},
                    {"title": "Out of sample", "body": _fmt_pct(m.get("oos_return", 0.0)), "accent": "amber"},
                ],
            },
        },
    ]

    payoff = "That is why I show the drawdown, not just the return."
    return {
        "title": topic,
        "kicker": f"{symbol} · {strategy}",
        "hook": hook,
        "beats": beats,
        "payoff": payoff,
        "disclaimer": "Not financial advice.",
        "full_text": " ".join([hook, *[str(b["text"]) for b in beats], payoff]),
    }


def build_text_script(text: str, title: str = "") -> dict:
    """Use a user-provided script verbatim, split into sentences."""
    import re

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]
    if not sentences:
        sentences = [text.strip()]
    hook = sentences[0]
    beats = [{"text": s, "visual": {"kind": "quote"}} for s in sentences[1:-1]]
    payoff = sentences[-1] if len(sentences) > 1 else ""
    return {
        "title": title or hook[:60],
        "kicker": "",
        "hook": hook,
        "beats": beats,
        "payoff": payoff,
        "disclaimer": "",
        "full_text": text,
    }


def build_essay_script(topic: str, llm) -> dict:
    """Ask the local LLM for a tight Shorts script as JSON."""
    prompt = (
        "You are writing a 35-second YouTube Short. Return ONLY JSON with keys "
        "hook, beats (array of {text, visual_kind}) and payoff. No markdown.\n"
        f"Topic: {topic}"
    )
    raw = llm.complete(prompt, max_tokens=1500)
    data = llm.parse_json(raw)
    beats = [
        {"text": b["text"], "visual": {"kind": b.get("visual_kind", "quote")}}
        for b in data.get("beats", [])
    ]
    hook = data.get("hook", topic)
    payoff = data.get("payoff", "")
    return {
        "title": topic,
        "kicker": "",
        "hook": hook,
        "beats": beats,
        "payoff": payoff,
        "disclaimer": "",
        "full_text": " ".join([hook, *[str(b["text"]) for b in beats], payoff]),
    }
