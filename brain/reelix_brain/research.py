"""Research: gather local documents, optional web pages, and retrieve context.

No embedding model is assumed: if sentence-transformers has a locally cached
model we use it, otherwise we fall back to a deterministic keyword score.
"""

from __future__ import annotations

import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

STOP = set(
    "a an the of to in on for and or is are was were be been it its this that with from as at by "
    "how why what when who which do does did can could should would will".split()
)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data.strip())


def fetch_url(url: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Reelix/0.1 (local research)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    parser = _TextExtractor()
    parser.feed(raw)
    return "\n".join(parser.parts)


def _chunks(text: str, size: int = 900) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out: list[str] = []
    for p in paras:
        while len(p) > size:
            out.append(p[:size])
            p = p[size:]
        if p:
            out.append(p)
    return out


def _tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOP and len(w) > 2]


def gather(project: Path, topic: str, allow_web: bool = False) -> list[dict]:
    """Collect chunks from project/research/sources and URLs found in the topic."""
    sources: list[dict] = []
    src_dir = project / "research" / "sources"
    if src_dir.is_dir():
        for path in sorted(src_dir.rglob("*")):
            if path.suffix.lower() in {".md", ".txt", ".rst"}:
                for chunk in _chunks(path.read_text(encoding="utf-8", errors="replace")):
                    sources.append({"source": str(path.relative_to(project)), "text": chunk})
    if allow_web:
        for url in re.findall(r"https?://\S+", topic):
            try:
                page = fetch_url(url)
            except Exception as exc:  # noqa: BLE001
                print(f"[brain] web fetch failed {url}: {exc}", file=__import__("sys").stderr)
                continue
            for chunk in _chunks(page):
                sources.append({"source": url, "text": chunk})
    return sources


def retrieve(chunks: list[dict], query: str, k: int = 8) -> list[dict]:
    if not chunks:
        return []
    q = set(_tokens(query))
    scored = []
    for item in chunks:
        words = _tokens(item["text"])
        if not words:
            continue
        overlap = sum(1 for w in words if w in q)
        score = overlap / (len(words) ** 0.5)
        if score > 0:
            scored.append((score, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:k]]
