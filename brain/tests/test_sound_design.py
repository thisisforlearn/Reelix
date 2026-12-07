"""Sound design tests: deterministic, correctly sized and quiet SFX."""

from __future__ import annotations

import numpy as np

from reelix_brain import sound_design as sd
from reelix_brain.audio import SR


def _energy(x: np.ndarray, start: float, end: float) -> float:
    chunk = x[int(start * SR) : int(end * SR)]
    return float(np.mean(chunk**2))


def test_beat_times_monotonic_within_duration():
    duration = 12.0
    beats = sd.beat_times(duration, tempo=88.0)

    assert beats
    assert beats[0] == 0.0
    assert all(0.0 <= b < duration for b in beats)
    assert all(b < c for b, c in zip(beats, beats[1:]))
    assert np.allclose(np.diff(beats), 60.0 / 88.0)

    assert sd.beat_times(0.0) == []
    assert sd.beat_times(-1.0) == []


def test_deterministic():
    for a, b in [
        (sd.whoosh(), sd.whoosh()),
        (sd.whoosh(0.2, 0.3), sd.whoosh(0.2, 0.3)),
        (sd.tick(), sd.tick()),
        (sd.impact(), sd.impact()),
    ]:
        assert a.dtype == np.float32
        assert a.shape == b.shape
        assert np.array_equal(a, b)

    timeline = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 5.0}]
    beats = sd.beat_times(5.0)
    assert np.array_equal(
        sd.build_sfx(timeline, 5.0, beats), sd.build_sfx(timeline, 5.0, beats)
    )


def test_build_sfx_exact_length():
    for duration in (0.0, 0.5, 3.0, 7.25):
        out = sd.build_sfx(
            [{"start": 0.0, "end": 1.0}], duration, sd.beat_times(duration)
        )
        assert out.dtype == np.float32
        assert out.ndim == 1
        assert len(out) == int(duration * SR)


def test_sfx_non_silent_but_quiet():
    timeline = [
        {"start": 0.0, "end": 2.0},
        {"start": 2.0, "end": 4.5},
        {"start": 4.5, "end": 6.0},
        {"start": 6.0, "end": 10.0},
    ]
    out = sd.build_sfx(timeline, 10.0, sd.beat_times(10.0))
    rms = float(np.sqrt(np.mean(out**2)))
    peak = float(np.max(np.abs(out)))

    assert rms > 1e-4, "SFX bed is silent"
    assert rms < 0.05, f"SFX bed is too loud (rms={rms:.4f})"
    assert peak < 0.25, f"SFX bed is too loud (peak={peak:.4f})"


def test_whoosh_energy_peaks_at_scene_start():
    timeline = [{"start": 0.0, "end": 2.0}, {"start": 2.0, "end": 4.0}]
    out = sd.build_sfx(timeline, 4.0, sd.beat_times(4.0))

    near_start = _energy(out, 2.0, 2.4)
    quiet_gap = _energy(out, 3.0, 3.9)

    assert near_start > 1e-6, "no energy around the scene start"
    assert near_start > quiet_gap * 100.0
