"""Local English text-to-speech with Kokoro running on ONNX runtime.

Everything happens on the local machine: ``kokoro-v1.0.onnx`` and
``voices-v1.0.bin`` live under ``models/kokoro`` and are executed by
onnxruntime.  No cloud API is involved at any point.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import find_root

SAMPLE_RATE = 24000
MODEL_FILENAME = "kokoro-v1.0.onnx"
VOICES_FILENAME = "voices-v1.0.bin"
DEFAULT_VOICE = "af_heart"

# Voice ids bundled with Kokoro v1.0.  First letter = language
# (a=American English, b=British English, e=Spanish, f=French, h=Hindi,
# i=Italian, j=Japanese, p=Portuguese, z=Chinese), second letter = gender.
VOICES: list[str] = [
    "af_alloy", "af_aoede", "af_bella", "af_heart", "af_jessica",
    "af_kore", "af_nicole", "af_nova", "af_river", "af_sarah", "af_sky",
    "am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam",
    "am_michael", "am_onyx", "am_puck", "am_santa",
    "bf_alice", "bf_emma", "bf_isabella", "bf_lily",
    "bm_daniel", "bm_fable", "bm_george", "bm_lewis",
    "ef_dora", "em_alex", "em_santa",
    "ff_siwis",
    "hf_alpha", "hf_beta", "hm_omega", "hm_psi",
    "if_sara", "im_nicola",
    "jf_alpha", "jf_gongitsune", "jf_nezumi", "jf_tebukuro", "jm_kumo",
    "pf_dora", "pm_alex", "pm_santa",
    "zf_xiaobei", "zf_xiaoni", "zf_xiaoxiao", "zf_xiaoyi",
    "zm_yunjian", "zm_yunxi", "zm_yunxia", "zm_yunyang",
]

# One clearly distinct voice per accent/gender combination, used by audition().
AUDITION_VOICES: list[str] = ["af_heart", "af_bella", "am_michael", "bf_emma"]
AUDITION_LINE = (
    "Reelix turns a rough idea into a short video, fully on your own machine."
)


def models_dir() -> Path:
    """Directory holding the Kokoro ONNX model and voice styles."""
    override = os.environ.get("REELIX_KOKORO_DIR")
    if override:
        return Path(override)
    return find_root(Path(__file__).parent) / "models" / "kokoro"


def model_path() -> Path:
    return models_dir() / MODEL_FILENAME


def voices_path() -> Path:
    return models_dir() / VOICES_FILENAME


def models_available() -> bool:
    return model_path().is_file() and voices_path().is_file()


_kokoro = None


def _load():
    """Lazily create the Kokoro engine (loading the ONNX model is slow)."""
    global _kokoro
    if _kokoro is None:
        if not models_available():
            raise FileNotFoundError(
                f"Kokoro model files not found in {models_dir()} "
                f"(need {MODEL_FILENAME} and {VOICES_FILENAME})"
            )
        from kokoro_onnx import Kokoro  # pyright: ignore[reportMissingImports]

        _kokoro = Kokoro(str(model_path()), str(voices_path()))
    return _kokoro


def synthesize(
    text: str,
    out_wav: Path,
    voice: str = DEFAULT_VOICE,
    speed: float = 1.0,
) -> Path:
    """Synthesize ``text`` into a mono WAV at ``out_wav`` and return the path."""
    text = text.strip()
    if not text:
        raise ValueError("text must not be empty")
    if voice not in VOICES:
        raise ValueError(f"unknown voice {voice!r}; choose one of {VOICES}")
    if speed <= 0:
        raise ValueError("speed must be positive")

    samples, sample_rate = _load().create(
        text, voice=voice, speed=speed, lang="en-us"
    )
    samples = np.asarray(samples, dtype=np.float32)

    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_wav), samples, sample_rate, subtype="PCM_16")
    return out_wav


def audition(out_dir: Path) -> list[Path]:
    """Synthesize one line with several voices so the user can pick a favourite."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    return [
        synthesize(
            AUDITION_LINE,
            out_dir / f"audition_{voice}.wav",
            voice=voice,
        )
        for voice in AUDITION_VOICES
    ]
