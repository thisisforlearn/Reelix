"""Word-level alignment of synthesized speech with its source text.

Uses faster-whisper (``base.en``, CPU, int8) as the local recognizer and maps
its word timestamps back onto the words of the input text.  When whisper is
unavailable or fails, timing is estimated proportionally from word lengths and
a message is written to stderr.
"""

from __future__ import annotations

import os
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

import soundfile as sf

WHISPER_MODEL = "base.en"

# A word keeps internal apostrophes ("don't") but drops surrounding punctuation.
_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?")


def hf_dir() -> Path:
    """Hugging Face cache root, kept under the project's models directory."""
    from .config import find_root

    override = os.environ.get("REELIX_HF_DIR")
    if override:
        return Path(override)
    return find_root(Path(__file__).parent) / "models" / "hf"


_model = None


def _load_whisper():
    global _model
    if _model is not None:
        return _model
    hf_home = hf_dir()
    hub_cache = hf_home / "hub"
    hub_cache.mkdir(parents=True, exist_ok=True)
    # huggingface_hub reads these when it is imported, so set them first.
    os.environ.setdefault("HF_HOME", str(hf_home))
    os.environ.setdefault("HF_HUB_CACHE", str(hub_cache))

    from faster_whisper import WhisperModel

    _model = WhisperModel(
        WHISPER_MODEL,
        device="cpu",
        compute_type="int8",
        download_root=str(hub_cache),
    )
    return _model


def _subwords(word: str) -> list[str]:
    return _WORD_RE.findall(word.lower().replace("\u2019", "'"))


def _input_tokens(text: str) -> list[str]:
    return [token for token in re.split(r"\s+", text.strip()) if token]


def _whisper_words(audio_wav: Path) -> list[tuple[str, float, float]]:
    """Transcribe the WAV and return raw (word, start, end) tuples."""
    model = _load_whisper()
    segments, _info = model.transcribe(
        str(audio_wav),
        language="en",
        word_timestamps=True,
        vad_filter=False,
    )
    words: list[tuple[str, float, float]] = []
    for segment in segments:  # the generator must be fully consumed
        for word in segment.words or []:
            words.append((word.word, float(word.start), float(word.end)))
    return words


def _f(x: float | None) -> float:
    return 0.0 if x is None else float(x)


def _interpolate(
    starts: list[float | None],
    ends: list[float | None],
    weights: list[float],
    duration: float,
) -> None:
    """Fill unmapped entries in place, between the nearest known timings."""
    n = len(starts)
    i = 0
    while i < n:
        if starts[i] is not None:
            i += 1
            continue
        j = i
        while j < n and starts[j] is None:
            j += 1
        prev_end = ends[i - 1] if i > 0 else None
        next_start = starts[j] if j < n else None
        left = float(prev_end) if prev_end is not None else 0.0
        right = float(next_start) if next_start is not None else duration
        span = max(right - left, 1e-3)
        total = sum(weights[i:j]) or float(j - i)
        cursor = left
        for k in range(i, j):
            share = span * (weights[k] / total)
            starts[k] = cursor
            ends[k] = cursor + share
            cursor += share
        i = j


def _align_to_text(
    whisper_words: list[tuple[str, float, float]],
    text: str,
    duration: float,
) -> list[dict]:
    tokens = _input_tokens(text)
    if not tokens:
        return []

    # Flatten both sides into comparable normalized subwords.
    token_subs: list[list[str]] = [_subwords(tok) for tok in tokens]
    input_norms = [sub for subs in token_subs for sub in subs]
    whisper_norms: list[str] = []
    whisper_times: list[tuple[float, float]] = []
    for word, start, end in whisper_words:
        for sub in _subwords(word):
            whisper_norms.append(sub)
            whisper_times.append((start, end))
    if not input_norms:
        return []

    # Map every normalized input index onto a timing.
    sub_starts: list[float | None] = [None] * len(input_norms)
    sub_ends: list[float | None] = [None] * len(input_norms)
    matcher = SequenceMatcher(None, input_norms, whisper_norms, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                sub_starts[i1 + offset], sub_ends[i1 + offset] = whisper_times[j1 + offset]
        elif tag == "replace":
            span_start = whisper_times[j1][0]
            span_end = whisper_times[j2 - 1][1]
            weights = [len(s) + 1 for s in input_norms[i1:i2]]
            total = sum(weights)
            cursor = span_start
            for offset, weight in enumerate(weights):
                share = (span_end - span_start) * weight / total
                sub_starts[i1 + offset] = cursor
                sub_ends[i1 + offset] = cursor + share
                cursor += share

    _interpolate(sub_starts, sub_ends, [len(s) + 1 for s in input_norms], duration)

    # Fold subwords back onto the original tokens.
    result: list[dict] = []
    cursor = 0
    for token, subs in zip(tokens, token_subs):
        if not subs:
            continue
        start = min(_f(sub_starts[cursor + k]) for k in range(len(subs)))
        end = max(_f(sub_ends[cursor + k]) for k in range(len(subs)))
        result.append({"text": token, "start": start, "end": end})
        cursor += len(subs)
    return _sanitize(result, duration)


def _proportional(text: str, duration: float) -> list[dict]:
    tokens = _input_tokens(text)
    weights = [max(len(_subwords(token)), 1) + 1 for token in tokens]
    total = float(sum(weights)) or 1.0
    result: list[dict] = []
    cursor = 0.0
    for token, weight in zip(tokens, weights):
        span = duration * weight / total
        result.append({"text": token, "start": cursor, "end": cursor + span})
        cursor += span
    return _sanitize(result, duration)


def _sanitize(words: list[dict], duration: float) -> list[dict]:
    """Clamp to the audio, keep timestamps monotonic, cover the whole WAV."""
    result: list[dict] = []
    previous_end = 0.0
    for word in words:
        start = min(max(float(word["start"]), previous_end), duration)
        end = min(max(float(word["end"]), start), duration)
        result.append({"text": word["text"], "start": start, "end": end})
        previous_end = end
    if result:
        result[0]["start"] = 0.0
        result[-1]["end"] = duration
    return result


def align_words(audio_wav: Path, text: str) -> list[dict]:
    """Return ``[{"text", "start", "end"}]`` for each word of ``text``."""
    audio_wav = Path(audio_wav)
    text = text.strip()
    if not text:
        return []

    duration = float(sf.info(str(audio_wav)).duration)
    if duration <= 0:
        return _proportional(text, duration)

    try:
        whisper_words = _whisper_words(audio_wav)
    except Exception as exc:  # missing package, download failure, bad audio...
        print(
            f"align_words: faster-whisper unavailable or failed ({exc}); "
            "falling back to proportional timing",
            file=sys.stderr,
        )
        return _proportional(text, duration)

    if not whisper_words:
        print(
            "align_words: faster-whisper returned no words; "
            "falling back to proportional timing",
            file=sys.stderr,
        )
        return _proportional(text, duration)

    aligned = _align_to_text(whisper_words, text, duration)
    if not aligned:
        return _proportional(text, duration)
    return aligned
