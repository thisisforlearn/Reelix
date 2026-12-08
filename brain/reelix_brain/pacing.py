"""Pacing helpers: snap cuts to the beat, plan pauses and measure cut density."""

from __future__ import annotations

__all__ = [
    "GAP",
    "cut_density",
    "plan_gaps",
    "snap_to_beats",
    "target_scene_duration",
]

#: A small pause between scenes in seconds (mirrors ``assets.GAP``).
GAP = 0.22

#: Pauses together never eat more than this share of the video.
_GAP_BUDGET = 0.06

#: Shortest scene left behind after snapping, in seconds.
_MIN_SCENE = 1e-3

_TARGET_SECONDS = {
    "hook": 1.8,
    "chart": 4.5,
    "bars3d": 3.5,
    "stats": 4.0,
    "cards": 4.0,
    "globe": 4.0,
    "quote": 3.5,
    "outro": 2.5,
}
_DEFAULT_TARGET = 4.0


def _nearest_beat(value: float, beats: list[float]) -> float | None:
    """Closest beat to ``value``; ties resolve to the smaller beat."""
    if not beats:
        return None
    return min(beats, key=lambda beat: (abs(beat - value), beat))


def snap_to_beats(
    scenes: list[dict], beats: list[float], tolerance: float = 0.15
) -> list[dict]:
    """Return a copy of ``scenes`` with boundaries snapped to nearby beats.

    The first scene's start and every scene's end move to their nearest beat
    when it lies within ``tolerance`` seconds.  Each later scene starts where
    the previous one ended, so ``end[i] == start[i+1]`` always holds.  Scenes
    keep a positive length even when both boundaries snap to the same beat,
    and their order is never changed.
    """
    out = [dict(scene) for scene in scenes]
    if not out:
        return out
    beat_list = [float(beat) for beat in beats]

    def snap(value: float) -> float:
        nearest = _nearest_beat(value, beat_list)
        if nearest is not None and abs(nearest - value) <= tolerance:
            return nearest
        return value

    previous_end: float | None = None
    for scene, source in zip(out, scenes, strict=True):
        original_end = float(source["end"])
        start = snap(float(source["start"])) if previous_end is None else previous_end
        end = snap(original_end)
        if end <= start:
            end = original_end if original_end > start else start + _MIN_SCENE
        scene["start"] = start
        scene["end"] = end
        previous_end = end
    return out


def plan_gaps(scene_count: int, duration: float) -> list[float]:
    """One small pause between each pair of consecutive scenes.

    The pause is :data:`GAP` for normal-length videos and shrinks for short
    ones so all pauses together stay within ``_GAP_BUDGET`` of ``duration``.
    Fewer than two scenes (or a non-positive duration) get no pauses.
    """
    if scene_count < 2 or duration <= 0.0:
        return []
    boundaries = scene_count - 1
    gap = min(GAP, duration * _GAP_BUDGET / boundaries)
    return [round(gap, 3)] * boundaries


def cut_density(scenes: list[dict]) -> float:
    """Scenes per second from the first scene's start to the last one's end."""
    if not scenes:
        return 0.0
    span = float(scenes[-1]["end"]) - float(scenes[0]["start"])
    if span <= 0.0:
        return 0.0
    return len(scenes) / span


def target_scene_duration(kind: str) -> float:
    """Starting duration in seconds for a scene of ``kind``."""
    return _TARGET_SECONDS.get(kind, _DEFAULT_TARGET)
