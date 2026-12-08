"""Assembly of the storyboard JSON.

This module is the contract with the Rust renderer: the dataclasses in
`crates/reelix-core/src/storyboard.rs` must accept exactly what we write here.
"""

from __future__ import annotations

import json
from pathlib import Path

WORDS_PER_SECOND = 2.6  # ~156 wpm, a natural Shorts pace
MIN_SCENE = 1.8


def estimate_seconds(text: str) -> float:
    words = max(1, len(text.split()))
    return max(MIN_SCENE, words / WORDS_PER_SECOND)


def _base(start: float, end: float, transition: str = "fade") -> dict:
    return {"start": round(start, 3), "end": round(end, 3), "transition_in": transition}


TRANSITIONS = {
    "hook": "fade",
    "chart": "slide_up",
    "bars3d": "fade",
    "stats": "slide_up",
    "cards": "slide_up",
    "globe": "fade",
    "quote": "fade",
    "outro": "fade",
}


def build_storyboard(
    script: dict,
    *,
    style: str = "finance",
    fps: int = 30,
    width: int = 1080,
    height: int = 1920,
    title: str = "",
) -> dict:
    scenes: list[dict] = []
    t = 0.0

    def add(scene: dict, text: str) -> None:
        nonlocal t
        dur = estimate_seconds(text)
        scene.update(_base(t, t + dur, TRANSITIONS.get(scene.get("kind", ""), "fade")))
        scenes.append(scene)
        t += dur

    hook_text = script.get("hook", "")
    add({"kind": "hook", "kicker": script.get("kicker", ""), "title": hook_text}, hook_text)

    for beat in script.get("beats", []):
        visual = beat.get("visual", {})
        kind = visual.get("kind", "quote")
        text = beat.get("text", "")
        if kind == "chart":
            add(
                {
                    "kind": "chart",
                    "title": visual.get("title"),
                    "series": visual.get("series", []),
                    "baseline": visual.get("baseline"),
                    "color": visual.get("color"),
                    "annotations": visual.get("annotations", []),
                    "markers": visual.get("markers", []),
                },
                text,
            )
        elif kind == "bars3d":
            add({"kind": "bars3d", "title": visual.get("title"), "values": visual.get("values", []),
                 "labels": visual.get("labels", []), "unit": visual.get("unit")}, text)
        elif kind == "stats":
            add({"kind": "stats", "title": visual.get("title"), "items": visual.get("items", [])}, text)
        elif kind == "cards":
            add({"kind": "cards", "title": visual.get("title"), "cards": visual.get("cards", [])}, text)
        elif kind == "globe":
            add({"kind": "globe", "title": visual.get("title"), "points": visual.get("points", [])}, text)
        else:
            add({"kind": "quote", "text": text, "source": visual.get("source")}, text)

    payoff = script.get("payoff", "")
    if payoff:
        add({"kind": "outro", "title": payoff, "subtitle": script.get("disclaimer")}, payoff)

    storyboard = {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": round(t, 3),
        "style": style,
        "title": title,
        "scenes": scenes,
        "captions": [],
    }
    return storyboard


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # allow_nan=False: the Rust side rejects NaN/Infinity, so fail here instead.
    path.write_text(json.dumps(payload, indent=2, allow_nan=False), encoding="utf-8")
