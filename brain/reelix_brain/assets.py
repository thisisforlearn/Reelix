"""`assets` stage: voice, word alignment, captions, music and the final mix."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .audio import (
    SR,
    loudness_normalize,
    mix_track,
    procedural_music,
    read_wav,
    resample,
    write_wav,
)
from .config import load_config
from .storyboard import write_json

GAP = 0.22


def _split_caption_lines(words: list[dict], max_words: int = 7) -> list[dict]:
    lines: list[list[dict]] = []
    current: list[dict] = []
    for word in words:
        current.append(word)
        text = word["text"].strip()
        if len(current) >= max_words or text.endswith((".", "!", "?", ",", ";", ":")):
            lines.append(current)
            current = []
    if current:
        lines.append(current)
    out = []
    for group in lines:
        out.append(
            {
                "start": round(float(group[0]["start"]), 3),
                "end": round(float(group[-1]["end"]), 3),
                "text": " ".join(w["text"] for w in group),
                "words": [
                    {
                        "text": w["text"],
                        "start": round(float(w["start"]), 3),
                        "end": round(float(w["end"]), 3),
                    }
                    for w in group
                ],
            }
        )
    return out


def build_assets(project: Path, voice: str | None = None) -> dict:
    from .align import align_words
    from .tts import synthesize

    cfg = load_config(project)
    script = json.loads((project / "script.json").read_text(encoding="utf-8"))
    sb = json.loads((project / "storyboard.json").read_text(encoding="utf-8"))
    voice = voice or cfg.get("tts", {}).get("voice", "af_heart")

    texts = [script["hook"]] + [b["text"] for b in script.get("beats", [])]
    if script.get("payoff"):
        texts.append(script["payoff"])

    voice_dir = project / "assets" / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)

    pieces: list[np.ndarray] = []
    captions: list[dict] = []
    timeline: list[dict] = []
    cursor = 0.0

    for i, text in enumerate(texts):
        wav_path = voice_dir / f"{i:03d}.wav"
        synthesize(text, wav_path, voice=voice, speed=float(cfg.get("tts", {}).get("speed", 1.0)))
        data, sr = read_wav(wav_path)
        data = resample(data, sr)
        words = align_words(wav_path, text)
        offset = cursor
        for word in words:
            word["start"] = float(word["start"]) + offset
            word["end"] = float(word["end"]) + offset
        captions.extend(_split_caption_lines(words))
        pieces.append(data)
        pieces.append(np.zeros(int(GAP * SR), dtype=np.float32))
        cursor += len(data) / SR + GAP
        timeline.append(
            {
                "index": i,
                "text": text,
                "audio": str(wav_path.relative_to(project)).replace("\\", "/"),
                "start": round(offset, 3),
                "end": round(offset + len(data) / SR, 3),
            }
        )

    voice_track = np.concatenate(pieces) if pieces else np.zeros(SR, dtype=np.float32)
    total = len(voice_track) / SR + 0.35

    music = procedural_music(total)
    mixed = loudness_normalize(mix_track(voice_track, music), -14.0)
    mix_path = write_wav(project / "assets" / "mix.wav", mixed)
    write_wav(project / "assets" / "voice.wav", voice_track)

    # retime scenes to the real audio
    scenes = sb.get("scenes", [])
    for i, scene in enumerate(scenes):
        if i < len(timeline):
            scene["start"] = timeline[i]["start"]
            scene["end"] = round(timeline[i]["end"] + GAP, 3)
    sb["duration"] = round(total, 3)
    sb["captions"] = captions
    sb["audio"] = str(mix_path.relative_to(project)).replace("\\", "/")
    write_json(project / "storyboard.json", sb)
    write_json(project / "timeline.json", timeline)

    return {
        "audio": sb["audio"],
        "duration": sb["duration"],
        "caption_lines": len(captions),
        "voice": voice,
    }
