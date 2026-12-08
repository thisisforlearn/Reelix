"""Grounded narration: turn a facts block into a tight Shorts script.

The language model only writes words; every number it says is checked against
:mod:`reelix_brain.validate` before the script is accepted.  One retry with a
stricter prompt is allowed, then :class:`NarrationError` is raised.
"""

from __future__ import annotations

import json
import math
from typing import Any

from .validate import allowed_numbers, check_numbers

#: Visual kinds the storyboard understands for a narration beat.
VISUAL_KINDS = ("chart", "bars3d", "stats", "cards", "quote")

DISCLAIMER = "Not financial advice."

#: Long series (equity curves, prices) are abbreviated in the prompt; the
#: validator still sees every number of the full facts block.
_MAX_LIST = 8


class NarrationError(RuntimeError):
    """The model could not produce a script grounded in the facts."""


_STYLE_HINTS = {
    "finance": "Voice: a market desk. Blunt, specific, never promises returns.",
    "essay": "Voice: a curious friend explaining one idea out loud.",
    "facts": "Voice: a documentary narrator with a dry sense of humor.",
}


def _compact_facts(value: Any) -> Any:
    """JSON-friendly facts with very long lists abbreviated."""
    if isinstance(value, dict):
        return {str(key): _compact_facts(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        items = [_compact_facts(item) for item in value]
        if len(items) > _MAX_LIST:
            half = _MAX_LIST // 2
            return items[:half] + ["..."] + items[-half:]
        return items
    if isinstance(value, float) and not math.isfinite(value):
        return None
    iso = getattr(value, "isoformat", None)
    if callable(iso):
        return iso()
    return value


def build_prompt(facts: dict, style: str = "finance") -> str:
    """A tight prompt for a 20-25 second Short (55-65 spoken words)."""
    hint = _STYLE_HINTS.get(style, f"Voice: {style}.")
    facts_json = json.dumps(
        _compact_facts(facts), ensure_ascii=False, sort_keys=True, default=str
    )
    return "\n".join(
        [
            "Write a 20-25 second YouTube Short (55-65 spoken words).",
            "",
            "Shape:",
            "1. HOOK - one sentence that combines an exact number from FACTS,",
            '   a story turn (a contrast such as "but", "yet" or "until") and',
            "   a question.",
            "2. BEATS - 3 or 4 one-sentence beats. Give each one visual:",
            "   chart, bars3d, stats, cards or quote.",
            "3. PAYOFF - one line with the single takeaway.",
            "",
            "Hard rules:",
            "- Every number MUST come from FACTS. Convert units, never invent:",
            "  0.123 -> 12.3% and 10000 -> $10,000 are allowed conversions.",
            "- Never invent a number, a date, a ticker or a statistic.",
            '- No "in this video", no "let\'s dive in", no hedging',
            '  ("might", "could", "perhaps"), no markdown, no emoji.',
            f"- {hint}",
            "- Hook + beats + payoff must total 55-65 words.",
            "",
            "FACTS:",
            facts_json,
            "",
            "Return ONLY this JSON, no prose and no code fence:",
            '{"hook": "...", "beats": [{"text": "...", "visual": "chart"}], '
            '"payoff": "..."}',
        ]
    )


def _strict_note(offenders: list[str]) -> str:
    bad = ", ".join(dict.fromkeys(offenders))
    return (
        "STRICT RETRY: the previous attempt used numbers that are NOT in FACTS: "
        f"{bad}. Rewrite the whole script. Use only numbers that appear in FACTS "
        "(or a percent/money conversion of one). Keep 55-65 words and the same "
        "JSON shape."
    )


def _request_json(llm, prompt: str) -> dict:
    raw = llm.complete(prompt, max_tokens=900)
    try:
        data = llm.parse_json(raw)
    except ValueError as exc:
        raise NarrationError(f"the model did not return JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise NarrationError("the model returned JSON that is not an object")
    return data


def _script_offenders(data: dict, allowed: set[str]) -> list[str]:
    # Validate exactly what _normalize will display: coerce numbers/None the
    # same way, so a model returning {"hook": 99999} cannot slip through.
    texts: list[str] = []
    hook = data.get("hook")
    if hook is not None:
        texts.append(str(hook))
    for beat in data.get("beats") or []:
        if isinstance(beat, dict):
            if beat.get("text") is not None:
                texts.append(str(beat["text"]))
        elif beat is not None:
            texts.append(str(beat))
    payoff = data.get("payoff")
    if payoff is not None:
        texts.append(str(payoff))

    offenders: list[str] = []
    for text in texts:
        offenders.extend(check_numbers(text, allowed))
    return offenders


def _normalize(data: dict) -> tuple[str, list[dict], str]:
    hook = str(data.get("hook") or "").strip()
    payoff = str(data.get("payoff") or "").strip()
    beats: list[dict] = []
    raw_beats = data.get("beats")
    if isinstance(raw_beats, list):
        for beat in raw_beats:
            if isinstance(beat, str):
                text, visual = beat, "quote"
            elif isinstance(beat, dict):
                text = str(beat.get("text") or "").strip()
                visual = beat.get("visual") or beat.get("visual_kind") or "quote"
                if isinstance(visual, dict):
                    visual = visual.get("kind") or "quote"
            else:
                continue
            if not text:
                continue
            kind = str(visual).strip().lower()
            if kind not in VISUAL_KINDS:
                kind = "quote"
            beats.append({"text": text, "visual": {"kind": kind}})
    if not hook or not payoff or not beats:
        raise NarrationError(
            "the model returned an incomplete script (needs hook, beats and payoff)"
        )
    return hook, beats, payoff


def _title(facts: dict, hook: str) -> str:
    for key in ("title", "topic"):
        value = facts.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return hook[:60].strip() or "Untitled"


def _kicker(facts: dict) -> str:
    value = facts.get("kicker")
    if isinstance(value, str) and value.strip():
        return value.strip()
    parts: list[str] = []
    for key in ("symbol", "strategy"):
        item = facts.get(key)
        if isinstance(item, str) and item.strip():
            parts.append(item.strip().replace("_", " "))
    return " · ".join(parts)


def _assemble(hook: str, beats: list[dict], payoff: str, facts: dict) -> dict:
    full_text = " ".join([hook, *[beat["text"] for beat in beats], payoff]).strip()
    return {
        "title": _title(facts, hook),
        "kicker": _kicker(facts),
        "hook": hook,
        "beats": beats,
        "payoff": payoff,
        "disclaimer": DISCLAIMER,
        "full_text": full_text,
        "facts": facts,
    }


def write_script(facts: dict, llm, style: str = "finance") -> dict:
    """Ask the model for a script and keep it grounded in *facts*.

    One stricter retry is allowed when the model invents numbers; after that a
    :class:`NarrationError` is raised.
    """
    allowed = allowed_numbers(facts)
    prompt = build_prompt(facts, style)
    data = _request_json(llm, prompt)
    offenders = _script_offenders(data, allowed)
    if offenders:
        data = _request_json(llm, f"{prompt}\n\n{_strict_note(offenders)}")
        offenders = _script_offenders(data, allowed)
        if offenders:
            raise NarrationError(
                "the model invented numbers that are not in the facts: "
                + ", ".join(dict.fromkeys(offenders))
            )
    hook, beats, payoff = _normalize(data)
    words = len(" ".join([hook, *[b["text"] for b in beats], payoff]).split())
    if words > 90:
        raise NarrationError(
            f"the script is {words} words - too long for a 20-25 s Short (max 90)"
        )
    return _assemble(hook, beats, payoff, facts)


# --------------------------------------------------------------------------- #
# deterministic fallback
# --------------------------------------------------------------------------- #

_PREFERRED_FACTS = (
    "total_return",
    "max_drawdown",
    "sharpe",
    "win_rate",
    "cagr",
    "trades",
    "profit_factor",
    "exposure",
    "benchmark_return",
    "excess_return",
)

_PCT_KEYS = ("return", "drawdown", "rate", "cagr", "exposure", "volatility")
_RATIO_KEYS = ("sharpe", "sortino", "calmar", "profit_factor")


def _numeric_leaves(value: Any, prefix: str = "") -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            out.extend(_numeric_leaves(item, path))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_numeric_leaves(item, prefix))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            out.append((prefix, number))
    return out


def _label(path: str) -> str:
    tail = path.rsplit(".", 1)[-1] if path else ""
    return tail.replace("_", " ").strip()


def _ordered_leaves(leaves: list[tuple[str, float]]) -> list[tuple[str, float]]:
    def rank(item: tuple[str, float]) -> int:
        label = _label(item[0])
        return (
            _PREFERRED_FACTS.index(label)
            if label in _PREFERRED_FACTS
            else len(_PREFERRED_FACTS)
        )

    return sorted(leaves, key=rank)


def _fmt_fact(path: str, value: float) -> str:
    label = _label(path)
    if any(hint in label for hint in _PCT_KEYS):
        return f"{value * 100:.1f}%"
    if any(hint in label for hint in _RATIO_KEYS):
        return f"{value:.2f}"
    if float(value).is_integer():
        return f"{value:,.0f}"
    return f"{value:.2f}"


def _subject(facts: dict) -> str:
    symbol = facts.get("symbol")
    if isinstance(symbol, str) and symbol.strip():
        return symbol.strip()
    strategy = facts.get("strategy")
    if isinstance(strategy, str) and strategy.strip():
        return strategy.strip().replace("_", " ").title()
    return "This setup"


def fallback_script(facts: dict) -> dict:
    """A deterministic script so the pipeline works without an LLM."""
    facts = facts if isinstance(facts, dict) else {"facts": facts}
    subject = _subject(facts)

    picks: list[tuple[str, str]] = []
    seen: set[str] = set()
    for path, number in _ordered_leaves(_numeric_leaves(facts)):
        label = _label(path)
        if not label or label in seen:
            continue
        seen.add(label)
        picks.append((label, _fmt_fact(path, number)))
        if len(picks) == 3:
            break

    hook = f"{subject} has a story buried in the numbers."
    if picks:
        hook = f"{subject}: {picks[0][0]} came in at {picks[0][1]}."
        if len(picks) > 1:
            hook += f" But {picks[1][0]} was {picks[1][1]}."
        hook += " So which number would you trust?"

    beats: list[dict] = []
    for index, (label, value) in enumerate(picks[1:]):
        beats.append(
            {
                "text": f"{label.capitalize()} landed at {value}.",
                "visual": {"kind": ("stats", "cards")[index % 2]},
            }
        )
    for filler in (
        "The path matters more than the endpoint.",
        "Context beats a single headline.",
    ):
        if len(beats) >= 3:
            break
        beats.append({"text": filler, "visual": {"kind": "quote"}})

    payoff = "Watch the drawdown, not just the headline."
    return _assemble(hook, beats, payoff, facts)
