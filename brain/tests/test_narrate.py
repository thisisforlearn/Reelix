"""Tests for grounded narration and number validation."""

from __future__ import annotations

import json

import pytest

from reelix_brain.narrate import (
    NarrationError,
    build_prompt,
    fallback_script,
    write_script,
)
from reelix_brain.validate import allowed_numbers, check_numbers, numbers_in

FACTS = {
    "symbol": "SPY.US",
    "strategy": "sma_cross",
    "metrics": {
        "total_return": 0.123,
        "max_drawdown": -0.05,
        "sharpe": 1.4,
        "win_rate": 0.55,
        "trades": 12,
    },
}

VALID_SCRIPT = {
    "hook": "SPY made 12.3% but gave back 5% on the way. Was it worth the ride?",
    "beats": [
        {"text": "Sharpe came in at 1.4, with a 55% win rate.", "visual": "stats"},
        {"text": "That is 12 trades doing the work.", "visual": "cards"},
        {"text": "The edge is small, so the drawdown matters.", "visual": "quote"},
    ],
    "payoff": "Watch the drawdown, not just the return.",
}

BAD_SCRIPT = {
    **VALID_SCRIPT,
    "hook": "SPY made 12345% but gave back 5% on the way. Was it worth the ride?",
}


class FakeLLM:
    """Returns canned JSON and records every prompt it was given."""

    def __init__(self, *responses: str):
        self.responses = list(responses)
        self.calls: list[str] = []

    def complete(self, prompt: str, max_tokens: int = 512, temperature: float = 0.7) -> str:
        self.calls.append(prompt)
        return self.responses.pop(0)

    @staticmethod
    def parse_json(text: str) -> dict:
        return json.loads(text)


# --------------------------------------------------------------------------- #
# write_script
# --------------------------------------------------------------------------- #


def test_valid_script_passes_first_time():
    llm = FakeLLM(json.dumps(VALID_SCRIPT))
    script = write_script(FACTS, llm)

    assert len(llm.calls) == 1
    assert script["hook"] == VALID_SCRIPT["hook"]
    assert script["disclaimer"] == "Not financial advice."
    assert script["facts"] == FACTS
    assert [beat["visual"]["kind"] for beat in script["beats"]] == [
        "stats",
        "cards",
        "quote",
    ]
    assert script["full_text"].startswith(script["hook"])
    assert script["payoff"] in script["full_text"]


def test_invented_number_triggers_exactly_one_retry():
    llm = FakeLLM(json.dumps(BAD_SCRIPT), json.dumps(VALID_SCRIPT))
    script = write_script(FACTS, llm)

    assert len(llm.calls) == 2
    assert "12345" in llm.calls[1]
    assert script["hook"] == VALID_SCRIPT["hook"]


def test_invented_number_after_retry_raises():
    llm = FakeLLM(json.dumps(BAD_SCRIPT), json.dumps(BAD_SCRIPT))
    with pytest.raises(NarrationError):
        write_script(FACTS, llm)
    assert len(llm.calls) == 2


def test_unknown_visual_falls_back_to_quote():
    data = {**VALID_SCRIPT, "beats": [{"text": "No numbers here.", "visual": "nope"}]}
    script = write_script(FACTS, FakeLLM(json.dumps(data)))
    assert script["beats"][0]["visual"] == {"kind": "quote"}


def test_build_prompt_is_grounded_and_strict():
    prompt = build_prompt(FACTS)
    assert "55-65" in prompt
    assert "0.123" in prompt
    assert "SPY.US" in prompt
    assert "in this video" in prompt  # quoted as forbidden
    assert "Return ONLY this JSON" in prompt


# --------------------------------------------------------------------------- #
# fallback_script
# --------------------------------------------------------------------------- #


def test_fallback_is_deterministic():
    first = fallback_script(FACTS)
    second = fallback_script(FACTS)

    assert first == second
    assert first["disclaimer"] == "Not financial advice."
    assert len(first["beats"]) >= 3

    allowed = allowed_numbers(FACTS)
    texts = [first["hook"], *[beat["text"] for beat in first["beats"]], first["payoff"]]
    for text in texts:
        assert check_numbers(text, allowed) == []


def test_fallback_survives_empty_facts():
    script = fallback_script({})
    assert script["hook"]
    assert script["beats"]
    assert script["payoff"]


# --------------------------------------------------------------------------- #
# validate
# --------------------------------------------------------------------------- #


def test_percent_conversion_from_fraction():
    allowed = allowed_numbers({"total_return": 0.123})
    assert check_numbers("It returned 12.3%.", allowed) == []
    assert check_numbers("It returned 12.4%.", allowed) == ["12.4%"]


def test_money_and_comma_forms():
    allowed = allowed_numbers({"final_value": 10000.0})
    assert check_numbers("$10,000 became $10,000.", allowed) == []
    assert check_numbers("$10,001 is close.", allowed) == ["$10,001"]


def test_negative_facts_allow_both_signs():
    allowed = allowed_numbers({"max_drawdown": -0.05})
    assert check_numbers("A 5% drawdown, or -5%.", allowed) == []


def test_small_numbers_years_and_ordinals_always_pass():
    allowed: set[str] = set()
    assert check_numbers("3 beats, 2024, 1999 and the 1st try.", allowed) == []
    assert check_numbers("11 tries.", allowed) == ["11"]


def test_numbers_in_extracts_in_order():
    assert numbers_in("Up 12.3% from $10,000 in 2020, 1st place.") == [
        "12.3%",
        "$10,000",
        "2020",
        "1st",
    ]


def test_allowed_numbers_walks_nested_facts():
    allowed = allowed_numbers({"metrics": {"win_rate": 0.5}, "dates": ["2020-03-15"]})
    assert "50%" in allowed
    assert "2020" in allowed
