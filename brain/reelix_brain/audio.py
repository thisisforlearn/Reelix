"""Audio: voice assembly, procedural music, ducking and loudness.

Kokoro speaks at 24 kHz; the mix is 48 kHz stereo for YouTube.
"""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SR = 48_000


def read_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as fh:
        sr = fh.getframerate()
        channels = fh.getnchannels()
        width = fh.getsampwidth()
        raw = fh.readframes(fh.getnframes())
    if width != 2:
        raise ValueError(f"unsupported wav width {width} in {path}")
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, sr


def resample(x: np.ndarray, sr_in: int, sr_out: int = SR) -> np.ndarray:
    if sr_in == sr_out or len(x) == 0:
        return x
    n = int(round(len(x) * sr_out / sr_in))
    xp = np.linspace(0.0, 1.0, num=len(x), endpoint=False)
    fp = np.linspace(0.0, 1.0, num=n, endpoint=False)
    return np.interp(fp, xp, x).astype(np.float32)


def _adsr(n: int, attack: float = 0.01, release: float = 0.08) -> np.ndarray:
    env = np.ones(n, dtype=np.float32)
    a = max(1, int(attack * SR))
    r = max(1, int(release * SR))
    env[:a] = np.linspace(0.0, 1.0, a)
    env[-r:] = np.linspace(1.0, 0.0, r)
    return env


def _note(freq: float, dur: float, gain: float = 0.2, kind: str = "sine") -> np.ndarray:
    n = max(1, int(dur * SR))
    t = np.arange(n) / SR
    if kind == "sine":
        wave_ = np.sin(2 * np.pi * freq * t)
    elif kind == "triangle":
        wave_ = 2 * np.abs(2 * ((t * freq) % 1.0) - 1.0) - 1.0
    else:  # soft saw
        wave_ = 2 * ((t * freq) % 1.0) - 1.0
        wave_ = 0.5 * wave_ + 0.5 * np.sin(2 * np.pi * freq * t)
    return (wave_ * _adsr(n) * gain).astype(np.float32)


def _kick() -> np.ndarray:
    n = int(0.16 * SR)
    t = np.arange(n) / SR
    freq = 120 * np.exp(-t * 28) + 42
    return (np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 22) * 0.5).astype(np.float32)


def _hat() -> np.ndarray:
    n = int(0.05 * SR)
    rng = np.random.default_rng(7)
    noise = rng.standard_normal(n).astype(np.float32)
    return (noise * np.exp(-np.arange(n) / SR * 90) * 0.08).astype(np.float32)


def procedural_music(duration: float, tempo: float = 88.0, mood: str = "calm") -> np.ndarray:
    """A deterministic, royalty-free bed: pad chords + soft beat."""
    n = int(duration * SR) + SR // 2
    out = np.zeros(n, dtype=np.float32)
    beat = 60.0 / tempo
    bar = beat * 4

    # chord progression (A minor-ish, finance-documentary calm)
    roots = [110.0, 130.81, 98.0, 87.31]
    for i, root in enumerate(roots * int(math.ceil(duration / (bar * 4))) + roots):
        start = int(i * bar * 4 * SR)
        if start >= n:
            break
        for interval, gain in ((1.0, 0.10), (1.5, 0.06), (2.0, 0.05), (2.5, 0.035)):
            note = _note(root * interval, bar * 4, gain=gain, kind="triangle")
            end = min(n, start + len(note))
            out[start:end] += note[: end - start]

    kick = _kick()
    hat = _hat()
    step = int(beat * SR)
    for i in range(int(n / step) + 1):
        pos = i * step
        if pos + len(kick) < n:
            out[pos : pos + len(kick)] += kick * (1.0 if i % 4 == 0 else 0.4)
        hpos = pos + step // 2
        if hpos + len(hat) < n:
            out[hpos : hpos + len(hat)] += hat

    # gentle high-pass-ish shaping: remove DC and roll off lows on the pad
    out -= out.mean()
    if mood == "calm":
        out *= 0.8
    return out[: int(duration * SR)]


def envelope(x: np.ndarray, smooth_s: float = 0.15) -> np.ndarray:
    win = max(1, int(smooth_s * SR))
    kernel = np.ones(win, dtype=np.float32) / win
    return np.convolve(np.abs(x), kernel, mode="same")


def mix_track(
    voice: np.ndarray,
    music: np.ndarray,
    voice_gain: float = 1.0,
    music_gain: float = 0.32,
    duck: float = 0.75,
) -> np.ndarray:
    n = max(len(voice), len(music))
    v = np.zeros(n, dtype=np.float32)
    m = np.zeros(n, dtype=np.float32)
    v[: len(voice)] = voice
    m[: len(music)] = music
    env = envelope(v)
    env = env / (env.max() + 1e-6)
    m *= (1.0 - duck * env) * music_gain
    mixed = v * voice_gain + m
    peak = np.abs(mixed).max()
    if peak > 0.99:
        mixed *= 0.99 / peak
    return mixed


def loudness_normalize(x: np.ndarray, target_dbfs: float = -14.0) -> np.ndarray:
    rms = float(np.sqrt(np.mean(x**2) + 1e-12))
    current = 20 * math.log10(rms + 1e-12)
    gain = 10 ** ((target_dbfs - current) / 20)
    out = x * gain
    peak = float(np.abs(out).max())
    if peak > 0.97:
        out *= 0.97 / peak
    return out.astype(np.float32)


def write_wav(path: Path, x: np.ndarray, sr: int = SR) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    stereo = np.stack([x, x], axis=1)
    pcm = (np.clip(stereo, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(2)
        fh.setsampwidth(2)
        fh.setframerate(sr)
        fh.writeframes(pcm.tobytes())
    return path
