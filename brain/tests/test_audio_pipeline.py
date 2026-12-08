"""Audio pipeline tests: voice polish, music bed, tempo, mix and loudness."""

from __future__ import annotations

import inspect

import numpy as np
import pytest

from reelix_brain import audio, sound_design as sd


def _tone(freq: float, seconds: float, amp: float = 0.2) -> np.ndarray:
    t = np.arange(int(seconds * audio.SR), dtype=np.float32) / audio.SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def _band_energy(x: np.ndarray, lo: float, hi: float) -> float:
    spectrum = np.abs(np.fft.rfft(x.astype(np.float64))) ** 2
    freqs = np.fft.rfftfreq(len(x), d=1.0 / audio.SR)
    return float(spectrum[(freqs >= lo) & (freqs < hi)].sum())


def _rms_db(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))
    return 20.0 * np.log10(max(rms, 1e-12))


# --------------------------------------------------------------------------- #
# polish_voice
# --------------------------------------------------------------------------- #


def test_polish_voice_deterministic_same_length_and_peak():
    t = np.arange(audio.SR, dtype=np.float32) / audio.SR
    x = (
        0.4 * np.sin(2 * np.pi * 220 * t) + 0.3 * np.sin(2 * np.pi * 3000 * t)
    ).astype(np.float32)

    a = audio.polish_voice(x)
    b = audio.polish_voice(x)

    assert a.dtype == np.float32
    assert a.shape == x.shape
    assert np.array_equal(a, b), "polish_voice is not deterministic"
    assert np.isfinite(a).all()
    assert float(np.max(np.abs(a))) <= 1.0


def test_polish_voice_hot_input_does_not_clip():
    x = (1.8 * _tone(180.0, 0.5)).astype(np.float32)
    out = audio.polish_voice(x)

    assert out.shape == x.shape
    assert np.isfinite(out).all()
    assert float(np.max(np.abs(out))) <= 1.0


def test_polish_voice_tames_harsh_highs_without_killing_body():
    t = np.arange(int(0.5 * audio.SR), dtype=np.float32) / audio.SR
    x = (
        0.25 * np.sin(2 * np.pi * 180 * t) + 0.6 * np.sin(2 * np.pi * 9000 * t)
    ).astype(np.float32)

    out = audio.polish_voice(x)

    assert _band_energy(out, 6000, 12000) < 0.5 * _band_energy(x, 6000, 12000)
    assert _band_energy(out, 100, 1000) > 0.1 * _band_energy(x, 100, 1000)


# --------------------------------------------------------------------------- #
# procedural_music
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("duration", [0.0, 0.25, 1.0, 3.5])
def test_music_length_matches_request(duration):
    music = audio.procedural_music(duration)

    assert music.dtype == np.float32
    assert music.ndim == 1
    assert len(music) == int(duration * audio.SR)


def test_music_deterministic_finite_and_non_silent():
    a = audio.procedural_music(2.0)
    b = audio.procedural_music(2.0)

    assert np.array_equal(a, b), "procedural_music is not deterministic"
    assert np.isfinite(a).all()
    assert float(np.max(np.abs(a))) > 1e-3


def test_tempo_constant_is_shared():
    assert sd.TEMPO == audio.TEMPO

    beats = sd.beat_times(10.0)
    assert np.allclose(np.diff(beats), 60.0 / audio.TEMPO)
    assert sd.beat_times(10.0, tempo=audio.TEMPO) == beats

    music_tempo = inspect.signature(audio.procedural_music).parameters["tempo"]
    beat_tempo = inspect.signature(sd.beat_times).parameters["tempo"]
    assert music_tempo.default == audio.TEMPO
    assert beat_tempo.default == audio.TEMPO


# --------------------------------------------------------------------------- #
# mix_track
# --------------------------------------------------------------------------- #


def test_mix_has_no_nan():
    mixed = audio.mix_track(audio.procedural_music(1.0), audio.procedural_music(2.0))

    assert mixed.dtype == np.float32
    assert np.isfinite(mixed).all(), "mix contains NaN or inf"
    assert len(mixed) == 2 * audio.SR
    assert float(np.max(np.abs(mixed))) <= 0.99


def test_mix_keeps_sidechain_ducking():
    voice = np.full(audio.SR, 0.2, dtype=np.float32)
    music = np.full(audio.SR, 0.5, dtype=np.float32)

    ducked = audio.mix_track(voice, music, voice_gain=0.0, music_gain=1.0)
    free = audio.mix_track(np.zeros(audio.SR, np.float32), music, voice_gain=0.0, music_gain=1.0)

    middle = audio.SR // 2
    assert ducked[middle] < 0.5 * free[middle]


# --------------------------------------------------------------------------- #
# loudness_normalize
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("target", [-14.0, -20.0])
def test_loudness_normalize_lands_near_target(target):
    out = audio.loudness_normalize(_tone(440.0, 0.5, amp=0.05), target)

    assert out.dtype == np.float32
    assert _rms_db(out) == pytest.approx(target, abs=0.1)
    assert float(np.max(np.abs(out))) <= 0.97


def test_loudness_normalize_is_final_stage_after_polish():
    polished = audio.polish_voice(_tone(220.0, 0.5, amp=0.3))
    out = audio.loudness_normalize(polished, -14.0)

    assert _rms_db(out) == pytest.approx(-14.0, abs=0.1)
    assert float(np.max(np.abs(out))) <= 0.97
