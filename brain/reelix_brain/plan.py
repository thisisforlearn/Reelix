"""`plan` stage: research -> script -> storyboard."""

from __future__ import annotations

import re
from pathlib import Path

from .config import data_dir, load_config
from .llm import LlamaCpp
from .research import extract_citations, gather, retrieve
from .script import build_essay_script, build_finance_script, build_text_script
from .storyboard import build_storyboard, write_json

FINANCE_HINTS = (
    "stock", "stocks", "market", "backtest", "strategy", "sma", "ema", "rsi",
    "momentum", "breakout", "portfolio", "drawdown", "sharpe", "trade", "trading",
    "invest", "bond", "index", "nifty", "nasdaq", "s&p", "sp500", "equity", "macro",
)


def detect_kind(topic: str, requested: str) -> str:
    if requested in {"finance", "essay", "facts"}:
        return requested
    lowered = topic.lower()
    if _hits(lowered, FINANCE_HINTS):
        return "finance"
    return "facts"


def _hits(text: str, hints: tuple[str, ...]) -> bool:
    for hint in hints:
        if re.search(rf"\b{re.escape(hint)}(s|es)?\b", text):
            return True
    return False


def detect_strategy(topic: str) -> str:
    t = topic.lower()

    def has(word: str) -> bool:
        return re.search(rf"\b{word}\b", t) is not None

    if has("rsi"):
        return "rsi_reversion"
    if has("momentum"):
        return "momentum"
    if has("breakout"):
        return "breakout"
    if has("ema"):
        return "ema_cross"
    return "sma_cross"


def downsample(series: list[float], n: int = 180) -> list[float]:
    if len(series) <= n:
        return [float(v) for v in series]
    step = (len(series) - 1) / (n - 1)
    return [float(series[int(round(i * step))]) for i in range(n)]


def plan(project: Path, args) -> dict:
    cfg = load_config(project)
    topic = (args.topic or "").strip()
    if not topic:
        raise SystemExit("empty topic")

    kind = detect_kind(topic, args.kind)
    render = cfg.get("render", {})
    fps = args.fps or int(render.get("fps", 30))

    # research pack: local documents (+ web only if the topic carries a URL)
    allow_web = "http://" in topic or "https://" in topic
    chunks = gather(project, topic, allow_web=allow_web)
    context = retrieve(chunks, topic, k=6)
    write_json(
        project / "research" / "pack.json",
        {"topic": topic, "chunks": len(chunks), "sources": context},
    )

    finance_payload = None
    llm = LlamaCpp(cfg.get("llm", {}).get("server", "http://127.0.0.1:8080"))
    if getattr(args, "from_file", False):
        script = build_text_script(topic, title=project.name)
    elif kind == "finance":
        script, finance_payload = finance_script(project, topic, cfg, llm)
    else:
        script = build_essay_script(topic, llm)

    storyboard = build_storyboard(
        script,
        style=args.style,
        fps=fps,
        width=int(render.get("width", 1080)),
        height=int(render.get("height", 1920)),
        title=script.get("title", project.name),
    )
    storyboard["sources"] = extract_citations(context)

    write_json(project / "script.json", script)
    write_json(project / "storyboard.json", storyboard)
    return {
        "kind": kind,
        "script_path": "script.json",
        "storyboard_path": "storyboard.json",
        "scene_count": len(storyboard["scenes"]),
        "duration": storyboard["duration"],
        "finance": finance_payload,
    }


def finance_script(project: Path, topic: str, cfg: dict, llm=None) -> tuple[dict, dict]:
    from .finance import get_strategy, load_symbol, pick_symbol, run_backtest

    root = data_dir(cfg)
    symbol = pick_symbol(topic, root=root)
    frame = load_symbol(symbol, root=root)
    if frame.height == 0:
        raise SystemExit(f"{symbol} has no data rows - pick another symbol")
    closes = frame["close"].to_numpy()
    valid = (closes > 0) & (closes == closes)  # positive and not NaN
    if int(valid.sum()) < 250:
        raise SystemExit(
            f"{symbol}: only {int(valid.sum())} positive daily bars - need 250+ for a backtest"
        )
    if float(valid.mean()) < 0.99:
        raise SystemExit(
            f"{symbol}: {100 * (1 - float(valid.mean())):.1f}% of closes are non-positive "
            "- this is a macro series, not a price; refusing to pretend it is investable"
        )
    strategy = detect_strategy(topic)
    spec = get_strategy(strategy)
    finance_cfg = cfg.get("finance", {})
    result = run_backtest(
        frame,
        strategy,
        dict(spec.default_params),
        symbol=symbol,
        cost_bps=float(finance_cfg.get("commission_bps", 5.0)),
        slippage_bps=float(finance_cfg.get("slippage_bps", 5.0)),
        risk_free=float(finance_cfg.get("risk_free", 0.0)),
    )
    # facts and chart payloads both come from the full result: _attach_visuals
    # downsamples the chart series itself, so drawdown dates stay index-correct
    script = build_finance_script(result, topic, llm=llm)
    from .facts import build_facts

    payload = {
        "symbol": symbol,
        "strategy": strategy,
        "params": result.params,
        "start": result.start,
        "end": result.end,
        "metrics": result.metrics,
        "trades": len(result.trades),
        "facts": build_facts(result),
    }
    write_json(project / "finance.json", payload)
    return script, payload
