"""Pacing tests: beat snapping, gap planning, cut density and scene targets."""

from __future__ import annotations

import pytest

from reelix_brain.pacing import (
    GAP,
    cut_density,
    plan_gaps,
    snap_to_beats,
    target_scene_duration,
)


def _scenes(*bounds: tuple[float, float]) -> list[dict]:
    return [{"kind": "quote", "start": start, "end": end} for start, end in bounds]


def test_snaps_boundaries_inside_tolerance():
    scenes = _scenes((1.05, 2.12), (2.12, 3.4))
    out = snap_to_beats(scenes, [1.0, 2.0, 3.0, 3.5], tolerance=0.15)

    assert out[0]["start"] == pytest.approx(1.0)
    assert out[0]["end"] == pytest.approx(2.0)
    assert out[1]["start"] == pytest.approx(2.0)
    assert out[1]["end"] == pytest.approx(3.5)


def test_leaves_boundaries_outside_tolerance_alone():
    scenes = _scenes((1.4, 2.4))
    out = snap_to_beats(scenes, [1.0, 2.0, 3.0], tolerance=0.15)

    assert out[0]["start"] == pytest.approx(1.4)
    assert out[0]["end"] == pytest.approx(2.4)


def test_tolerance_is_inclusive():
    out = snap_to_beats(_scenes((1.15, 2.0)), [1.0, 2.0], tolerance=0.15)
    assert out[0]["start"] == pytest.approx(1.0)


def test_keeps_scenes_contiguous_and_positive():
    scenes = _scenes((0.0, 1.9), (1.9, 4.1), (4.1, 7.0))
    out = snap_to_beats(scenes, [0.0, 2.0, 4.0, 6.0])

    assert out[0]["start"] == 0.0
    for prev, scene in zip(out, out[1:]):
        assert scene["start"] == prev["end"]
        assert scene["end"] > scene["start"]


def test_gapped_input_becomes_contiguous():
    out = snap_to_beats(_scenes((0.0, 1.0), (1.5, 2.5)), [])
    assert out[1]["start"] == out[0]["end"]


def test_does_not_mutate_input():
    scenes = _scenes((1.05, 2.12), (2.12, 3.4))
    snapshot = [dict(scene) for scene in scenes]

    out = snap_to_beats(scenes, [1.0, 2.0, 3.0], tolerance=0.15)

    assert scenes == snapshot
    assert out is not scenes
    assert all(new is not old for new, old in zip(out, scenes))
    out[0]["start"] = -1.0
    assert scenes == snapshot


def test_empty_input():
    assert snap_to_beats([], [1.0, 2.0]) == []
    assert snap_to_beats([], []) == []
    assert cut_density([]) == 0.0
    assert plan_gaps(0, 10.0) == []


def test_single_scene_snaps_both_edges():
    out = snap_to_beats(_scenes((0.94, 3.08)), [1.0, 3.0])

    assert out[0]["start"] == pytest.approx(1.0)
    assert out[0]["end"] == pytest.approx(3.0)


def test_zero_tolerance_only_snaps_exact_matches():
    out = snap_to_beats(_scenes((1.0, 2.05)), [1.0, 2.0], tolerance=0.0)

    assert out[0]["start"] == pytest.approx(1.0)
    assert out[0]["end"] == pytest.approx(2.05)


def test_duplicate_beats_are_harmless():
    scenes = _scenes((0.9, 2.1))
    dup = snap_to_beats(scenes, [1.0, 1.0, 2.0, 2.0])
    uniq = snap_to_beats(scenes, [1.0, 2.0])

    assert dup == uniq
    assert dup[0]["start"] == pytest.approx(1.0)
    assert dup[0]["end"] == pytest.approx(2.0)


def test_scenes_already_on_beats_are_unchanged():
    scenes = _scenes((1.0, 2.0), (2.0, 4.0))
    assert snap_to_beats(scenes, [1.0, 2.0, 4.0]) == scenes


def test_never_reorders_scenes():
    scenes = [
        {"kind": "hook", "start": 0.1, "end": 1.0},
        {"kind": "chart", "start": 1.0, "end": 2.1},
        {"kind": "outro", "start": 2.1, "end": 3.0},
    ]
    out = snap_to_beats(scenes, [0.0, 1.0, 2.0, 3.0])
    assert [scene["kind"] for scene in out] == ["hook", "chart", "outro"]


def test_never_collapses_a_scene():
    out = snap_to_beats(_scenes((1.0, 1.05)), [1.0])
    assert out[0]["end"] > out[0]["start"]

    out = snap_to_beats(_scenes((1.0, 0.5)), [1.0])
    assert out[0]["end"] > out[0]["start"]


def test_no_beats_leaves_scenes_alone():
    scenes = _scenes((0.3, 1.2), (1.2, 2.0))
    assert snap_to_beats(scenes, []) == scenes


def test_plan_gaps_one_per_boundary():
    gaps = plan_gaps(4, 20.0)
    assert len(gaps) == 3
    assert gaps == pytest.approx([GAP, GAP, GAP])


def test_plan_gaps_shrinks_for_short_videos():
    gaps = plan_gaps(6, 2.0)
    assert len(gaps) == 5
    assert all(0.0 < gap < GAP for gap in gaps)
    assert sum(gaps) <= 2.0 * 0.06 + 1e-9


def test_plan_gaps_needs_two_scenes_and_time():
    assert plan_gaps(0, 10.0) == []
    assert plan_gaps(1, 10.0) == []
    assert plan_gaps(3, 0.0) == []
    assert plan_gaps(3, -2.0) == []


def test_cut_density_is_scenes_per_second():
    scenes = _scenes((0.0, 2.0), (2.0, 4.0), (4.0, 10.0))
    assert cut_density(scenes) == pytest.approx(0.3)


def test_cut_density_degenerate_inputs():
    assert cut_density([]) == 0.0
    assert cut_density(_scenes((2.0, 2.0))) == 0.0
    assert cut_density(_scenes((5.0, 1.0))) == 0.0


def test_target_scene_durations():
    expected = {
        "hook": 1.8,
        "chart": 4.5,
        "bars3d": 3.5,
        "stats": 4.0,
        "cards": 4.0,
        "globe": 4.0,
        "quote": 3.5,
        "outro": 2.5,
    }
    for kind, seconds in expected.items():
        assert target_scene_duration(kind) == pytest.approx(seconds)


def test_target_scene_duration_defaults_for_unknown_kind():
    assert target_scene_duration("mystery") == pytest.approx(4.0)
