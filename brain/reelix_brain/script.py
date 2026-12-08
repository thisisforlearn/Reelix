"""Script writing.

Finance scripts are data-driven: every number comes from the backtest result,
never from a language model. Essay/facts scripts can be written by the local
LLM (llama.cpp server) or taken verbatim from a user script file.
"""

from __future__ import annotations

import sys
from typing import Any, cast


def _fmt_pct(x: float, digits: int = 1) -> str:
    v = x * 100
    # NaN and +/-inf are not showable numbers
    if not (v == v and abs(v) < float("inf")):
        return "n/a"
    if abs(v) >= 1_000_000:
        return f"{v / 1_000_000:.2f}M%"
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


def build_finance_script(result: Any, topic: str, llm: Any = None) -> dict:
    """LLM narration grounded in code-computed facts, with a template fallback.

    The model writes the words; every number it may use comes from the facts
    sheet and is checked by ``narrate.validate``. Visual payloads (chart data,
    bar values, stats) are always filled from the backtest, never by the model.
    """
    from .facts import build_facts
    from .llm import LlmUnavailable
    from .narrate import NarrationError, fallback_script, write_script

    facts = build_facts(result)
    script: dict | None = None
    if llm is not None:
        try:
            script = write_script(facts, llm, style="finance")
        except (NarrationError, LlmUnavailable) as exc:
            print(f"[brain] narration fallback: {exc}", file=sys.stderr)
    if script is None:
        script = fallback_script(facts)
    beats = script.setdefault("beats", [])
    if len(beats) < 4 and not any(
        (b.get("visual") or {}).get("kind") == "stats" for b in beats
    ):
        # keep the Short in the 20-25 s window with a real data beat
        beats.append(
            {
                "text": (
                    f"Sharpe {facts.get('sharpe', 0):.2f}, win rate "
                    f"{_fmt_pct(facts.get('win_rate', 0))}, worst drawdown "
                    f"{_fmt_pct(abs(facts.get('max_drawdown', 0)))}."
                ),
                "visual": {"kind": "stats"},
            }
        )
    if len(beats) < 4:
        # one more honest beat so the Short lands in the 20-25 s window
        beats.append(
            {
                "text": "Past returns do not predict the next trade.",
                "visual": {"kind": "quote"},
            }
        )
    script = _attach_visuals(script, result, facts)
    if not script.get("title"):
        script["title"] = topic
    return script


def _downsample(series: list[float], n: int = 180) -> list[float]:
    if len(series) <= n:
        return [float(v) for v in series]
    step = (len(series) - 1) / (n - 1)
    return [float(series[int(round(i * step))]) for i in range(n)]


def _attach_visuals(script: dict, result: Any, facts: dict) -> dict:
    """Fill each beat's visual payload from the backtest data."""
    dates = list(getattr(result, "dates", []) or [])
    equity = _downsample(list(getattr(result, "equity", []) or [1.0]))
    full = max(1, len(getattr(result, "equity", []) or [1]))

    def index_of(label: Any) -> int | None:
        try:
            return dates.index(str(label))
        except (ValueError, AttributeError):
            return None

    annotations = []
    peak = index_of(facts.get("dd_start"))
    trough = index_of(facts.get("dd_end"))
    if peak is not None and trough is not None and trough > peak:
        annotations.append(
            {
                "start": int(peak / full * len(equity)),
                "end": int(trough / full * len(equity)),
                "label": "max drawdown",
                "tone": "bad",
            }
        )

    # the equity chart is the core visual: guarantee one even if the model
    # (or the fallback) did not ask for it - without destroying another beat
    beats = script.get("beats") or []
    if beats and not any((b.get("visual") or {}).get("kind") == "chart" for b in beats):
        quote_idx = next(
            (
                i
                for i, b in enumerate(beats)
                if (b.get("visual") or {}).get("kind") == "quote"
            ),
            None,
        )
        if quote_idx is not None:
            beats[quote_idx]["visual"] = {"kind": "chart"}
        else:
            beats.insert(
                0,
                {
                    "text": "Here is the equity curve, start to finish.",
                    "visual": {"kind": "chart"},
                },
            )

    for beat in script.get("beats", []):
        visual = beat.get("visual")
        if not isinstance(visual, dict):
            visual = {"kind": "quote"}
            beat["visual"] = visual
        visual = cast("dict[str, Any]", visual)
        kind = visual.get("kind", "quote")
        if kind == "chart":
            visual.update(
                {
                    "title": "Equity curve",
                    "series": equity,
                    "baseline": 1.0,
                    "annotations": annotations,
                }
            )
        elif kind == "bars3d":
            visual.update(
                {
                    "title": "Yearly compounding",
                    "values": [
                        round(facts.get("cagr", 0.0) * 100, 2),
                        round(facts.get("bench_cagr", 0.0) * 100, 2),
                    ],
                    "labels": ["Strategy", "Buy & hold"],
                    "unit": "%",
                }
            )
        elif kind == "stats":
            visual.update(
                {
                    "title": "The honest numbers",
                    "items": [
                        {"label": "Sharpe", "value": f"{facts.get('sharpe', 0):.2f}", "tone": "good" if facts.get("sharpe", 0) > 1 else "warn"},
                        {"label": "Win rate", "value": _fmt_pct(facts.get("win_rate", 0)), "tone": "neutral"},
                        {"label": "Max drawdown", "value": _fmt_pct(abs(facts.get("max_drawdown", 0))), "tone": "bad"},
                        {"label": "Trades", "value": str(int(facts.get("trades", 0))), "tone": "neutral"},
                    ],
                }
            )
        elif kind == "cards":
            visual.update(
                {
                    "title": "In vs out of sample",
                    "cards": [
                        {"title": "In sample", "body": _fmt_pct(facts.get("is_return", 0)), "accent": "cyan"},
                        {"title": "Out of sample", "body": _fmt_pct(facts.get("oos_return", 0)), "accent": "amber"},
                    ],
                }
            )
        elif kind != "quote":
            # globe and anything the model invents: fall back to a quote card
            beat["visual"] = {"kind": "quote"}

    label = STRATEGY_LABELS.get(
        str(facts.get("strategy", "")), str(facts.get("strategy", ""))
    )
    script["kicker"] = f"{facts.get('symbol', '')} · {label}".strip(" ·")
    return script


def _template_finance_script(result: Any, topic: str) -> dict:
    """Deterministic data-rich template used when narration is unavailable."""
    m = result.metrics
    ret = m["total_return"]
    dd = m["max_drawdown"]
    sharpe = m["sharpe"]
    trades = int(m["trades"])
    symbol = result.symbol
    raw_strategy = result.strategy or "strategy"
    strategy = STRATEGY_LABELS.get(raw_strategy, raw_strategy.replace("_", " "))

    is_ret = float(m.get("is_return", ret))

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
