"""Tests for the LLM fact sheet in ``reelix_brain.facts``."""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from reelix_brain.facts import build_facts, facts_to_text
from reelix_brain.finance import BacktestResult, Trade


def make_result(**overrides) -> BacktestResult:
    fields = {
        "symbol": "TEST.US",
        "strategy": "sma_cross",
        "params": {"fast": 10, "slow": 30},
        "start": "2020-01-01",
        "end": "2022-01-01",
        "dates": ["2020-01-01", "2020-06-01", "2021-01-01", "2021-06-01", "2022-01-01"],
        "equity": [1.0, 1.1, 1.5, 0.9, 1.2],
        "benchmark": [1.0, 1.05, 1.1, 1.0, 1.5],
        "trades": [
            Trade("2020-01-02", "2020-05-01", 10.0, 11.0, 10.0, 2),
            Trade("2021-01-04", "2021-05-03", 20.0, 19.0, -5.0, 1),
        ],
        "metrics": {},
    }
    fields.update(overrides)
    return BacktestResult(**fields)  # type: ignore


# --------------------------------------------------------------------------- #
# build_facts
# --------------------------------------------------------------------------- #


def test_build_facts_exact_from_series():
    facts = build_facts(make_result())

    assert facts["symbol"] == "TEST.US"
    assert facts["strategy"] == "sma_cross"
    assert facts["params"] == {"fast": 10, "slow": 30}
    assert facts["start"] == "2020-01-01"
    assert facts["end"] == "2022-01-01"

    # 2020-01-01 -> 2022-01-01 is 731 days (2020 is a leap year).
    assert facts["years"] == pytest.approx(731 / 365.25, abs=1e-6)

    # Equity 1.0 -> 1.2, benchmark 1.0 -> 1.5.
    assert facts["total_return"] == pytest.approx(0.2)
    assert facts["cagr"] == pytest.approx(0.095377, abs=1e-5)
    assert facts["bench_total_return"] == pytest.approx(0.5)
    assert facts["bench_cagr"] == pytest.approx(0.224575, abs=1e-5)
    assert facts["excess_cagr"] == pytest.approx(-0.129198, abs=1e-4)

    # Worst drawdown: peak 1.5 on 2021-01-01, trough 0.9 on 2021-06-01.
    assert facts["max_drawdown"] == pytest.approx(-0.4)
    assert facts["dd_start"] == "2021-01-01"
    assert facts["dd_end"] == "2021-06-01"

    # Yearly resampling: 2020 +10%, 2021 -18.18%, 2022 +33.33%.
    assert facts["best_year"]["label"] == "2022"
    assert facts["best_year"]["return"] == pytest.approx(0.333333, abs=1e-6)
    assert facts["worst_year"]["label"] == "2021"
    assert facts["worst_year"]["return"] == pytest.approx(-0.181818, abs=1e-6)

    assert facts["trades"] == 2
    assert facts["win_rate"] == pytest.approx(0.5)
    assert facts["exposure"] == pytest.approx(0.75)  # (2 + 1) held bars over 4 steps
    assert facts["is_return"] == pytest.approx(-0.1)  # equity[3] / equity[0] - 1
    assert facts["oos_return"] == 0.0

    assert facts["final_10k"] == pytest.approx(12000.0)
    assert facts["bench_10k"] == pytest.approx(15000.0)


def test_build_facts_prefers_metrics():
    metrics = {
        "total_return": 0.5,
        "cagr": 0.2,
        "sharpe": 1.5,
        "sortino": 2.0,
        "max_drawdown": -0.3,
        "win_rate": 0.6,
        "exposure": 0.4,
        "benchmark_return": 0.1,
        "oos_return": 0.05,
        "is_return": 0.3,
        "trades": 7,
    }
    facts = build_facts(make_result(metrics=metrics))

    assert facts["total_return"] == 0.5
    assert facts["cagr"] == 0.2
    assert facts["sharpe"] == 1.5
    assert facts["sortino"] == 2.0
    assert facts["win_rate"] == 0.6
    assert facts["exposure"] == 0.4
    assert facts["bench_total_return"] == 0.1
    assert facts["oos_return"] == 0.05
    assert facts["is_return"] == 0.3
    assert facts["trades"] == 7
    assert facts["final_10k"] == pytest.approx(15000.0)
    assert facts["bench_10k"] == pytest.approx(11000.0)

    # The drawdown value and its dates both come from the equity curve.
    assert facts["max_drawdown"] == pytest.approx(-0.4)
    assert (facts["dd_start"], facts["dd_end"]) == ("2021-01-01", "2021-06-01")


def test_bench_cagr_is_clamped():
    dates = ["2020-01-01", "2022-01-01"]

    high = build_facts(BacktestResult(dates=dates, equity=[1.0, 1.0], benchmark=[1.0, 1e12]))
    assert high["bench_cagr"] == 10.0

    low = build_facts(BacktestResult(dates=dates, equity=[1.0, 1.0], benchmark=[1.0, 0.0]))
    assert low["bench_cagr"] == -0.99


def test_build_facts_accepts_simple_namespace():
    result = SimpleNamespace(
        symbol="NS.US",
        strategy="momentum",
        params={"lookback": 60},
        start="2021-01-01",
        end="2022-01-01",
        dates=["2021-01-01", "2022-01-01"],
        equity=[1.0, 1.21],
        benchmark=[1.0, 1.1],
        trades=[],
        metrics={},
    )
    facts = build_facts(result)

    assert facts["symbol"] == "NS.US"
    assert facts["total_return"] == pytest.approx(0.21)
    assert facts["cagr"] == pytest.approx(0.21, abs=1e-3)  # 365 days ~ one year
    assert facts["trades"] == 0


# --------------------------------------------------------------------------- #
# robustness
# --------------------------------------------------------------------------- #


def test_empty_result_is_safe():
    facts = build_facts(BacktestResult())

    assert facts["symbol"] == ""
    assert facts["years"] == 0.0
    assert facts["total_return"] == 0.0
    assert facts["cagr"] == 0.0
    assert facts["bench_cagr"] == 0.0
    assert facts["excess_cagr"] == 0.0
    assert facts["max_drawdown"] == 0.0
    assert facts["dd_start"] == "" and facts["dd_end"] == ""
    assert facts["best_year"] == {"label": "", "return": 0.0}
    assert facts["worst_year"] == {"label": "", "return": 0.0}
    assert facts["trades"] == 0
    assert facts["final_10k"] == 10000.0
    assert facts["bench_10k"] == 10000.0

    json.dumps(facts, allow_nan=False)
    assert facts_to_text(facts)


def test_single_row_is_safe():
    result = BacktestResult(dates=["2020-01-01"], equity=[1.0], benchmark=[1.0])
    facts = build_facts(result)

    assert facts["years"] == 0.0
    assert facts["total_return"] == 0.0
    assert facts["cagr"] == 0.0
    assert facts["max_drawdown"] == 0.0
    assert facts["best_year"]["label"] == ""
    json.dumps(facts, allow_nan=False)


def test_dates_shorter_than_equity_is_safe():
    result = BacktestResult(dates=["2020-01-01"], equity=[1.0, 0.5, 0.8], benchmark=[1.0])
    facts = build_facts(result)

    # The trough has no matching date; the peak date is still reported.
    assert facts["max_drawdown"] == pytest.approx(-0.5)
    assert facts["dd_start"] == "2020-01-01"
    assert facts["dd_end"] == ""
    json.dumps(facts, allow_nan=False)


def test_bad_values_stay_finite_and_json_safe():
    result = BacktestResult(
        symbol=None,  # type: ignore
        strategy=None,  # type: ignore
        params={"nan": float("nan"), "ok": 1},
        dates=["2020-01-01", "nonsense", None, "2020-06-01"],  # type: ignore
        equity=[float("nan"), float("inf"), 0.0, -1.0],
        benchmark=[float("nan")],
        trades=[SimpleNamespace(pnl_pct=float("nan"), bars=-3)],  # type: ignore
        metrics={"sharpe": float("nan"), "cagr": float("inf"), "trades": float("nan")},
    )
    facts = build_facts(result)

    dumped = json.dumps(facts, allow_nan=False)
    assert "NaN" not in dumped
    assert "Infinity" not in dumped
    for key, value in facts.items():
        if isinstance(value, float):
            assert math.isfinite(value), key


# --------------------------------------------------------------------------- #
# facts_to_text
# --------------------------------------------------------------------------- #


def test_facts_to_text_uses_real_facts():
    text = facts_to_text(build_facts(make_result()))

    assert text.splitlines()[0] == "TEST.US · sma_cross"
    assert "Total return: 20.0% | CAGR: 9.54%" in text
    assert "Buy & hold: 50.0% | CAGR: 22.46%" in text
    assert "Excess CAGR: -12.92%" in text
    assert "Max drawdown: -40.0% (2021-01-01 to 2021-06-01)" in text
    assert "Best year: 2022 +33.3%" in text
    assert "Worst year: 2021 -18.2%" in text
    assert "$10,000 became $12,000 | Buy & hold: $15,000" in text
    assert "Params: fast=10, slow=30" in text


def test_facts_to_text_formats_percentages_and_money():
    text = facts_to_text(
        {
            "symbol": "BIG.US",
            "strategy": "momentum",
            "params": {"lookback": 60},
            "start": "2015-01-02",
            "end": "2024-12-31",
            "years": 9.997,
            "total_return": 12.3456,
            "cagr": 0.2891,
            "bench_total_return": 2.5,
            "bench_cagr": 0.1087,
            "excess_cagr": 0.1804,
            "sharpe": 1.23,
            "sortino": 1.87,
            "max_drawdown": -0.4567,
            "dd_start": "2020-02-19",
            "dd_end": "2020-03-23",
            "best_year": {"label": "2020", "return": 0.6543},
            "worst_year": {"label": "2022", "return": -0.321},
            "trades": 87,
            "win_rate": 0.5632,
            "exposure": 0.4812,
            "oos_return": 0.1234,
            "is_return": 0.8765,
            "final_10k": 133456.0,
            "bench_10k": 35000.0,
        }
    )

    assert "Total return: 1234.6%" in text
    assert "CAGR: 28.91%" in text
    assert "Excess CAGR: +18.04%" in text
    assert "Sharpe: 1.23 | Sortino: 1.87" in text
    assert "Max drawdown: -45.7% (2020-02-19 to 2020-03-23)" in text
    assert "Best year: 2020 +65.4%" in text
    assert "Worst year: 2022 -32.1%" in text
    assert "Trades: 87 | Win rate: 56.3% | Exposure: 48.1%" in text
    assert "$10,000 became $133,456 | Buy & hold: $35,000" in text
    assert "Params: lookback=60" in text
