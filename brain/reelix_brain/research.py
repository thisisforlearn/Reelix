"""Research: gather local documents, optional web pages, and retrieve context.

No embedding model is assumed: retrieval is a deterministic BM25-style keyword
score with term saturation and chunk-length normalization.
"""

from __future__ import annotations

import math
import re
import sys
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

MAX_FILE_BYTES = 2 * 1024 * 1024
WEB_TIMEOUT = 15.0
USER_AGENT = "Reelix/0.1 (local research)"
TEXT_SUFFIXES = {".md", ".txt", ".rst", ".jsonl"}

STOP = set(
    "a an the of to in on for and or is are was were be been it its this that with from as at by "
    "how why what when who which do does did can could should would will".split()
)

_URL_RE = re.compile(r"https?://[^\s<>\"']+")
_URL_TRAILING = ".,;:!?)]}'\""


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
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_FILE_BYTES + 1).decode("utf-8", errors="replace")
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


def _looks_binary(raw: bytes) -> bool:
    """NUL bytes or a high share of control characters mean binary content."""
    if b"\x00" in raw:
        return True
    sample = raw[:8192]
    if not sample:
        return False
    controls = sum(1 for byte in sample if byte < 32 and byte not in b"\n\r\t\f\b")
    return controls / len(sample) > 0.30


def _read_text(path: Path, limit: int = MAX_FILE_BYTES) -> str | None:
    """Read at most ``limit`` bytes of a text file, or None if unreadable/binary."""
    try:
        with path.open("rb") as handle:
            raw = handle.read(limit)
    except OSError:
        return None
    if not raw or _looks_binary(raw):
        return None
    text = raw.decode("utf-8", errors="replace")
    return text if text.strip() else None


def _topic_urls(topic: str) -> list[str]:
    """URLs mentioned in the topic, de-duplicated and without trailing punctuation."""
    urls: list[str] = []
    for match in _URL_RE.findall(topic):
        url = match.rstrip(_URL_TRAILING)
        if url and url not in urls:
            urls.append(url)
    return urls


def gather(project: Path, topic: str, allow_web: bool = False) -> list[dict]:
    """Collect chunks from project/research/sources and URLs found in the topic.

    Each chunk is ``{"source", "text", "kind"}`` where ``kind`` is the file
    suffix (``"md"``, ``"txt"``, ``"rst"``, ``"jsonl"``) or ``"web"`` for fetched
    pages. Files are capped at 2 MB and binary files are skipped.
    """
    project = Path(project)
    chunks: list[dict] = []
    src_dir = project / "research" / "sources"
    if src_dir.is_dir():
        for path in sorted(src_dir.rglob("*")):
            suffix = path.suffix.lower()
            if not path.is_file() or suffix not in TEXT_SUFFIXES:
                continue
            text = _read_text(path)
            if text is None:
                continue
            if suffix == ".jsonl":
                # one chunk per record instead of one giant blob
                text = "\n\n".join(line for line in text.splitlines() if line.strip())
            source = path.relative_to(project).as_posix()
            kind = suffix.lstrip(".")
            chunks.extend(
                {"source": source, "text": part, "kind": kind} for part in _chunks(text)
            )
    if allow_web:
        for url in _topic_urls(topic):
            try:
                page = fetch_url(url, timeout=WEB_TIMEOUT)
            except Exception as exc:  # noqa: BLE001
                print(f"[brain] web fetch failed {url}: {exc}", file=sys.stderr)
                continue
            chunks.extend({"source": url, "text": part, "kind": "web"} for part in _chunks(page))
    return chunks


def retrieve(chunks: list[dict], query: str, k: int = 8) -> list[dict]:
    """Rank chunks against ``query`` with a BM25-style score.

    Unique query terms are counted once, term frequency saturates and long
    chunks are normalized, so one repeated word cannot dominate. Equal scores
    keep the original chunk order, making the result deterministic.
    """
    if not chunks or k <= 0:
        return []
    query_terms = list(dict.fromkeys(_tokens(query)))
    if not query_terms:
        return []

    docs = [_tokens(item.get("text") or "") for item in chunks]
    total = len(docs)
    avgdl = (sum(len(doc) for doc in docs) / total) or 1.0

    doc_freq: Counter[str] = Counter()
    for doc in docs:
        present = set(doc)
        for term in query_terms:
            if term in present:
                doc_freq[term] += 1

    k1, b = 1.5, 0.75
    scored: list[tuple[float, int, dict]] = []
    for index, (item, doc) in enumerate(zip(chunks, docs)):
        if not doc:
            continue
        freqs = Counter(doc)
        matched = 0
        score = 0.0
        for term in query_terms:
            freq = freqs.get(term, 0)
            if not freq:
                continue
            matched += 1
            idf = math.log(1.0 + (total - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
            norm = 1.0 - b + b * len(doc) / avgdl
            score += idf * (freq * (k1 + 1.0)) / (freq + k1 * norm)
        if not matched:
            continue
        coverage = matched / len(query_terms)  # unique-term overlap / query length
        scored.append((score * coverage, index, item))

    scored.sort(key=lambda entry: (-entry[0], entry[1]))
    return [item for _, _, item in scored[:k]]


def extract_citations(chunks: list[dict]) -> list[str]:
    """Unique source labels in retrieval order, for the video description."""
    seen: set[str] = set()
    citations: list[str] = []
    for item in chunks:
        source = str(item.get("source") or "").strip()
        if source and source not in seen:
            seen.add(source)
            citations.append(source)
    return citations
