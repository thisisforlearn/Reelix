"""Audio tests: local Kokoro synthesis and whisper word alignment.

The heavy tests need the Kokoro model files under ``models/kokoro`` (see
``reelix_brain.tts``) and are skipped when those are missing.
"""

from __future__ import annotations

import re

import numpy as np
import pytest
import soundfile as sf

from reelix_brain import align, tts

requires_kokoro = pytest.mark.skipif(
    not tts.models_available(),
    reason=f"Kokoro model files missing under {tts.models_dir()}",
)

LINES = [
    "This is the first short line.",
    "And here is a second line that is a little bit longer.",
]


def _normalize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


@pytest.fixture(scope="module")
def wavs(tmp_path_factory) -> list:
    out_dir = tmp_path_factory.mktemp("audio")
    return [tts.synthesize(line, out_dir / f"line_{i}.wav") for i, line in enumerate(LINES)]


@requires_kokoro
def test_synthesize_two_lines(wavs):
    for path, line in zip(wavs, LINES):
        assert path.exists(), f"{path} was not written"
        assert path.stat().st_size > 0

        samples, sample_rate = sf.read(path, dtype="float32")
        assert sample_rate == tts.SAMPLE_RATE
        assert samples.ndim == 1  # mono

        duration = len(samples) / sample_rate
        assert duration > 0.5, f"suspiciously short: {duration:.2f}s"
        # ~4 words/second is already fast; anything above 10 s for these
        # one-sentence lines means something is wrong.
        assert duration < 10.0, f"suspiciously long: {duration:.2f}s"

        rms = float(np.sqrt(np.mean(samples**2)))
        assert rms > 1e-3, f"output is silent (rms={rms:.5f})"
        assert np.max(np.abs(samples)) > 0.05

    # A longer line must not come out shorter than a shorter one.
    durations = [sf.info(str(path)).duration for path in wavs]
    assert durations[1] > durations[0]


@requires_kokoro
def test_align_words(wavs):
    text = LINES[0]
    words = align.align_words(wavs[0], text)
    duration = sf.info(str(wavs[0])).duration

    assert words, "alignment returned no words"
    assert [w["text"] for w in words] == text.split()

    starts = [w["start"] for w in words]
    ends = [w["end"] for w in words]
    assert starts == sorted(starts), "starts are not monotonic"
    assert ends == sorted(ends), "ends are not monotonic"
    assert all(0.0 <= w["start"] <= w["end"] for w in words)
    assert words[0]["start"] == pytest.approx(0.0, abs=1e-6)
    assert words[-1]["end"] == pytest.approx(duration, abs=1e-3), "does not cover the WAV"
    for previous, current in zip(words, words[1:]):
        assert current["start"] >= previous["start"] - 1e-6
        assert current["start"] >= previous["end"] - 1e-6

    assert _normalize(" ".join(w["text"] for w in words)) == _normalize(text)
