"""End-to-end test of the plan stage on real local market data.

Runs the real AAPL.US file through ``plan()`` with a fake args namespace and a
monkeypatched config, then checks that script.json / storyboard.json are valid,
finite, contiguous JSON that the Rust renderer can consume.

Everything is written under ``<repo>/.tmp/e2e`` (on this machine
``D:\\no-slop\\.tmp\\e2e``) - never to C: - and the read-only market data tree
is only ever read.
"""

from __future__ import annotations

import json
import math
import shutil
import types
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("polars")
finance = pytest.importorskip("reelix_brain.finance")
plan_module = pytest.importorskip("reelix_brain.plan")

DATA_ROOT = finance.DATA_ROOT
PROJECT_ROOT = Path(__file__).resolve().parents[2]
TMP_BASE = PROJECT_ROOT / ".tmp" / "e2e"

requires_data = pytest.mark.skipif(
    not DATA_ROOT.is_dir(), reason=f"market data tree not available at {DATA_ROOT}"
)


@pytest.fixture
def project() -> Iterator[Path]:
    assert TMP_BASE.is_relative_to(PROJECT_ROOT)  # never write outside the repo
    path = TMP_BASE / f"plan-{uuid.uuid4().hex}"
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def load_strict(path: Path):
    """Parse JSON rejecting NaN/Infinity (which json.loads accepts by default)."""

    def reject(token: str) -> None:
        raise ValueError(f"non-finite JSON constant {token!r} in {path}")

    return json.loads(path.read_text(encoding="utf-8"), strict=True, parse_constant=reject)


@requires_data
def test_plan_finance_short_is_finite_and_contiguous(project, monkeypatch):
    try:
        frame = finance.load_symbol("AAPL.US", root=DATA_ROOT)
    except KeyError:
        pytest.skip("AAPL.US is not in the market data tree")  # type: ignore
    if frame.height == 0:
        pytest.skip("AAPL.US has no data rows")  # type: ignore

    cfg = {
        "paths": {"data_dir": str(DATA_ROOT)},
        "render": {"width": 1080, "height": 1920, "fps": 30},
        "finance": {"commission_bps": 5.0, "slippage_bps": 5.0, "risk_free": 0.0},
    }
    monkeypatch.setattr(plan_module, "load_config", lambda _project: cfg)
    monkeypatch.setattr(plan_module, "data_dir", lambda _cfg: DATA_ROOT)

    args = types.SimpleNamespace(
        topic="AAPL SMA crossover",
        kind="auto",
        fps=None,
        style="finance",
        from_file=False,
    )
    result = plan_module.plan(project, args)
    assert result["kind"] == "finance"

    script_path = project / "script.json"
    storyboard_path = project / "storyboard.json"
    assert script_path.is_file()
    assert storyboard_path.is_file()

    load_strict(script_path)
    storyboard = load_strict(storyboard_path)
    payload = load_strict(project / "finance.json")
    assert payload["symbol"] == "AAPL.US"
    assert payload["strategy"] == "sma_cross"

    scenes = storyboard["scenes"]
    assert 4 <= len(scenes) <= 8
    assert 10.0 <= storyboard["duration"] <= 60.0

    previous_end = 0.0
    for scene in scenes:
        assert scene["start"] < scene["end"]
        assert scene["start"] == previous_end
        previous_end = scene["end"]
    assert storyboard["duration"] == previous_end

    numeric_values = 0
    for scene in scenes:
        if scene["kind"] == "chart":
            assert scene["series"]
            for value in scene["series"]:
                assert math.isfinite(value)
                numeric_values += 1
            if scene["baseline"] is not None:
                assert math.isfinite(scene["baseline"])
        elif scene["kind"] == "bars3d":
            assert scene["values"]
            for value in scene["values"]:
                assert math.isfinite(value)
                numeric_values += 1
    assert numeric_values > 0
