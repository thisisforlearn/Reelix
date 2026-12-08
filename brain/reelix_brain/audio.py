"""Audio: voice assembly, procedural music, ducking and loudness.

Kokoro speaks at 24 kHz; the mix is 48 kHz stereo for YouTube.
"""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

SR = 48_000

#: Shared musical tempo (BPM) for the procedural bed and the SFX beat grid.
TEMPO = 88.0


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


def _note(
    freq: float,
    dur: float,
    gain: float = 0.2,
    kind: str = "sine",
    attack: float = 0.01,
    release: float = 0.08,
) -> np.ndarray:
    n = max(1, int(dur * SR))
    t = np.arange(n) / SR
    if kind == "sine":
        wave_ = np.sin(2 * np.pi * freq * t)
    elif kind == "triangle":
        wave_ = 2 * np.abs(2 * ((t * freq) % 1.0) - 1.0) - 1.0
    else:  # soft saw
        wave_ = 2 * ((t * freq) % 1.0) - 1.0
        wave_ = 0.5 * wave_ + 0.5 * np.sin(2 * np.pi * freq * t)
    return (
        wave_ * _adsr(n, attack=attack, release=release) * gain
    ).astype(np.float32)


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


def _one_pole_lp(x: np.ndarray, cutoff: float, sr: int = SR) -> np.ndarray:
    """One-pole low-pass, evaluated block-wise so it stays fast in numpy.

    The recurrence ``y[n] = a*y[n-1] + (1-a)*x[n]`` is exact; each block is
    solved in closed form with a cumulative sum, carrying the filter state.
    Blocks are short enough that ``a ** -n`` stays numerically tame.
    """
    a = math.exp(-2.0 * math.pi * max(cutoff, 1e-6) / sr)
    b = 1.0 - a
    src = np.asarray(x, dtype=np.float64)
    out = np.empty_like(src)
    state = 0.0
    block = 256
    for start in range(0, len(src), block):
        chunk = src[start : start + block]
        powers = a ** np.arange(len(chunk), dtype=np.float64)
        acc = np.cumsum(chunk / powers)
        out[start : start + len(chunk)] = powers * (a * state + b * acc)
        state = out[start + len(chunk) - 1]
    return out.astype(np.float32)


def procedural_music(duration: float, tempo: float = TEMPO, mood: str = "calm") -> np.ndarray:
    """A deterministic, royalty-free bed: pad, bass, shimmer arp and soft beat."""
    n = max(0, int(duration * SR))
    out = np.zeros(n, dtype=np.float32)
    if n == 0:
        return out

    beat = 60.0 / tempo
    bar = beat * 4.0
    chord_bars = 2
    roots = [110.0, 130.81, 98.0, 87.31]  # A minor-ish, finance-documentary calm

    # --- filtered noise pad ------------------------------------------------
    rng = np.random.default_rng(5)
    noise = rng.standard_normal(n).astype(np.float32)
    pad = _one_pole_lp(noise, 700.0)
    pad -= _one_pole_lp(pad, 120.0)  # remove the rumble under the hiss
    t = np.arange(n, dtype=np.float32) / SR
    breath = 0.5 + 0.5 * np.sin(2 * np.pi * t / (bar * 8.0))
    out += pad * (0.02 * breath).astype(np.float32)

    # --- chords, soft bass and shimmer arp ---------------------------------
    bar_count = int(math.ceil(n / (bar * SR)))
    for b in range(bar_count):
        root = roots[(b // chord_bars) % len(roots)]
        bar_start = int(round(b * bar * SR))

        if b % chord_bars == 0:
            for interval, gain in ((1.0, 0.08), (1.5, 0.05), (2.0, 0.04), (2.5, 0.03)):
                note = _note(
                    root * interval,
                    bar * chord_bars,
                    gain=gain,
                    kind="triangle",
                    attack=0.4,
                    release=0.6,
                )
                end = min(n, bar_start + len(note))
                out[bar_start:end] += note[: end - bar_start]

        bass = _note(
            root * 0.5,
            beat * 1.8,
            gain=0.12,
            kind="sine",
            attack=0.02,
            release=0.25,
        )
        if bar_start < n:
            end = min(n, bar_start + len(bass))
            out[bar_start:end] += bass[: end - bar_start]

        if b % 2 == 1:  # shimmer arp every other bar
            step = beat / 2.0
            for j, mult in enumerate((4.0, 5.0, 6.0, 5.0, 4.0, 6.0, 8.0, 6.0)):
                pos = int(round((b * bar + j * step) * SR))
                if pos >= n:
                    break
                pluck = _note(
                    root * mult,
                    step * 0.9,
                    gain=0.025,
                    kind="sine",
                    attack=0.005,
                    release=0.12,
                )
                end = min(n, pos + len(pluck))
                out[pos:end] += pluck[: end - pos]

    # --- soft beat ---------------------------------------------------------
    kick = _kick()
    hat = _hat()
    beats_total = int(math.ceil(n / (beat * SR)))
    for i in range(beats_total + 1):
        # absolute, rounded positions: no cumulative rounding drift
        pos = int(round(i * beat * SR))
        if pos + len(kick) <= n:
            out[pos : pos + len(kick)] += kick * (1.0 if i % 4 == 0 else 0.4)
        hpos = int(round((i + 0.5) * beat * SR))
        if hpos + len(hat) <= n:
            out[hpos : hpos + len(hat)] += hat

    out -= out.mean()
    if mood == "calm":
        out *= 0.8
    peak = float(np.max(np.abs(out)))
    if peak > 0.9:
        out *= 0.9 / peak
    return out[:n]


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


def polish_voice(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """Subtle voice polish: 90 Hz high-pass, de-esser, gentle compressor.

    Length and dtype are preserved and the output never clips. The compressor
    only ever reduces level, so run :func:`loudness_normalize` afterwards as the
    final stage.
    """
    if len(x) == 0:
        return np.asarray(x, dtype=np.float32)
    y = np.asarray(x, dtype=np.float32)

    # one-pole high-pass around 90 Hz: removes rumble and proximity boom
    y = y - _one_pole_lp(y, 90.0, sr)

    # light de-esser: only the harsh high band gets pulled back
    body = _one_pole_lp(y, 4000.0, sr)
    highs = y - body
    h_env = _one_pole_lp(np.abs(highs), 30.0, sr)
    h_db = 20.0 * np.log10(np.maximum(h_env, 1e-9))
    reduction_db = -0.5 * np.clip(h_db + 36.0, 0.0, 24.0)  # up to -12 dB
    highs *= (10.0 ** (reduction_db / 20.0)).astype(np.float32)
    y = body + highs

    # gentle soft-knee compressor: 3:1 above -18 dBFS with a 6 dB knee
    level = np.abs(y)
    fast = _one_pole_lp(level, 16.0, sr)  # ~10 ms attack
    slow = _one_pole_lp(level, 1.0, sr)  # ~160 ms release
    env = np.maximum(fast, slow)
    over = 20.0 * np.log10(np.maximum(env, 1e-9)) + 18.0
    knee = 6.0
    slope = 1.0 / 3.0 - 1.0
    gain_db = np.zeros_like(over)
    gain_db[over >= knee / 2.0] = slope * over[over >= knee / 2.0]
    mid = (over > -knee / 2.0) & (over < knee / 2.0)
    gain_db[mid] = slope * (over[mid] + knee / 2.0) ** 2 / (2.0 * knee)
    y = y * (10.0 ** (gain_db / 20.0)).astype(np.float32)

    peak = float(np.max(np.abs(y)))
    if peak > 0.99:
        y *= 0.99 / peak
    return y.astype(np.float32)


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
