"""`plan` stage: research -> script -> storyboard."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from .config import data_dir, load_config
from .llm import LlamaCpp
from .research import gather, retrieve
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
    return "finance" if any(h in lowered for h in FINANCE_HINTS) else "facts"


def detect_strategy(topic: str) -> str:
    t = topic.lower()
    if "rsi" in t:
        return "rsi_reversion"
    if "momentum" in t:
        return "momentum"
    if "breakout" in t:
        return "breakout"
    if "ema" in t:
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
    if getattr(args, "from_file", False):
        script = build_text_script(topic, title=project.name)
    elif kind == "finance":
        script, finance_payload = finance_script(project, topic, cfg)
    else:
        llm = LlamaCpp(cfg.get("llm", {}).get("server", "http://127.0.0.1:8080"))
        script = build_essay_script(topic, llm)

    storyboard = build_storyboard(
        script,
        style=args.style,
        fps=fps,
        width=int(render.get("width", 1080)),
        height=int(render.get("height", 1920)),
        title=script.get("title", project.name),
    )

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


def finance_script(project: Path, topic: str, cfg: dict) -> tuple[dict, dict]:
    from .finance import get_strategy, load_symbol, pick_symbol, run_backtest

    root = data_dir(cfg)
    symbol = pick_symbol(topic, root=root)
    frame = load_symbol(symbol, root=root)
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
    )
    chart_result = dataclasses.replace(result, equity=downsample(result.equity))
    script = build_finance_script(chart_result, topic)
    payload = {
        "symbol": symbol,
        "strategy": strategy,
        "params": result.params,
        "start": result.start,
        "end": result.end,
        "metrics": result.metrics,
        "trades": len(result.trades),
    }
    write_json(project / "finance.json", payload)
    return script, payload
