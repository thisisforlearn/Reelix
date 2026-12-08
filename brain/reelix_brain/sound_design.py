"""Sound design: small procedural SFX for scene transitions.

Everything is synthesised with numpy at the project sample rate, so there are
no downloads or sample assets and every call is deterministic. The output is
mono float32, ready to be duplicated to stereo by ``audio.write_wav``.
"""

from __future__ import annotations

import math

import numpy as np

from .audio import SR, TEMPO

#: The SFX bed sits under the voice, so its peak is capped well below 0.2.
MAX_PEAK = 0.12

__all__ = ["MAX_PEAK", "TEMPO", "beat_times", "build_sfx", "impact", "tick", "whoosh"]


def beat_times(duration: float, tempo: float = TEMPO) -> list[float]:
    """Every beat time in seconds for a track of ``duration``."""
    if duration <= 0.0 or tempo <= 0.0:
        return []
    beat = 60.0 / tempo
    count = int(math.ceil(duration / beat))
    return [i * beat for i in range(count) if i * beat < duration]


def _band_noise(
    n: int, center: float, width: float, rng: np.random.Generator
) -> np.ndarray:
    """Gaussian band-limited noise, peak-normalised to 1."""
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    noise = rng.standard_normal(n)
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    mask = np.exp(-0.5 * ((freqs - center) / width) ** 2)
    band = np.fft.irfft(np.fft.rfft(noise) * mask, n=n)
    peak = float(np.max(np.abs(band))) + 1e-12
    return (band / peak).astype(np.float32)


def whoosh(duration: float = 0.45, gain: float = 0.5) -> np.ndarray:
    """Band-limited noise sweep with a rising-then-falling envelope."""
    n = max(1, int(duration * SR))
    rng = np.random.default_rng(11)
    low = _band_noise(n, 450.0, 300.0, rng)
    high = _band_noise(n, 2600.0, 1600.0, rng)
    x = np.linspace(0.0, 1.0, n, dtype=np.float32)
    env = np.clip(np.sin(np.pi * x), 0.0, None).astype(np.float32) ** 1.5
    mixed = low * (1.0 - 0.85 * x) + high * (0.15 + 0.85 * x)
    mixed /= float(np.max(np.abs(mixed))) + 1e-12
    return (mixed * env * gain).astype(np.float32)


def tick(gain: float = 0.3) -> np.ndarray:
    """A very short, bright click for beat accents."""
    n = max(1, int(0.025 * SR))
    t = np.arange(n, dtype=np.float32) / SR
    body = (
        0.7 * np.sin(2.0 * np.pi * 3200.0 * t)
        + 0.3 * np.sin(2.0 * np.pi * 5200.0 * t)
    ) * np.exp(-t * 180.0)
    attack = min(8, n)
    body[:attack] *= np.linspace(0.0, 1.0, attack, dtype=np.float32)
    return (body * gain).astype(np.float32)


def impact(gain: float = 0.6) -> np.ndarray:
    """A low thump for the first frame."""
    n = max(1, int(0.4 * SR))
    t = np.arange(n, dtype=np.float32) / SR
    freq = 95.0 * np.exp(-t * 9.0) + 36.0
    thump = np.sin(2.0 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 10.0)
    rumble = (
        _band_noise(n, 120.0, 80.0, np.random.default_rng(23))
        * np.exp(-t * 18.0)
        * 0.35
    )
    out = thump + rumble
    out *= np.minimum(t / 0.004, 1.0)  # avoid a click at sample 0
    out /= float(np.max(np.abs(out))) + 1e-12
    return (out * gain).astype(np.float32)


def build_sfx(timeline: list[dict], duration: float, beats: list[float]) -> np.ndarray:
    """Lay whooshes, beat ticks and an opening impact into a quiet SFX bed."""
    n = max(0, int(duration * SR))
    out = np.zeros(n, dtype=np.float32)
    if n == 0:
        return out

    def place(clip: np.ndarray, pos: int) -> None:
        if pos < 0 or pos >= n or len(clip) == 0:
            return
        end = min(n, pos + len(clip))
        out[pos:end] += clip[: end - pos]

    place(impact(), 0)

    starts = set()
    for item in timeline:
        start = item.get("start")
        if start is None:
            continue
        start = float(start)
        if start > 0.0:
            starts.add(start)
    sweep = whoosh()
    for start in sorted(starts):
        place(sweep, int(start * SR))

    click = tick()
    for beat in beats[4::4]:  # every fourth beat, on the music's accented downbeat
        place(click, int(beat * SR))

    peak = float(np.max(np.abs(out)))
    if peak > MAX_PEAK:
        out *= np.float32(MAX_PEAK / peak)
    return out
