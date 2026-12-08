"""`assets` stage: voice, word alignment, captions, music and the final mix."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .audio import (
    SR,
    loudness_normalize,
    mix_track,
    polish_voice,
    procedural_music,
    read_wav,
    resample,
    write_wav,
)
from .config import load_config
from .pacing import snap_to_beats
from .sound_design import beat_times, build_sfx
from .storyboard import write_json

GAP = 0.22


def _srt_time(t: float) -> str:
    ms_total = int(round(t * 1000))
    h, rem = divmod(ms_total, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(captions: list[dict], path: Path) -> None:
    rows: list[str] = []
    for i, cap in enumerate(captions, 1):
        rows += [
            str(i),
            f"{_srt_time(cap['start'])} --> {_srt_time(cap['end'])}",
            cap["text"],
            "",
        ]
    path.write_text("\n".join(rows), encoding="utf-8")


def write_metadata(project: Path, script: dict, storyboard: dict, kind: str) -> dict:
    title = (script.get("title") or project.name).strip()
    if not title.lower().endswith("#shorts"):
        title = (title[:90] + " #Shorts").strip()
    disclaimer = script.get("disclaimer", "")
    tags = ["Shorts", "video", "explainer"]
    if kind == "finance":
        tags = ["Shorts", "finance", "stocks", "investing", "backtest", "trading"]
    description = "\n\n".join(
        part for part in [
            script.get("hook", ""),
            "Made with Reelix - a local-first Shorts studio.",
            disclaimer,
            " ".join("#" + t for t in tags),
        ] if part
    )
    sources = storyboard.get("sources") or []
    if sources:
        listing = "\n".join(f"{i}. {s}" for i, s in enumerate(sources[:8], 1))
        description += f"\n\nSources:\n{listing}"
    meta = {
        "title": title,
        "description": description,
        "tags": tags,
        "duration": storyboard.get("duration"),
        "kind": kind,
        "disclaimer": disclaimer,
        "sources": sources[:8],
    }
    write_json(project / "metadata.json", meta)
    return meta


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
                "text": " ".join(str(w["text"]) for w in group),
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
    voice_track = polish_voice(voice_track)
    total = len(voice_track) / SR + 0.35

    beats = beat_times(total)
    music = procedural_music(total)
    sfx = build_sfx(timeline, total, beats)
    mixed = mix_track(voice_track, music)
    n = min(len(mixed), len(sfx))
    mixed[:n] += sfx[:n] * 0.9
    mixed = loudness_normalize(mixed, -14.0)
    mix_path = write_wav(project / "assets" / "mix.wav", mixed)
    write_wav(project / "assets" / "voice.wav", voice_track)

    # retime scenes to the real audio, then snap the cuts to the music grid
    scenes = sb.get("scenes", [])
    for i, scene in enumerate(scenes):
        if i < len(timeline):
            scene["start"] = timeline[i]["start"]
            scene["end"] = round(timeline[i]["end"] + GAP, 3)
    scenes = snap_to_beats(scenes, beats)
    if scenes:
        # the video lasts `total`; the final scene must not end early
        scenes[-1]["end"] = round(total, 3)
    sb["scenes"] = scenes
    sb["duration"] = round(total, 3)
    sb["captions"] = captions
    sb["beats"] = [round(b, 3) for b in beats]
    sb["audio"] = str(mix_path.relative_to(project)).replace("\\", "/")
    write_json(project / "storyboard.json", sb)
    write_json(project / "timeline.json", timeline)
    write_srt(captions, project / "subtitles.srt")
    meta_path = project / "project.json"
    if meta_path.is_file():
        kind = json.loads(meta_path.read_text(encoding="utf-8")).get("kind", "finance")
    else:
        kind = "finance" if (project / "finance.json").is_file() else "essay"
    meta = write_metadata(project, script, sb, kind)

    return {
        "audio": sb["audio"],
        "duration": sb["duration"],
        "caption_lines": len(captions),
        "voice": voice,
        "metadata": meta["title"],
    }
