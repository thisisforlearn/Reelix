"""Contract tests for small, pure pieces of the Reelix brain.

These guard the shapes the rest of the pipeline (and the Rust renderer) relies
on: percentage formatting, finance script construction from a backtest result,
topic routing, caption line splitting and the bars3d visual round-trip.
"""

from __future__ import annotations

import types

import pytest

from reelix_brain.assets import _split_caption_lines
from reelix_brain.finance.strategies import STRATEGIES
from reelix_brain.plan import detect_kind, detect_strategy
from reelix_brain.script import STRATEGY_LABELS, _fmt_pct, build_finance_script
from reelix_brain.storyboard import TRANSITIONS, build_storyboard, estimate_seconds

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
    assert isinstance(script["title"], str) and script["title"]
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


# --------------------------------------------------------------------------- #
# script: _fmt_pct boundaries and strategy labels
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (9.99, "999.0%"),  # 999% - still plain, just under the separator
        (10.0, "1,000%"),  # exactly 1000% - thousands separator kicks in
        (100.0, "10.0k%"),  # exactly 10k%
        (1e4, "1.00M%"),  # exactly 1M%
    ],
)
def test_fmt_pct_boundaries(value, expected):
    assert _fmt_pct(value) == expected


def test_fmt_pct_negative_boundaries():
    assert _fmt_pct(-0.5) == "-50.0%"
    assert _fmt_pct(-10.0) == "-1,000%"
    assert _fmt_pct(-1e4) == "-1.00M%"


def test_fmt_pct_inf_is_na():
    # NaN and +/-inf are not showable numbers
    assert _fmt_pct(float("inf")) == "n/a"
    assert _fmt_pct(float("-inf")) == "n/a"
    assert _fmt_pct(float("nan")) == "n/a"


def test_strategy_labels_cover_every_strategy():
    assert set(STRATEGY_LABELS) == set(STRATEGIES)
    for label in STRATEGY_LABELS.values():
        assert label and label.strip()


# --------------------------------------------------------------------------- #
# plan: more routing cases
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("topic", "expected"),
    [
        ("ema", "ema_cross"),
        ("breakout", "breakout"),
        ("momentum", "momentum"),
    ],
)
def test_detect_strategy_more(topic, expected):
    assert detect_strategy(topic) == expected


def test_detect_kind_bond_market_is_finance():
    assert detect_kind("bond market", "auto") == "finance"


# --------------------------------------------------------------------------- #
# assets: caption edge cases
# --------------------------------------------------------------------------- #


def test_split_caption_lines_punctuation_ends_a_line():
    words = make_words(["Hello,", "world", "again.", "More", "text!", "tail"])
    lines = _split_caption_lines(words)
    assert [line["text"] for line in lines] == [
        "Hello,",
        "world again.",
        "More text!",
        "tail",
    ]


def test_split_caption_lines_one_huge_word():
    huge = "supercalifragilisticexpialidocious" * 20
    (line,) = _split_caption_lines(make_words([huge]))
    assert line["text"] == huge
    assert len(line["words"]) == 1
    assert line["start"] == 0.0
    assert line["end"] == 0.3


def test_split_caption_lines_empty_and_single_punctuated_word():
    assert _split_caption_lines([]) == []
    (line,) = _split_caption_lines(make_words(["done."]))
    assert line["text"] == "done."
    assert line["start"] == 0.0
    assert line["end"] == 0.3


# --------------------------------------------------------------------------- #
# storyboard: transition mapping per kind
# --------------------------------------------------------------------------- #


def test_storyboard_transition_exactly_per_kind():
    script = {
        "hook": "A hook.",
        "beats": [
            {"text": "A chart.", "visual": {"kind": "chart", "series": [1.0]}},
            {"text": "Bars.", "visual": {"kind": "bars3d", "values": [1.0, 2.0]}},
            {"text": "Stats.", "visual": {"kind": "stats", "items": []}},
            {"text": "Cards.", "visual": {"kind": "cards", "cards": []}},
            {"text": "Globe.", "visual": {"kind": "globe", "points": []}},
            {"text": "A quote.", "visual": {"kind": "quote"}},
        ],
        "payoff": "Done.",
    }
    sb = build_storyboard(script)
    kinds = [scene["kind"] for scene in sb["scenes"]]
    assert kinds == [
        "hook",
        "chart",
        "bars3d",
        "stats",
        "cards",
        "globe",
        "quote",
        "outro",
    ]
    # Every kind has an entry and every scene uses exactly that entry.
    assert set(kinds) == set(TRANSITIONS)
    for scene in sb["scenes"]:
        assert scene["transition_in"] == TRANSITIONS[scene["kind"]]


def test_storyboard_unknown_visual_kind_falls_back_to_quote_fade():
    script = {
        "hook": "A hook.",
        "beats": [{"text": "Mystery.", "visual": {"kind": "mystery"}}],
        "payoff": "",
    }
    sb = build_storyboard(script)
    assert [scene["kind"] for scene in sb["scenes"]] == ["hook", "quote"]
    assert sb["scenes"][-1]["transition_in"] == "fade"
