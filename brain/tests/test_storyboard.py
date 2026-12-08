"""The storyboard is the contract with the Rust renderer: test its shape."""

from reelix_brain.storyboard import build_storyboard, estimate_seconds


def sample_script() -> dict:
    return {
        "title": "demo",
        "kicker": "SPY.US · SMA crossover",
        "hook": "This one rule beat the market.",
        "beats": [
            {"text": "The equity curve goes up.", "visual": {"kind": "chart", "series": [1.0, 1.1, 1.2]}},
            {"text": "Two bars compare returns.", "visual": {"kind": "bars3d", "values": [12.0, 8.0], "labels": ["A", "B"], "unit": "%"}},
            {"text": "Sharpe is the honest number.", "visual": {"kind": "stats", "items": [{"label": "Sharpe", "value": "1.2"}]}},
            {"text": "And here is the card.", "visual": {"kind": "cards", "cards": [{"title": "In", "body": "8%"}]}},
            {"text": "Around the world.", "visual": {"kind": "globe", "points": [{"lat": 1.0, "lon": 2.0, "label": "X"}]}},
        ],
        "payoff": "Follow for honest backtests.",
        "disclaimer": "Not financial advice.",
        "full_text": "x",
    }


def test_estimate_seconds_positive_and_monotonic():
    assert estimate_seconds("one") > 0
    assert estimate_seconds("one two three four") >= estimate_seconds("one two")


def test_scene_count_and_contiguity():
    sb = build_storyboard(sample_script())
    # hook + 5 beats + payoff
    assert len(sb["scenes"]) == 7
    prev_end = 0.0
    for scene in sb["scenes"]:
        assert scene["start"] == prev_end
        assert scene["end"] > scene["start"]
        assert scene["transition_in"] in {"fade", "slide_up"}
        prev_end = scene["end"]
    assert abs(sb["duration"] - prev_end) < 1e-6


def test_all_scene_kinds_present():
    sb = build_storyboard(sample_script())
    kinds = [s["kind"] for s in sb["scenes"]]
    assert kinds == ["hook", "chart", "bars3d", "stats", "cards", "globe", "outro"]


def test_transition_per_kind():
    sb = build_storyboard(sample_script())
    assert [s["transition_in"] for s in sb["scenes"]] == [
        "fade",
        "slide_up",
        "fade",
        "slide_up",
        "slide_up",
        "fade",
        "fade",
    ]


def test_top_level_contract():
    sb = build_storyboard(sample_script(), fps=60, width=1080, height=1920, title="t")
    assert sb["width"] == 1080 and sb["height"] == 1920 and sb["fps"] == 60
    assert sb["captions"] == []
    assert "audio" not in sb  # added later by the assets stage


def test_chart_annotations_survive_the_contract():
    script = {
        "hook": "h",
        "beats": [
            {
                "text": "t",
                "visual": {
                    "kind": "chart",
                    "series": [1.0, 1.2, 0.9, 1.1],
                    "baseline": 1.0,
                    "annotations": [{"start": 1, "end": 2, "label": "dd", "tone": "bad"}],
                    "markers": [2],
                },
            }
        ],
        "payoff": "p",
    }
    sb = build_storyboard(script)
    chart = sb["scenes"][1]
    assert chart["kind"] == "chart"
    assert chart["annotations"][0]["label"] == "dd"
    assert chart["markers"] == [2]

    script = sample_script()
    script["payoff"] = ""
    sb = build_storyboard(script)
    assert sb["scenes"][-1]["kind"] == "globe"
