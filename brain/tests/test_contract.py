"""Contract tests for small, pure pieces of the Reelix brain.

These guard the shapes the rest of the pipeline (and the Rust renderer) relies
on: percentage formatting, finance script construction from a backtest result,
topic routing, caption line splitting and the bars3d visual round-trip.
"""

from __future__ import annotations

import types

import pytest

from reelix_brain.assets import _split_caption_lines
from reelix_brain.plan import detect_kind, detect_strategy
from reelix_brain.script import STRATEGY_LABELS, _fmt_pct, build_finance_script
from reelix_brain.storyboard import build_storyboard, estimate_seconds

# --------------------------------------------------------------------------- #
# script
# --------------------------------------------------------------------------- #


def test_fmt_pct_huge_value_is_compact():
    out = _fmt_pct(437.6)
    assert "k%" in out
    assert out == "43.8k%"


def test_fmt_pct_nan_is_na():
    assert _fmt_pct(float("nan")) == "n/a"


def test_fmt_pct_small_value_is_plain():
    assert _fmt_pct(0.1234) == "12.3%"
    assert _fmt_pct(0.0) == "0.0%"
    assert _fmt_pct(-0.05) == "-5.0%"


def test_strategy_labels():
    assert STRATEGY_LABELS["sma_cross"] == "SMA crossover"


def make_fake_result(**overrides) -> types.SimpleNamespace:
    """A duck-typed stand-in for finance.BacktestResult."""
    metrics = {
        "total_return": 0.42,
        "cagr": 0.11,
        "sharpe": 1.4,
        "max_drawdown": -0.23,
        "win_rate": 0.55,
        "trades": 17,
        "benchmark_return": 0.30,
        "is_return": 0.08,
        "oos_return": 0.05,
    }
    metrics.update(overrides.pop("metrics", {}))
    fields = {
        "metrics": metrics,
        "symbol": "SPY.US",
        "strategy": "sma_cross",
        "equity": [1.0, 1.1, 1.2],
        "benchmark": [1.0, 1.05, 1.3],
        "trades": [],
    }
    fields.update(overrides)
    return types.SimpleNamespace(**fields)


def test_finance_script_empty_benchmark_does_not_crash():
    result = make_fake_result(benchmark=[])
    script = build_finance_script(result, "SPY in sample")
    assert script["title"] == "SPY in sample"
    assert script["beats"], "script should still have beats"


def test_finance_script_in_sample_card_uses_is_return():
    result = make_fake_result(
        metrics={"is_return": 0.123, "total_return": 0.42}, benchmark=[]
    )
    script = build_finance_script(result, "t")
    cards = next(b for b in script["beats"] if b["visual"]["kind"] == "cards")[
        "visual"
    ]["cards"]
    in_sample = next(c for c in cards if c["title"] == "In sample")
    assert in_sample["body"] == _fmt_pct(0.123)
    # It must come from is_return, not from a recomputed split of the total.
    assert in_sample["body"] != _fmt_pct(0.42)


def test_finance_script_kicker_uses_strategy_label():
    script = build_finance_script(make_fake_result(), "t")
    assert script["kicker"] == "SPY.US · SMA crossover"


# --------------------------------------------------------------------------- #
# plan
# --------------------------------------------------------------------------- #


def test_detect_kind_marketing_is_not_finance():
    assert detect_kind("marketing psychology", "auto") != "finance"


def test_detect_kind_stock_market_is_finance():
    assert detect_kind("stock market crash", "auto") == "finance"


@pytest.mark.parametrize(
    ("topic", "expected"),
    [
        ("portfolio diversity", "sma_cross"),
        ("smart beta", "sma_cross"),
        ("RSI mean reversion", "rsi_reversion"),
    ],
)
def test_detect_strategy(topic, expected):
    assert detect_strategy(topic) == expected


# --------------------------------------------------------------------------- #
# assets
# --------------------------------------------------------------------------- #


def make_words(texts: list[str], step: float = 0.3) -> list[dict]:
    return [
        {"text": text, "start": i * step, "end": (i + 1) * step}
        for i, text in enumerate(texts)
    ]


def test_split_caption_lines_max_words_and_joined_text():
    words = make_words([f"w{i}" for i in range(10)])
    lines = _split_caption_lines(words)
    assert [len(line["words"]) for line in lines] == [7, 3]
    for line in lines:
        assert len(line["words"]) <= 7
        assert line["text"] == " ".join(w["text"] for w in line["words"])


def test_split_caption_lines_monotonic_and_punctuation_breaks():
    words = make_words(
        ["one", "two", "three.", "four", "five", "six", "seven", "eight!"]
    )
    lines = _split_caption_lines(words)
    starts = [line["start"] for line in lines]
    ends = [line["end"] for line in lines]
    assert starts == sorted(starts)
    assert ends == sorted(ends)
    for previous, current in zip(lines, lines[1:]):
        assert current["start"] >= previous["end"]
    for line in lines:
        assert line["start"] <= line["end"]
        assert len(line["words"]) <= 7
        assert line["text"] == " ".join(w["text"] for w in line["words"])
    # Punctuation closes a line: the period ends line 1, the bang the last.
    assert lines[0]["words"][-1]["text"] == "three."
    assert len(lines) == 2
    assert lines[-1]["words"][-1]["text"] == "eight!"


def test_split_caption_lines_empty():
    assert _split_caption_lines([]) == []


# --------------------------------------------------------------------------- #
# storyboard
# --------------------------------------------------------------------------- #


def test_estimate_seconds_positive():
    assert estimate_seconds("") > 0
    assert estimate_seconds("hello world") > 0


def test_build_storyboard_small_script_contiguous_and_keeps_bars3d():
    script = {
        "kicker": "TEST.US · SMA crossover",
        "hook": "A quick hook.",
        "beats": [
            {
                "text": "Two bars compare compounding.",
                "visual": {
                    "kind": "bars3d",
                    "title": "Yearly compounding",
                    "values": [11.5, 7.25],
                    "labels": ["Strategy", "Buy & hold"],
                    "unit": "%",
                },
            }
        ],
        "payoff": "That is the honest number.",
        "disclaimer": "Not financial advice.",
    }
    sb = build_storyboard(script)
    prev_end = 0.0
    for scene in sb["scenes"]:
        assert scene["start"] == prev_end
        prev_end = scene["end"]
    (bars,) = [s for s in sb["scenes"] if s["kind"] == "bars3d"]
    assert bars["values"] == [11.5, 7.25]
    assert bars["labels"] == ["Strategy", "Buy & hold"]
    assert bars["unit"] == "%"
